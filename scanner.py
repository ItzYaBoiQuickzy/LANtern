"""Finds the devices on the local network."""

import ipaddress
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from store import THIS_PC

HOME_NETWORKS = [
    ipaddress.IPv4Network(network)
    for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
]
MAX_ADDRESSES = 1024
PARALLEL_PINGS = 64
PING_SECONDS = 1
NAME_SECONDS = 2


class ScanError(Exception):
    """A scan that cannot run, described in words the user can act on."""


def call_with_timeout(timeout, function, *args):
    """Call a function that cannot be interrupted, waiting `timeout` seconds at most.

    It runs in its own thread. If it is too slow, that thread is left to finish by
    itself and TimeoutError is raised.
    """
    answer = queue.SimpleQueue()

    def run():
        try:
            answer.put((function(*args), None))
        except Exception as error:  # Raised again below, where it can be handled.
            answer.put((None, error))

    threading.Thread(target=run, daemon=True).start()
    try:
        result, error = answer.get(timeout=timeout)
    except queue.Empty:
        raise TimeoutError from None
    if error is not None:
        raise error
    return result


def read_network(text):
    """Turn text like 192.168.1.0/24 into a network that is fine to scan."""
    try:
        network = ipaddress.IPv4Network(text, strict=False)
    except ValueError:
        raise ScanError(f'"{text}" is not a network. Write it like 192.168.1.0/24') from None
    if not any(network.subnet_of(home) for home in HOME_NETWORKS):
        raise ScanError(f"{network} is not a private home network, so it is not scanned")
    if network.num_addresses > MAX_ADDRESSES:
        raise ScanError(f"{network} has more than {MAX_ADDRESSES} addresses. Use a smaller one")
    return network


def own_address():
    """Return this computer's IPv4 address on its main network."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            # This sends nothing. It only makes the system pick a network adapter.
            probe.connect(("192.0.2.1", 9))
        except OSError:
            raise ScanError("This computer is not connected to a network") from None
        return probe.getsockname()[0]


def choose_network(override=None):
    """Use the configured network, or else the 256 addresses around this computer."""
    # shortcut: assumes a /24, as nearly all home routers use. Others set scan.network.
    return read_network(override or f"{own_address()}/24")


def parse_mac_table(text):
    """Read "arp -a" from Windows or /proc/net/arp from Linux into {ip: mac}."""
    table = {}
    for line in text.splitlines():
        ip = re.search(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])", line)
        mac = re.search(r"(?<![\w:-])[0-9a-f]{2}(?:[:-][0-9a-f]{2}){5}(?![\w:-])", line, re.I)
        # Linux marks an address that never answered with the flags 0x0.
        if not ip or not mac or re.search(r"\s0x0\s", line):
            continue
        address = mac[0].lower().replace("-", ":")
        shared = int(address[:2], 16) & 1  # Broadcast and multicast, not one device.
        if not shared and address != "00:00:00:00:00:00":
            table[ip[0]] = address
    return table


def read_mac_table():
    """Return the addresses this computer has recently talked to, as {ip: mac}."""
    try:
        if sys.platform != "win32":
            return parse_mac_table(Path("/proc/net/arp").read_text("ascii", "replace"))
        windows = os.environ.get("SystemRoot", r"C:\Windows")
        result = subprocess.run(
            [os.path.join(windows, "System32", "arp.exe"), "-a"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return parse_mac_table(result.stdout.decode("ascii", "replace"))
    except (OSError, subprocess.TimeoutExpired):
        return {}  # Devices are then recognised by IP address instead.


def look_up_name(ip):
    """Ask the network for a device's name. Returns None if nobody knows it."""
    try:
        name = call_with_timeout(NAME_SECONDS, socket.gethostbyaddr, ip)[0]
    except (OSError, UnicodeError):
        return None
    return name if name and name != ip else None


def scan_network(network, ping):
    """Ping every address, then collect the MAC address and name of what is there."""
    try:
        ping("127.0.0.1", 5)  # If even this fails, every device would look offline.
    except OSError as error:
        raise ScanError(f"This computer cannot ping: {error}") from None
    try:
        own_ip = own_address()
    except ScanError:
        own_ip = None

    def answers(ip):
        try:
            ping(ip, PING_SECONDS)
            return True
        except OSError:
            return ip == own_ip

    addresses = [str(address) for address in network.hosts()]
    with ThreadPoolExecutor(max_workers=PARALLEL_PINGS) as pool:
        online = [ip for ip, here in zip(addresses, pool.map(answers, addresses)) if here]
        macs = read_mac_table()
        # A Wi-Fi extender can answer for several devices with one MAC address.
        # It then says nothing about which device is which.
        uses = Counter(macs.get(ip) for ip in online)
        found = [
            {"ip": ip, "mac": macs.get(ip) if uses[macs.get(ip)] == 1 else None, "online": True}
            for ip in online
        ]
        for device in found:
            if device["ip"] == own_ip:  # The table never lists this computer.
                device["mac"] = THIS_PC
        # Some devices ignore pings but still show up in the table.
        in_network = set(addresses)
        found += [
            {"ip": ip, "mac": mac, "online": False}
            for ip, mac in macs.items()
            if ip in in_network and ip not in online and mac not in uses
        ]
        names = pool.map(look_up_name, [device["ip"] for device in found])
        for device, name in zip(found, names):
            device["hostname"] = socket.gethostname() if device["ip"] == own_ip else name
    return found


class Scanner:
    """Scans in one background thread, so two scans can never overlap."""

    def __init__(self, store, settings, ping, find_devices=scan_network, quiet=False):
        self.enabled = settings["enabled"]
        self.scanning = False
        self.network = None
        self.last_scan = None
        self.error = None
        self._settings = settings
        self._store = store
        self._ping = ping
        self._find_devices = find_devices
        self._quiet = quiet
        self._wake = threading.Event()
        self._stopped = False

    def start(self):
        if self.enabled:
            self.scanning = True
            threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self._stopped = True
        self._wake.set()

    def request(self):
        """Scan as soon as possible, unless a scan is already running."""
        if self.enabled and not self.scanning:
            self.scanning = True
            self._wake.set()

    def _run(self):
        while not self._stopped:
            self._wake.clear()
            self.scan_once()
            self._wake.wait(self._settings["minutes"] * 60)

    def scan_once(self):
        self.scanning = True
        try:
            network = str(choose_network(self._settings["network"]))
            if network != self.network and not self._quiet:
                print(f"Looking for devices on {network}", flush=True)
            self.network = network
            found = self._find_devices(read_network(network), self._ping_unless_stopped)
            if not self._stopped:
                self.last_scan = int(time.time())
                self._store.record(found, self.last_scan)
            self.error = None
        except ScanError as error:
            self.error = str(error)
        except Exception:  # Keep scanning later, whatever went wrong this time.
            if not self._stopped:
                traceback.print_exc()
            self.error = "The scan failed. The terminal shows why"
        finally:
            self.scanning = False

    def _ping_unless_stopped(self, address, timeout):
        if self._stopped:
            raise OSError("LANtern is closing")
        return self._ping(address, timeout)
