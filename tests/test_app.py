import contextlib
import errno
import io
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app

DEVICE = {"name": "Router", "host": "192.168.1.1", "port": 80}


class LoadConfigTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "config.json"

    def load(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")
        return app.load_config(self.path)

    def assert_error(self, data, *expected):
        with self.assertRaises(app.ConfigError) as caught:
            self.load(data)
        for text in expected:
            self.assertIn(text, str(caught.exception))

    def test_example_config_is_valid(self):
        config = app.load_config(ROOT / "config.example.json")
        self.assertEqual(config["server"]["host"], "127.0.0.1")
        self.assertTrue(config["devices"])

    def test_defaults_to_localhost(self):
        config = self.load({"devices": [DEVICE]})
        self.assertEqual(config["server"], {"host": "127.0.0.1", "port": 8080})
        self.assertEqual(config["timeout_seconds"], 2)
        self.assertEqual(config["refresh_seconds"], 30)
        self.assertEqual(config["devices"], [{**DEVICE, "group": None}])

    def test_empty_device_list_is_allowed(self):
        self.assertEqual(self.load({"devices": []})["devices"], [])

    def test_accepts_utf8_with_bom(self):
        self.path.write_text(json.dumps({"devices": []}), encoding="utf-8-sig")
        self.assertEqual(app.load_config(self.path)["devices"], [])

    def test_missing_file_uses_the_defaults(self):
        config = app.load_config(self.path)
        self.assertEqual(config["devices"], [])
        self.assertEqual(config["server"]["host"], "127.0.0.1")
        self.assertEqual(config["scan"], {"enabled": True, "network": None, "minutes": 10})

    def test_scan_settings(self):
        config = self.load({"scan": {"enabled": False, "network": "192.168.5.7/24", "minutes": 60}})
        self.assertEqual(
            config["scan"], {"enabled": False, "network": "192.168.5.0/24", "minutes": 60}
        )
        for scan in ([], {"enabled": "no"}, {"minutes": 0}, {"minutes": True}, {"network": None},
                     {"network": "8.8.8.0/24"}, {"network": "10.0.0.0/8"}, {"network": "home"},
                     {"enabeld": False}):
            with self.subTest(scan=scan):
                self.assert_error({"scan": scan}, '"scan"')

    def test_hidden_txt_ending_is_explained(self):
        self.path.with_name("config.json.txt").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(app.ConfigError, "Rename it to config.json"):
            app.load_config(self.path)

    def test_misspelled_settings_get_a_suggestion(self):
        cases = [
            ({"refresh_second": 5, "devices": []}, '"refresh_seconds"'),
            ({"device": []}, '"devices"'),
            ({"server": {"prot": 80}, "devices": []}, '"port"'),
            ({"devices": [{**DEVICE, "grop": "Network"}]}, '"group"'),
            ({"devices": [{"name": "Router", "host": "192.168.1.1", "PORT": 80}]}, '"port"'),
        ]
        for data, expected in cases:
            with self.subTest(expected=expected):
                self.assert_error(data, "Did you mean", expected)

    def test_unrelated_extra_keys_are_allowed(self):
        self.load({"_comment": "Mine", "devices": [{**DEVICE, "note": "In the hall"}]})

    def test_broken_json_gives_line_number(self):
        self.path.write_text('{\n  "devices": [\n  oops\n]}', encoding="utf-8")
        with self.assertRaisesRegex(app.ConfigError, "line 3"):
            app.load_config(self.path)

    def test_wrong_shapes(self):
        self.assert_error([], "config.json", "object")
        self.assert_error({"devices": {}}, '"devices"', "list")
        self.assert_error({"devices": ["Router"]}, "Device 1", "object")
        self.assert_error({"server": [], "devices": []}, '"server"', "object")

    def test_missing_or_empty_device_fields(self):
        for key in ("name", "host"):
            with self.subTest(missing=key):
                broken = {k: v for k, v in DEVICE.items() if k != key}
                self.assert_error({"devices": [DEVICE, broken]}, "Device 2", f'"{key}"')
        self.assert_error({"devices": [{**DEVICE, "name": " "}]}, '"name"')

    def test_port_is_optional(self):
        config = self.load({"devices": [{"name": "Phone", "host": "192.168.1.9"}]})
        self.assertIsNone(config["devices"][0]["port"])

    def test_host_cannot_look_like_a_command_option(self):
        self.assert_error({"devices": [{**DEVICE, "host": "-t"}]}, "Router", '"host"')

    def test_bad_ports(self):
        for port in (0, 65536, -1, "80", 80.5, True, None):
            with self.subTest(port=port):
                self.assert_error({"devices": [{**DEVICE, "port": port}]}, "Router", "65535")
                self.assert_error({"server": {"port": port}, "devices": []}, '"server"', "65535")

    def test_bad_timeouts(self):
        for timeout in (0, -1, 31, "2", True, None, float("nan")):
            with self.subTest(timeout=timeout):
                self.assert_error(
                    {"timeout_seconds": timeout, "devices": []}, '"timeout_seconds"'
                )

    def test_refresh_seconds(self):
        for refresh in (0, 5, 3600):
            with self.subTest(refresh=refresh):
                config = self.load({"refresh_seconds": refresh, "devices": []})
                self.assertEqual(config["refresh_seconds"], refresh)
        for refresh in (-1, 1, 3601, "30", True, None, float("nan")):
            with self.subTest(refresh=refresh):
                self.assert_error(
                    {"refresh_seconds": refresh, "devices": []}, '"refresh_seconds"'
                )

    def test_device_groups(self):
        config = self.load({"devices": [{**DEVICE, "group": " Network "}]})
        self.assertEqual(config["devices"][0]["group"], "Network")
        for group in ("", 5, None):
            with self.subTest(group=group):
                self.assert_error(
                    {"devices": [{**DEVICE, "group": group}]}, "Router", '"group"'
                )


class CheckTests(unittest.TestCase):
    def open_socket(self, listen):
        sock = socket.socket()
        self.addCleanup(sock.close)
        sock.bind(("127.0.0.1", 0))
        if listen:
            sock.listen()
        return {"name": "Test", "host": "127.0.0.1", "port": sock.getsockname()[1]}

    def test_online_device(self):
        result = app.check_device(self.open_socket(listen=True), timeout=2)
        self.assertEqual(result["status"], "online")
        self.assertGreaterEqual(result["response_ms"], 0)
        self.assertIsNone(result["error"])

    def test_offline_device(self):
        # The port is reserved but nothing is listening on it.
        result = app.check_device(self.open_socket(listen=False), timeout=0.3)
        self.assertEqual(result["status"], "offline")
        self.assertIsNone(result["response_ms"])
        # Windows retries refused connections, so it may time out first.
        self.assertIn(result["error"], ("Connection refused", "Timed out"))

    def test_malformed_hostname_is_offline(self):
        result = app.check_device({**DEVICE, "host": "a" * 64 + ".test"}, timeout=0.3)
        self.assertEqual(result["status"], "offline")

    def test_offline_reasons(self):
        cases = [
            (socket.gaierror(), "Hostname not found"),
            (TimeoutError(), "Timed out"),
            (ConnectionRefusedError(), "Connection refused"),
            (OSError(errno.EHOSTUNREACH, ""), "Network unreachable"),
            (OSError(errno.ENETUNREACH, ""), "Network unreachable"),
            (UnicodeError(), "Invalid hostname"),
            (OSError(), "Connection failed"),
        ]
        for error, expected in cases:
            with self.subTest(expected=expected):
                with mock.patch.object(app, "reach", side_effect=error):
                    result = app.check_device(DEVICE, timeout=1)
                self.assertEqual(result["status"], "offline")
                self.assertEqual(result["error"], expected)

    def check_with_dead_addresses(self, dead, live=()):
        """Check a hostname whose `dead` addresses never answer, and time it."""
        real_connect = socket.socket.connect

        def connect(sock, address):
            if address in live:
                return real_connect(sock, address)
            time.sleep(sock.gettimeout())
            raise TimeoutError

        found = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", address)
                 for address in (*dead, *live)]
        with mock.patch("socket.getaddrinfo", return_value=found), \
                mock.patch.object(socket.socket, "connect", connect):
            start = time.perf_counter()
            result = app.check_device({**DEVICE, "host": "nas.test"}, timeout=0.5)
            return result, time.perf_counter() - start

    def test_timeout_covers_all_addresses_together(self):
        dead = [("192.0.2.1", 80), ("192.0.2.2", 80), ("192.0.2.3", 80)]
        result, elapsed = self.check_with_dead_addresses(dead)
        self.assertEqual(result["error"], "Timed out")
        self.assertLess(elapsed, 1)

    def test_dead_address_leaves_time_for_a_working_one(self):
        device = self.open_socket(listen=True)
        live = [(device["host"], device["port"])]
        result, _ = self.check_with_dead_addresses([("192.0.2.1", 80)], live)
        self.assertEqual(result["status"], "online")

    def test_timeout_covers_a_slow_name_lookup(self):
        release = threading.Event()
        self.addCleanup(release.set)
        with mock.patch("socket.getaddrinfo", lambda *args, **kwargs: release.wait(3)):
            start = time.perf_counter()
            result = app.check_device({**DEVICE, "host": "nas.test"}, timeout=0.5)
            elapsed = time.perf_counter() - start
        self.assertEqual(result["error"], "Timed out")
        self.assertLess(elapsed, 1)

    def test_check_all_with_no_devices(self):
        self.assertEqual(app.check_all([], timeout=1), [])

    def test_check_all_runs_in_parallel(self):
        # The barrier only opens once all three checks are running together.
        barrier = threading.Barrier(3)

        def fake_check(device, timeout):
            barrier.wait(timeout=5)
            return device

        with mock.patch.object(app, "check_device", fake_check):
            self.assertEqual(app.check_all([1, 2, 3], timeout=1), [1, 2, 3])

    def test_check_all_keeps_config_order(self):
        def fake_check(delay, timeout):
            time.sleep(delay)
            return delay

        with mock.patch.object(app, "check_device", fake_check):
            self.assertEqual(app.check_all([0.1, 0.05, 0], timeout=1), [0.1, 0.05, 0])


class PingTests(unittest.TestCase):
    def ping(self, platform, output=b"", code=0, error=None):
        """Check a device without a port, with a made-up answer from ping."""
        result = subprocess.CompletedProcess([], code, stdout=output)
        found = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.9", 0))]
        with mock.patch.object(sys, "platform", platform), \
                mock.patch("socket.getaddrinfo", return_value=found), \
                mock.patch("subprocess.run", return_value=result, side_effect=error) as run:
            device = {"name": "Phone", "group": None, "host": "phone.test", "port": None}
            return app.check_device(device, timeout=1), run

    def test_windows_replies_in_many_languages(self):
        replies = [
            ("cp437", "Reply from 192.168.1.9: bytes=32 time=3ms TTL=64", 3),
            ("cp437", "Reply from 192.168.1.9: bytes=32 time<1ms TTL=128", 1),
            ("cp850", "Antwort von 192.168.1.9: Bytes=32 Zeit=12ms TTL=64", 12),
            ("cp850", "Réponse de 192.168.1.9 : octets=32 temps<1 ms TTL=64", 1),
            ("cp866", "Ответ от 192.168.1.9: число байт=32 время=3мс TTL=64", 3),
            ("cp932", "192.168.1.9 からの応答: バイト数 =32 時間 =3ms TTL=64", 3),
        ]
        for encoding, line, expected in replies:
            with self.subTest(line=line):
                result, _ = self.ping("win32", f"\r\n{line}\r\n".encode(encoding))
                self.assertEqual(result["status"], "online")
                self.assertEqual(result["response_ms"], expected)

    def test_windows_unreachable_is_offline_despite_success_code(self):
        replies = [
            ("cp437", "Reply from 192.168.1.5: Destination host unreachable.\r\n"
                      "    Packets: Sent = 1, Received = 1, Lost = 0 (0% loss),"),
            ("cp850", "Antwort von 192.168.1.5: Zielhost nicht erreichbar.\r\n"
                      "    Pakete: Gesendet = 1, Empfangen = 1, Verloren = 0"),
            ("cp437", "Reply from 192.168.1.1: TTL expired in transit."),
        ]
        for encoding, output in replies:
            with self.subTest(output=output):
                result, _ = self.ping("win32", output.encode(encoding), code=0)
                self.assertEqual(result["status"], "offline")
                self.assertEqual(result["error"], "No reply to ping")

    def test_linux_replies(self):
        for line, expected in (
            (b"64 bytes from 192.168.1.9: icmp_seq=1 ttl=64 time=0.345 ms\n", 0.3),
            (b"64 bytes from 192.168.1.9: seq=0 ttl=64 time=12 ms\n", 12),
        ):
            with self.subTest(line=line):
                result, _ = self.ping("linux", line)
                self.assertEqual(result["status"], "online")
                self.assertEqual(result["response_ms"], expected)
        unreachable = b"From 192.168.1.5 icmp_seq=1 Destination Host Unreachable\n"
        result, _ = self.ping("linux", unreachable, code=1)
        self.assertEqual(result["error"], "No reply to ping")

    def test_damaged_output_is_offline(self):
        for platform in ("win32", "linux"):
            for output in (b"", b"\xff\x00\xfe", b"bytes=32 time=ms TTL=64", b"ttl=64 time= ms"):
                with self.subTest(platform=platform, output=output):
                    result, _ = self.ping(platform, output)
                    self.assertEqual(result["status"], "offline")

    def test_ping_problems_are_explained(self):
        for platform in ("win32", "linux"):
            with self.subTest(platform=platform):
                result, _ = self.ping(platform, error=FileNotFoundError())
                self.assertEqual(result["error"], "Ping is not installed")
                result, _ = self.ping(platform, error=subprocess.TimeoutExpired("ping", 1))
                self.assertEqual(result["error"], "No reply to ping")
                result, _ = self.ping(platform, code=2)
                self.assertEqual(result["error"], "Ping failed")

    def test_command_gets_a_plain_address_and_no_shell(self):
        for platform in ("win32", "linux"):
            with self.subTest(platform=platform):
                _, run = self.ping(platform)
                [command] = run.call_args.args
                self.assertIsInstance(command, list)
                self.assertEqual(command[-1], "192.168.1.9")
                self.assertFalse(run.call_args.kwargs.get("shell"))

    def test_real_ping_of_this_computer(self):
        device = {"name": "Me", "group": None, "host": "127.0.0.1", "port": None}
        result = app.check_device(device, timeout=5)
        if result["error"] in ("Ping is not installed", "Ping failed"):
            self.skipTest(result["error"])
        self.assertEqual(result["status"], "online", result["error"])


class ServerTests(unittest.TestCase):
    def setUp(self):
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        self.device = {
            "name": "Test", "host": "127.0.0.1", "port": listener.getsockname()[1]
        }
        self.config = {
            "server": {"host": "127.0.0.1", "port": 0},  # 0 picks a free port.
            "timeout_seconds": 2,
            "refresh_seconds": 30,
            "devices": [self.device],
        }
        self.server = app.LanternServer(self.config)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.store.close)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.05,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def get(self, path):
        url = f"http://127.0.0.1:{self.server.server_port}{path}"
        return urllib.request.urlopen(url, timeout=5)

    def test_api_status(self):
        with self.get("/api/status") as response:
            self.assertIn("application/json", response.headers["Content-Type"])
            data = json.load(response)
        self.assertRegex(data["checked_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(data["refresh_seconds"], 30)
        self.assertIs(data["demo"], False)
        [result] = data["devices"]
        self.assertEqual({k: result[k] for k in self.device}, self.device)
        self.assertEqual(result["status"], "online")
        self.assertIsInstance(result["response_ms"], float)

    def test_dashboard_files(self):
        expected = {"/": "text/html", "/?x=1": "text/html",
                    "/style.css": "text/css", "/app.js": "text/javascript"}
        for path, content_type in expected.items():
            with self.subTest(path=path), self.get(path) as response:
                self.assertIn(content_type, response.headers["Content-Type"])
                self.assertTrue(response.read())

    def test_project_files_are_not_served(self):
        paths = ("/config.json", "/app.py", "/.git/config", "/../config.json",
                 "/static/../config.json", "/%2e%2e/config.json")
        for path in paths:
            with self.subTest(path=path):
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    self.get(path)
                self.assertEqual(caught.exception.code, 404)
                caught.exception.close()

    def test_other_websites_cannot_read_a_local_dashboard(self):
        def status_for(host):
            request = urllib.request.Request(
                f"http://127.0.0.1:{self.server.server_port}/api/status",
                headers={"Host": host},
            )
            try:
                with urllib.request.urlopen(request, timeout=5) as response:
                    return response.status
            except urllib.error.HTTPError as error:
                error.close()
                return error.code

        for host in ("127.0.0.1:8080", "localhost:8080", "LOCALHOST"):
            with self.subTest(host=host):
                self.assertEqual(status_for(host), 200)
        for host in ("evil.test", "evil.test:8080", "127.evil.test", "localhost.evil.test"):
            with self.subTest(host=host):
                self.assertEqual(status_for(host), 403)
        # With LAN access on, people may use any name for this computer.
        self.config["server"]["host"] = "0.0.0.0"
        self.assertEqual(status_for("mypc.lan:8080"), 200)

    def test_disconnects_are_quiet_but_real_errors_are_shown(self):
        errors = {ConnectionResetError: False, ConnectionAbortedError: False,
                  BrokenPipeError: False, ValueError: True}
        for error, shown in errors.items():
            with self.subTest(error=error.__name__), \
                    mock.patch.object(app, "build_status", side_effect=error), \
                    contextlib.redirect_stderr(io.StringIO()) as output:
                # The server reports an error before it closes the connection.
                with self.assertRaises(ConnectionError):
                    self.get("/api/status")
                self.assertEqual("Traceback" in output.getvalue(), shown)

    def test_port_in_use_is_an_error(self):
        self.config["server"]["port"] = self.server.server_port
        with self.assertRaises(OSError):
            app.LanternServer(self.config)

    def test_local_only_hosts(self):
        self.assertTrue(app.is_local_only("127.0.0.1"))
        self.assertTrue(app.is_local_only("localhost"))
        self.assertFalse(app.is_local_only("0.0.0.0"))
        self.assertFalse(app.is_local_only("192.168.1.5"))


class EditTests(unittest.TestCase):
    def setUp(self):
        config = {
            "server": {"host": "127.0.0.1", "port": 0},
            "timeout_seconds": 1,
            "refresh_seconds": 30,
            "devices": [],
        }
        self.server = app.LanternServer(config)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.store.close)
        self.server.scanner.enabled = True  # Never started, so nothing is scanned.
        self.server.store.record(
            [{"ip": "192.168.1.9", "mac": None, "hostname": "phone.lan", "online": True}], 1000
        )
        thread = threading.Thread(target=self.server.serve_forever, args=(0.05,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.change = {"id": 1, "name": "My phone", "group": " Phones ", "hidden": False}

    def post(self, path, data, **headers):
        """Send a request like LANtern's own page does. Returns (code, answer)."""
        headers = {"Content-Type": "application/json", "Origin": self.origin,
                   **{key.replace("_", "-"): value for key, value in headers.items()}}
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.server.server_port}{path}", body,
            {key: value for key, value in headers.items() if value is not None},
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    def device(self):
        [device] = self.server.store.devices()
        return device

    def test_rename_group_and_hide(self):
        self.assertEqual(self.post("/api/device", self.change)[0], 200)
        self.assertEqual((self.device()["name"], self.device()["group"]), ("My phone", "Phones"))
        self.assertEqual(self.post("/api/device", {**self.change, "hidden": True})[0], 200)
        visible, hidden = app.found_devices({"devices": []}, self.server.store, 1000)
        self.assertEqual(visible, [])
        self.assertEqual(hidden[0]["name"], "My phone")
        # An empty name goes back to the one the device gave itself.
        self.post("/api/device", {**self.change, "name": " "})
        [visible], _ = app.found_devices({"devices": []}, self.server.store, 1000)
        self.assertEqual(visible["name"], "phone")

    def test_other_websites_cannot_change_anything(self):
        port = self.server.server_port
        for origin in (None, "null", "http://evil.test", f"http://evil.test:{port}",
                       "http://127.0.0.1:1", f"https://127.0.0.1:{port}",
                       f"http://127.0.0.1.evil.test:{port}", "http://127.0.0.1:port"):
            for host in ("127.0.0.1", "0.0.0.0"):  # The second turns LAN access on.
                with self.subTest(origin=origin, host=host):
                    self.server.config["server"]["host"] = host
                    code, _ = self.post("/api/device", self.change, Origin=origin)
                    self.assertEqual(code, 403)
        self.assertEqual(self.post("/api/scan", {}, Origin="http://evil.test")[0], 403)
        self.assertIsNone(self.device()["name"])
        self.assertFalse(self.server.scanner.scanning)

    def test_other_computers_cannot_change_anything(self):
        self.server.config["server"]["host"] = "0.0.0.0"
        with mock.patch.object(app.RequestHandler, "_is_this_pc", return_value=False):
            self.assertEqual(self.post("/api/device", self.change)[0], 403)
            self.assertEqual(self.post("/api/scan", {})[0], 403)
            with urllib.request.urlopen(self.origin + "/api/status", timeout=5) as response:
                self.assertIs(json.load(response)["can_edit"], False)
        self.assertIsNone(self.device()["name"])

    def test_only_json_is_accepted(self):
        for content_type in ("text/plain", "application/x-www-form-urlencoded"):
            with self.subTest(content_type=content_type):
                code, _ = self.post("/api/device", self.change, Content_Type=content_type)
                self.assertEqual(code, 415)
        self.assertEqual(self.post("/api/device", b"{oops")[0], 400)
        self.assertEqual(self.post("/api/device", b"[" * 9000)[0], 400)
        self.assertEqual(self.post("/api/device", b" " * 10_001)[0], 413)

    def test_bad_changes_are_refused(self):
        for change, expected in (
            ([], 400), ({"id": 1}, 400), ({**self.change, "mac": "x"}, 400),
            ({**self.change, "id": "1"}, 400), ({**self.change, "id": True}, 400),
            ({**self.change, "id": 99}, 404), ({**self.change, "hidden": 1}, 400),
            ({**self.change, "name": 5}, 400), ({**self.change, "name": "x" * 101}, 400),
        ):
            with self.subTest(change=change):
                self.assertEqual(self.post("/api/device", change)[0], expected)
        self.assertEqual(self.post("/api/other", {})[0], 404)
        self.assertIsNone(self.device()["name"])

    def test_scan_now(self):
        self.assertEqual(self.post("/api/scan", {})[0], 200)
        self.assertTrue(self.server.scanner.scanning)
        self.server.scanner.enabled = False
        self.assertEqual(self.post("/api/scan", {})[0], 409)


class DemoTests(unittest.TestCase):
    def test_demo_never_uses_the_network(self):
        with mock.patch("socket.create_connection") as connect, \
                mock.patch("socket.getaddrinfo") as lookup:
            data = app.build_status(app.demo_config(), demo=True)
        connect.assert_not_called()
        lookup.assert_not_called()
        self.assertIs(data["demo"], True)
        self.assertEqual({d["status"] for d in data["devices"]}, {"online", "offline"})

    def test_demo_discovery_never_uses_the_network(self):
        with mock.patch.object(app, "DEMO_SCAN_SECONDS", 0), \
                mock.patch("socket.socket", side_effect=AssertionError), \
                mock.patch("socket.getaddrinfo", side_effect=AssertionError), \
                mock.patch("subprocess.run", side_effect=AssertionError):
            store = app.DeviceStore()
            self.addCleanup(store.close)
            config = app.demo_config()
            scanner = app.Scanner(store, config["scan"], app.ping, app.demo_scan, quiet=True)
            scanner.scan_once()
            data = app.build_status(config, True, store, scanner)
        self.assertIsNone(data["scan"]["error"])
        found = [d for d in data["devices"] if d["id"] is not None]
        self.assertEqual([d["name"] for d in found], ["living-room-tv", "tablet", "192.168.1.77"])
        self.assertTrue(all(d["new"] for d in found))

    def test_demo_results_look_like_real_ones(self):
        device = {**DEVICE, "group": None}
        with mock.patch("socket.create_connection", side_effect=TimeoutError):
            real = app.check_device(device, timeout=1)
        for result in app.demo_results(app.demo_config()["devices"]):
            with self.subTest(name=result["name"]):
                self.assertEqual(set(result), set(real))
                online = result["status"] == "online"
                self.assertEqual(result["response_ms"] is not None, online)
                self.assertEqual(result["error"] is None, online)

    def test_demo_is_local_and_ignores_the_config_file(self):
        with mock.patch.object(app, "load_config", side_effect=AssertionError), \
                mock.patch.object(app, "LanternServer", side_effect=OSError) as server, \
                contextlib.redirect_stderr(io.StringIO()) as output:
            self.assertEqual(app.main(["--demo", "--port", "8081"]), 1)
        [config], options = server.call_args
        self.assertEqual(config["server"], {"host": "127.0.0.1", "port": 8081})
        self.assertEqual(options, {"demo": True})
        self.assertIn("--port", output.getvalue())

    def test_bad_port_option(self):
        for port in ("0", "65536", "web"):
            with self.subTest(port=port), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    app.parse_args(["--port", port])


if __name__ == "__main__":
    unittest.main()
