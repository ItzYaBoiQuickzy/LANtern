"""LANtern: your little window into the network."""

import argparse
import difflib
import errno
import json
import math
import os
import queue
import random
import re
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"

STATIC_DIR = Path(__file__).resolve().parent / "static"
# Only these files are ever served, so config.json can never leak.
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}

DEFAULT_HOST = "127.0.0.1"  # Only this computer can connect.
DEFAULT_PORT = 8080
DEFAULT_TIMEOUT = 2
MAX_TIMEOUT = 30
DEFAULT_REFRESH = 30
MIN_REFRESH = 5
MAX_REFRESH = 3600
MAX_PARALLEL_CHECKS = 32

# Made-up devices for --demo: name, group, host, port, then either the usual
# response time in ms or the reason it is offline.
DEMO_DEVICES = [
    ("Router", "Network", "192.168.1.1", 80, 2.4),
    ("Printer", "Network", "printer.local", 9100, "Hostname not found"),
    ("File server", "Servers", "192.168.1.20", 445, 3.8),
    ("Media server", "Servers", "192.168.1.30", 8096, 6.1),
    ("Backup Pi", "Servers", "192.168.1.50", 22, "Timed out"),
    ("Home Assistant", "Smart home", "192.168.1.40", 8123, 4.7),
]
DEMO_REFRESH = 5


class ConfigError(Exception):
    """A problem in config.json, described in words the user can act on."""


def load_config(path=CONFIG_PATH):
    """Read and validate the config file, filling in defaults."""
    path = Path(path)
    try:
        # utf-8-sig also accepts the invisible marker some Windows editors add.
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        if path.with_name(path.name + ".txt").exists():
            raise ConfigError(
                f"Found {path.name}.txt. Rename it to {path.name}. "
                "(Windows may be hiding the .txt ending.)"
            ) from None
        windows = sys.platform == "win32"
        copy, python = ("copy", "py") if windows else ("cp", "python3")
        raise ConfigError(
            f"{path.name} was not found. Create it from the example, then add "
            f"your devices:\n  {copy} config.example.json {path.name}\n"
            f"Just want a look first? Try the demo:\n  {python} app.py --demo"
        ) from None
    except json.JSONDecodeError as error:
        raise ConfigError(
            f"{path.name} is not valid JSON. Look near line {error.lineno}, "
            f"column {error.colno}: {error.msg}.\n"
            "Often this is a missing comma, or an extra comma after the last item, "
            "on that line or the one before."
        ) from None
    except UnicodeDecodeError:
        raise ConfigError(f"{path.name} must be saved as UTF-8 text.") from None
    except OSError as error:
        raise ConfigError(f"{path.name} could not be read: {error}") from None

    _require_object(raw, path.name)
    _reject_misspellings(
        raw, path.name, ("server", "timeout_seconds", "refresh_seconds", "devices")
    )
    server = raw.get("server", {})
    _require_object(server, '"server"')
    _reject_misspellings(server, '"server"', ("host", "port"))

    timeout = raw.get("timeout_seconds", DEFAULT_TIMEOUT)
    if not _is_number(timeout) or not 0 < timeout <= MAX_TIMEOUT:
        raise ConfigError(
            f'"timeout_seconds" must be a number above 0 and up to {MAX_TIMEOUT}.'
        )

    refresh = raw.get("refresh_seconds", DEFAULT_REFRESH)
    if not _is_number(refresh) or not (
        refresh == 0 or MIN_REFRESH <= refresh <= MAX_REFRESH
    ):
        raise ConfigError(
            f'"refresh_seconds" must be a number from {MIN_REFRESH} to '
            f"{MAX_REFRESH}, or 0 to turn auto refresh off."
        )

    devices = raw.get("devices")
    if not isinstance(devices, list):
        raise ConfigError('"devices" must be a list, like "devices": [ ... ].')

    return {
        "server": {
            "host": _read_text(server, "host", '"server"', DEFAULT_HOST),
            "port": _read_port(server, '"server"', DEFAULT_PORT),
        },
        "timeout_seconds": timeout,
        "refresh_seconds": refresh,
        "devices": [
            _read_device(device, number)
            for number, device in enumerate(devices, start=1)
        ],
    }


def _read_device(device, number):
    label = f"Device {number}"
    _require_object(device, label)
    _reject_misspellings(device, label, ("name", "group", "host", "port"))
    name = _read_text(device, "name", label)
    label = f'{label} ("{name}")'
    group = None
    if "group" in device:
        group = _read_text(device, "group", label)
    host = _read_text(device, "host", label)
    if host.startswith("-"):  # Commands such as ping would take it for an option.
        raise ConfigError(f'{label} has a "host" that starts with "-".')
    return {
        "name": name,
        "group": group,
        "host": host,
        "port": _read_port(device, label) if "port" in device else None,
    }


def _require_object(value, label):
    if not isinstance(value, dict):
        raise ConfigError(f"{label} must be a JSON object, like {{ ... }}.")


def _reject_misspellings(source, label, known):
    """Catch typos like "grop", but allow unrelated keys such as "_comment"."""
    for key in source:
        if key in known:
            continue
        close = difflib.get_close_matches(key.lower(), known, n=1, cutoff=0.7)
        if close:
            raise ConfigError(f'{label} has "{key}". Did you mean "{close[0]}"?')


def _read_text(source, key, label, default=None):
    value = source.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f'{label} needs a "{key}" written as non-empty text.')
    return value.strip()


def _read_port(source, label, default=None):
    value = source.get("port", default)
    # Python counts True as the number 1, so rule it out explicitly.
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 65535:
        raise ConfigError(
            f'{label} needs a "port": a whole number from 1 to 65535, without quotes.'
        )
    return value


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class PingError(OSError):
    """A failed ping, described in words for the dashboard."""


def ping(address, timeout):
    """Ping an IPv4 address once and return the response time in ms.

    This runs the system's ping command, because sending pings directly usually
    needs admin rights.
    """
    if sys.platform == "win32":
        # The full path stops Windows from picking a ping.exe in the current folder.
        windows = os.environ.get("SystemRoot", r"C:\Windows")
        program = os.path.join(windows, "System32", "ping.exe")
        command = [program, "-n", "1", "-w", str(math.ceil(timeout * 1000)), address]
        # The words are translated, but "=3ms TTL=64" looks alike in every language.
        reply = r"[=<]\s*(\d+)[^=<\d]*TTL="
    else:
        command = ["ping", "-c", "1", address]
        reply = r"ttl=\d+ time[=<](\d+(?:\.\d+)?)"
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            env={**os.environ, "LC_ALL": "C"},  # Keeps Linux output in English.
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError:
        raise PingError("Ping is not installed") from None
    except subprocess.TimeoutExpired:
        raise PingError("No reply to ping") from None
    # Windows can report success for "host unreachable", so look for a real reply.
    match = re.search(reply, result.stdout.decode("ascii", "replace"))
    if match:
        return float(match[1])
    raise PingError("No reply to ping" if result.returncode in (0, 1) else "Ping failed")


def find_addresses(host, port, timeout):
    """Look up a hostname, giving up after `timeout` seconds.

    The system's lookup cannot be interrupted, so it runs in its own thread. If
    it is too slow, that thread is left to finish by itself.
    """
    answer = queue.SimpleQueue()
    # shortcut: pings use IPv4 only, add IPv6 when a device has no IPv4 address.
    family = socket.AF_INET if port is None else socket.AF_UNSPEC

    def look_up():
        try:
            answer.put(socket.getaddrinfo(host, port, family, socket.SOCK_STREAM))
        except Exception as error:  # Raised again below, where it can be handled.
            answer.put(error)

    threading.Thread(target=look_up, daemon=True).start()
    try:
        found = answer.get(timeout=timeout)
    except queue.Empty:
        raise TimeoutError from None
    if isinstance(found, Exception):
        raise found
    return found


def reach(host, port, timeout):
    """Return how many ms a device took to answer, within `timeout` seconds.

    With a port, this opens and closes a TCP connection. Without one, it pings.
    """
    start = time.perf_counter()
    deadline = time.monotonic() + timeout
    addresses = find_addresses(host, port, timeout)
    last_error = OSError("No addresses found")
    for tried, (family, kind, protocol, _, address) in enumerate(addresses):
        # Share out the time left, so one dead address cannot use it all.
        share = (deadline - time.monotonic()) / (len(addresses) - tried)
        share = max(share, 0.01)  # 0 would mean "don't wait".
        try:
            if port is None:
                return ping(address[0], share)
            with socket.socket(family, kind, protocol) as connection:
                connection.settimeout(share)
                connection.connect(address)
                return (time.perf_counter() - start) * 1000
        except OSError as error:
            last_error = error
    raise last_error


def check_device(device, timeout):
    """Try to reach one device and time it.

    "offline" means its port, or the device if it has no port, did not answer.
    The device itself may still be on.
    """
    try:
        response_ms = reach(device["host"], device["port"], timeout)
    except (OSError, UnicodeError) as error:
        return {
            **device,
            "status": "offline",
            "response_ms": None,
            "error": describe_error(error),
        }
    return {
        **device,
        "status": "online",
        "response_ms": round(response_ms, 1),
        "error": None,
    }


def describe_error(error):
    """Say in a few words why a device could not be reached."""
    if isinstance(error, PingError):
        return str(error)
    if isinstance(error, UnicodeError):
        return "Invalid hostname"
    if isinstance(error, socket.gaierror):
        return "Hostname not found"
    if isinstance(error, TimeoutError):
        return "Timed out"
    if isinstance(error, ConnectionRefusedError):
        return "Connection refused"
    if error.errno in (errno.EHOSTUNREACH, errno.ENETUNREACH):
        return "Network unreachable"
    return "Connection failed"


def check_all(devices, timeout):
    """Check every device at the same time, keeping the config order."""
    if not devices:
        return []
    workers = min(len(devices), MAX_PARALLEL_CHECKS)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda device: check_device(device, timeout), devices))


def demo_config():
    return {
        "server": {"host": DEFAULT_HOST, "port": DEFAULT_PORT},
        "timeout_seconds": DEFAULT_TIMEOUT,
        "refresh_seconds": DEMO_REFRESH,
        "devices": [],
    }


def demo_results():
    """Invent results for the demo devices without touching the network."""
    results = []
    for name, group, host, port, outcome in DEMO_DEVICES:
        online = not isinstance(outcome, str)
        results.append({
            "name": name,
            "group": group,
            "host": host,
            "port": port,
            "status": "online" if online else "offline",
            # Vary the times a little, as a real network would.
            "response_ms": round(outcome * random.uniform(0.7, 1.4), 1) if online else None,
            "error": None if online else outcome,
        })
    return results


def build_status(config, demo=False):
    """Check all devices and describe the result for /api/status."""
    checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {
        "checked_at": checked_at.replace("+00:00", "Z"),
        "refresh_seconds": config["refresh_seconds"],
        "demo": demo,
        "devices": (
            demo_results()
            if demo
            else check_all(config["devices"], config["timeout_seconds"])
        ),
    }


class LanternServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse would let two copies share one port silently.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, config, demo=False):
        self.config = config
        self.demo = demo
        server = config["server"]
        super().__init__((server["host"], server["port"]), RequestHandler)

    def handle_error(self, request, client_address):
        # A browser that leaves before its answer is ready is not a problem.
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class RequestHandler(BaseHTTPRequestHandler):
    timeout = 30  # Drop connections that never finish their request.

    def do_GET(self):
        if not self._is_expected_host():
            self._send_json(403, {"error": "Open LANtern at 127.0.0.1 or localhost"})
            return
        path = self.path.split("?", 1)[0]
        if path == "/api/status":
            self._send_json(200, build_status(self.server.config, self.server.demo))
        elif path in STATIC_FILES:
            name, content_type = STATIC_FILES[path]
            self._send(200, content_type, (STATIC_DIR / name).read_bytes())
        else:
            self._send_json(404, {"error": "Not found"})

    def _is_expected_host(self):
        """Stop other websites from reading a local-only dashboard.

        A website can point its own domain at 127.0.0.1 and reach LANtern through
        the visitor's browser, but the request still names that domain.
        """
        bound = self.server.config["server"]["host"]
        if not is_local_only(bound):
            return True
        asked = self.headers.get("Host", "localhost").rsplit(":", 1)[0].lower()
        return asked in ("127.0.0.1", "localhost", bound)

    def _send_json(self, code, data):
        body = json.dumps(data).encode("utf-8")
        self._send(code, "application/json; charset=utf-8", body)

    def _send(self, code, content_type, body):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        """Keep the terminal quiet instead of logging every request."""


def is_local_only(host):
    return host == "localhost" or host.startswith("127.")


def port_number(text):
    port = int(text)  # argparse reports the ValueError if this is not a number.
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("must be from 1 to 65535")
    return port


def parse_args(argv):
    parser = argparse.ArgumentParser(description="LANtern home-network dashboard")
    parser.add_argument(
        "--demo", action="store_true", help="show made-up devices; needs no config.json"
    )
    parser.add_argument(
        "--port", type=port_number, help="use this port instead of the configured one"
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        config = demo_config() if args.demo else load_config()
    except ConfigError as error:
        print(f"Config problem: {error}", file=sys.stderr)
        return 1
    if args.port is not None:
        config["server"]["port"] = args.port

    host, port = config["server"]["host"], config["server"]["port"]
    try:
        server = LanternServer(config, demo=args.demo)
    except OSError as error:
        advice = "Another program may be using that port. Try adding --port 8081"
        advice += "." if args.demo else ", or check the server settings in config.json."
        print(f"Could not start on {host}:{port}: {error}\n{advice}", file=sys.stderr)
        return 1

    shown_host = "127.0.0.1" if host == "0.0.0.0" else host
    print(f"LANtern is running at http://{shown_host}:{port}")
    if args.demo:
        print("Demo mode: these devices are made up, and nothing on your network "
              "is checked.")
    if not is_local_only(host):
        print("Warning: LAN access is on. There is no login, so anyone on your "
              "network can view this dashboard.")
    print("Press Ctrl+C to stop.", flush=True)
    with server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
