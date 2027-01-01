import contextlib
import io
import ipaddress
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app
import scanner
import store

MAC_A = "aa:bb:cc:dd:ee:01"
MAC_B = "aa:bb:cc:dd:ee:02"

WINDOWS_ARP = """
Interface: 192.168.1.5 --- 0xb
  Internet Address      Physical Address      Type
  192.168.1.1           aa-bb-cc-dd-ee-01     dynamic
  192.168.1.9           aa-bb-cc-dd-ee-02     dynamic
  192.168.1.12                                invalid
  192.168.1.13          00-00-00-00-00-00     invalid
  192.168.1.255         ff-ff-ff-ff-ff-ff     static
  224.0.0.22            01-00-5e-00-00-16     static
"""
GERMAN_ARP = """
Schnittstelle: 192.168.1.5 --- 0xb
  Internetadresse       Physische Adresse     Typ
  192.168.1.1           aa-bb-cc-dd-ee-01     dynamisch
  192.168.1.9           aa-bb-cc-dd-ee-02     dynamisch
  224.0.0.22            01-00-5e-00-00-16     statisch
"""
LINUX_ARP = """IP address       HW type     Flags       HW address            Mask     Device
192.168.1.1      0x1         0x2         aa:bb:cc:dd:ee:01     *        eth0
192.168.1.9      0x1         0x2         AA:BB:CC:DD:EE:02     *        eth0
192.168.1.12     0x1         0x0         00:00:00:00:00:00     *        eth0
192.168.1.13     0x1         0x0         aa:bb:cc:dd:ee:03     *        eth0
"""


def seen(ip, mac=None, hostname=None, online=True):
    return {"ip": ip, "mac": mac, "hostname": hostname, "online": online}


class MacTableTests(unittest.TestCase):
    def test_windows_and_linux_tables(self):
        expected = {"192.168.1.1": MAC_A, "192.168.1.9": MAC_B}
        for text in (WINDOWS_ARP, GERMAN_ARP, LINUX_ARP):
            with self.subTest(text=text[:20]):
                self.assertEqual(scanner.parse_mac_table(text), expected)

    def test_damaged_tables(self):
        for text in ("", "\x00\ufffd", "192.168.1.1 aa-bb-cc", "aa-bb-cc-dd-ee-01",
                     "1.2.3.4.5 aa-bb-cc-dd-ee-01", "192.168.1.1 aa-bb-cc-dd-ee-01-02"):
            with self.subTest(text=text):
                self.assertEqual(scanner.parse_mac_table(text), {})

    def test_missing_table_is_not_an_error(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError), \
                mock.patch.object(Path, "read_text", side_effect=FileNotFoundError):
            for platform in ("win32", "linux"):
                with mock.patch.object(sys, "platform", platform):
                    self.assertEqual(scanner.read_mac_table(), {})


class NetworkTests(unittest.TestCase):
    def test_uses_the_network_around_this_computer(self):
        with mock.patch.object(scanner, "own_address", return_value="192.168.7.20"):
            self.assertEqual(str(scanner.choose_network()), "192.168.7.0/24")
            self.assertEqual(str(scanner.choose_network("10.0.0.0/22")), "10.0.0.0/22")

    def test_refuses_public_and_large_networks(self):
        for text in ("8.8.8.0/24", "0.0.0.0/0", "127.0.0.0/24", "169.254.0.0/24", "100.64.0.0/24",
                     "192.168.0.0/21", "10.0.0.0/8", "fe80::/64", "home", ""):
            with self.subTest(text=text), self.assertRaises(scanner.ScanError):
                scanner.read_network(text)

    def test_vpn_address_is_not_scanned(self):
        with mock.patch.object(scanner, "own_address", return_value="100.101.102.103"):
            with self.assertRaisesRegex(scanner.ScanError, "100.101.102.0/24"):
                scanner.choose_network()


class ScanTests(unittest.TestCase):
    def scan(self, online, macs, names=None, own="192.168.1.5"):
        """Scan a made-up network where only `online` addresses answer pings."""
        def ping(ip, timeout):
            if ip != "127.0.0.1" and ip not in online:
                raise OSError("No reply")
            return 1.0

        with mock.patch.object(scanner, "own_address", return_value=own), \
                mock.patch.object(scanner, "read_mac_table", return_value=macs), \
                mock.patch.object(scanner, "look_up_name", (names or {}).get), \
                mock.patch("socket.gethostname", return_value="my-pc"):
            found = scanner.scan_network(ipaddress.IPv4Network("192.168.1.0/24"), ping)
        return {device["ip"]: device for device in found}

    def test_finds_devices_and_this_computer(self):
        found = self.scan(
            {"192.168.1.1"}, {"192.168.1.1": MAC_A}, {"192.168.1.1": "router.lan"}
        )
        self.assertEqual(found, {
            "192.168.1.1": seen("192.168.1.1", MAC_A, "router.lan"),
            "192.168.1.5": seen("192.168.1.5", store.THIS_PC, "my-pc"),
        })

    def test_silent_devices_are_found_but_not_called_online(self):
        found = self.scan({"192.168.1.1"}, {
            "192.168.1.1": MAC_A,
            "192.168.1.9": MAC_B,
            "192.168.1.30": MAC_A,  # An old address of the first device.
            "10.0.0.4": "aa:bb:cc:dd:ee:04",  # Another network.
        })
        self.assertEqual(set(found), {"192.168.1.1", "192.168.1.5", "192.168.1.9"})
        self.assertFalse(found["192.168.1.9"]["online"])

    def test_shared_mac_does_not_identify_a_device(self):
        found = self.scan({"192.168.1.1", "192.168.1.2"},
                          {"192.168.1.1": MAC_A, "192.168.1.2": MAC_A})
        self.assertIsNone(found["192.168.1.1"]["mac"])
        self.assertIsNone(found["192.168.1.2"]["mac"])

    def test_explains_when_ping_does_not_work(self):
        ping = mock.Mock(side_effect=app.PingError("Ping is not installed"))
        with self.assertRaisesRegex(scanner.ScanError, "Ping is not installed"):
            scanner.scan_network(ipaddress.IPv4Network("192.168.1.0/24"), ping)
        ping.assert_called_once()

    def test_slow_name_lookup_is_abandoned(self):
        release = threading.Event()
        self.addCleanup(release.set)
        with mock.patch.object(scanner, "NAME_SECONDS", 0.1), \
                mock.patch("socket.gethostbyaddr", lambda ip: release.wait(5)):
            start = time.perf_counter()
            self.assertIsNone(scanner.look_up_name("192.168.1.9"))
            self.assertLess(time.perf_counter() - start, 1)


class ScannerTests(unittest.TestCase):
    settings = {"enabled": True, "network": "192.168.1.0/24", "minutes": 10}

    def make(self, find, **settings):
        devices = store.DeviceStore()
        self.addCleanup(devices.close)
        made = scanner.Scanner(devices, {**self.settings, **settings}, None, find, quiet=True)
        self.addCleanup(made.stop)
        return made, devices

    def wait_until(self, condition):
        deadline = time.monotonic() + 5
        while not condition():
            self.assertLess(time.monotonic(), deadline, "took too long")
            time.sleep(0.005)

    def test_scans_at_start_and_on_request_but_never_twice_at_once(self):
        running, overlaps, scans = threading.Lock(), [], []
        go = threading.Event()

        def find(network, ping):
            overlaps.append(not running.acquire(blocking=False))
            scans.append(str(network))
            go.wait(5)
            running.release()
            return [seen("192.168.1.9", MAC_A)]

        made, devices = self.make(find)
        made.start()
        self.wait_until(lambda: scans)
        for _ in range(5):
            made.request()  # Ignored: a scan is already running.
        go.set()
        self.wait_until(lambda: not made.scanning)
        self.assertEqual(scans, ["192.168.1.0/24"])
        self.assertEqual(len(devices.devices()), 1)
        made.request()
        self.wait_until(lambda: len(scans) == 2 and not made.scanning)
        self.assertEqual(overlaps, [False, False])

    def test_disabled_scanner_never_scans(self):
        find = mock.Mock()
        made, _ = self.make(find, enabled=False)
        made.start()
        made.request()
        time.sleep(0.05)
        find.assert_not_called()
        self.assertFalse(made.scanning)

    def test_problems_are_reported_and_scanning_goes_on(self):
        find = mock.Mock(side_effect=[scanner.ScanError("No network"), ValueError("bug"), []])
        made, _ = self.make(find)
        made.scan_once()
        self.assertEqual(made.error, "No network")
        with contextlib.redirect_stderr(io.StringIO()) as output:
            made.scan_once()
        self.assertIn("ValueError: bug", output.getvalue())
        self.assertIn("failed", made.error)
        made.scan_once()
        self.assertIsNone(made.error)


class StoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "lantern.db"
        self.store = self.open()

    def open(self):
        opened = store.DeviceStore(self.path)
        self.addCleanup(opened.close)
        return opened

    def by_ip(self):
        return {device["ip"]: device for device in self.store.devices()}

    def test_name_survives_a_restart_and_a_new_address(self):
        self.store.record([seen("192.168.1.9", MAC_A, "phone")], 1000)
        self.assertTrue(self.store.update(1, "My phone", "Phones", False))
        self.store.close()
        self.store = self.open()
        self.store.record([seen("192.168.1.40", MAC_A)], 2000)
        [device] = self.store.devices()
        self.assertEqual(device, {
            "id": 1, "mac": MAC_A, "ip": "192.168.1.40", "hostname": "phone",
            "name": "My phone", "group": "Phones", "hidden": 0,
            "first_seen": 1000, "last_seen": 2000,
        })

    def test_address_taken_over_by_another_device(self):
        self.store.record([seen("192.168.1.9", MAC_A)], 1000)
        self.store.record([seen("192.168.1.9", MAC_B)], 2000)
        old, new = self.store.devices()
        self.assertEqual((old["mac"], old["ip"]), (MAC_A, None))
        self.assertEqual((new["mac"], new["ip"]), (MAC_B, "192.168.1.9"))

    def test_devices_that_swap_addresses(self):
        self.store.record([seen("192.168.1.1", MAC_A), seen("192.168.1.2", MAC_B)], 1000)
        self.store.record([seen("192.168.1.2", MAC_A), seen("192.168.1.1", MAC_B)], 2000)
        self.assertEqual({d["mac"]: d["ip"] for d in self.store.devices()},
                         {MAC_A: "192.168.1.2", MAC_B: "192.168.1.1"})

    def test_missing_mac_falls_back_to_the_address(self):
        self.store.record([seen("192.168.1.9")], 1000)
        self.store.record([seen("192.168.1.9", MAC_A)], 2000)  # Now its MAC is known.
        self.store.record([seen("192.168.1.9")], 3000)
        [device] = self.store.devices()
        self.assertEqual((device["mac"], device["last_seen"]), (MAC_A, 3000))

    def test_old_traces_never_move_a_device(self):
        self.store.record([seen("192.168.1.9", MAC_A)], 1000)
        self.store.record([seen("192.168.1.50", MAC_A, online=False),
                           seen("192.168.1.9", MAC_B, online=False)], 2000)
        [device] = self.store.devices()
        self.assertEqual((device["ip"], device["last_seen"]), ("192.168.1.9", 1000))
        self.store.record([seen("192.168.1.7", MAC_B, online=False)], 3000)
        self.assertIsNone(self.by_ip()["192.168.1.7"]["last_seen"])

    def test_used_from_many_threads(self):
        def work(number):
            for turn in range(20):
                self.store.record([seen(f"192.168.1.{number}", f"aa:bb:cc:dd:ee:{number:02}")], turn)
                self.store.update(1, f"Name {number}", None, False)
                self.store.devices()

        threads = [threading.Thread(target=work, args=(n,)) for n in range(10, 18)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(self.store.devices()), 8)

    def test_unusable_files_are_explained(self):
        newer = self.path.with_name("newer.db")
        with contextlib.closing(sqlite3.connect(newer)) as db:
            db.execute("PRAGMA user_version = 99")
        broken = self.path.with_name("broken.db")
        broken.write_bytes(b"not a database" * 100)
        for path, expected in ((newer, "newer LANtern"), (broken, "could not be opened")):
            with self.subTest(path=path.name):
                with self.assertRaisesRegex(store.StoreError, expected):
                    store.DeviceStore(path)


class FoundDevicesTests(unittest.TestCase):
    def names(self, config_hosts, *found, now=1000):
        devices = store.DeviceStore()
        self.addCleanup(devices.close)
        devices.record(found, 1000)
        config = {"devices": [{"name": "Mine", "host": host} for host in config_hosts]}
        return [d["name"] for d in app.found_devices(config, devices, now)[0]]

    def test_config_devices_win(self):
        found = seen("192.168.1.9", MAC_A, "printer.lan")
        self.assertEqual(self.names([], found), ["printer"])
        self.assertEqual(self.names(["192.168.1.9"], found), [])
        self.assertEqual(self.names(["Printer.local"], found), [])
        self.assertEqual(self.names(["192.168.1.90"], found), ["printer"])
        this_pc = seen("192.168.1.5", store.THIS_PC, "my-pc")
        self.assertEqual(self.names(["localhost"], this_pc), [])

    def test_address_is_the_last_choice_for_a_name(self):
        self.assertEqual(self.names([], seen("192.168.1.9")), ["192.168.1.9"])

    def test_new_badge_ends_and_lost_address_is_offline(self):
        devices = store.DeviceStore()
        self.addCleanup(devices.close)
        devices.record([seen("192.168.1.9", MAC_A)], 1000)
        devices.record([seen("192.168.1.9", MAC_B)], 1000 + app.NEW_SECONDS)
        (old, new), _ = app.found_devices({"devices": []}, devices, 1000 + app.NEW_SECONDS)
        self.assertEqual((old["new"], new["new"]), (False, True))
        with mock.patch("socket.getaddrinfo", side_effect=AssertionError):
            result = app.check_device(old, timeout=1)
        self.assertEqual(result["error"], "Not found on the network")


if __name__ == "__main__":
    unittest.main()
