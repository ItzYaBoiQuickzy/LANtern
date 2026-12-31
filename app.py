"""LANtern: your little window into the network."""

import errno
import json
import socket
import sys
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


class ConfigError(Exception):
    """A problem in config.json, described in words the user can act on."""


def load_config(path=CONFIG_PATH):
    """Read and validate the config file, filling in defaults."""
    path = Path(path)
    try:
        # utf-8-sig also accepts the invisible marker some Windows editors add.
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        copy = "copy" if sys.platform == "win32" else "cp"
        raise ConfigError(
            f"{path.name} was not found. Create it from the example, then add "
            f"your devices:\n  {copy} config.example.json {path.name}"
        ) from None
    except json.JSONDecodeError as error:
        raise ConfigError(
            f"{path.name} is not valid JSON. Look near line {error.lineno}, "
            f"column {error.colno}: {error.msg}."
        ) from None
    except UnicodeDecodeError:
        raise ConfigError(f"{path.name} must be saved as UTF-8 text.") from None
    except OSError as error:
        raise ConfigError(f"{path.name} could not be read: {error}") from None

    _require_object(raw, path.name)
    server = raw.get("server", {})
    _require_object(server, '"server"')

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
    name = _read_text(device, "name", label)
    label = f'{label} ("{name}")'
    group = None
    if "group" in device:
        group = _read_text(device, "group", label)
    return {
        "name": name,
        "group": group,
        "host": _read_text(device, "host", label),
        "port": _read_port(device, label),
    }


def _require_object(value, label):
    if not isinstance(value, dict):
        raise ConfigError(f"{label} must be a JSON object, like {{ ... }}.")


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


def check_device(device, timeout):
    """Try to open a TCP connection to one device and time it.

    "offline" means this port could not be reached. The device itself may
    still be on.
    """
    start = time.perf_counter()
    try:
        with socket.create_connection((device["host"], device["port"]), timeout):
            elapsed = time.perf_counter() - start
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
        "response_ms": round(elapsed * 1000, 1),
        "error": None,
    }


def describe_error(error):
    """Say in a few words why a connection failed."""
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


def build_status(config):
    """Check all devices and describe the result for /api/status."""
    checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {
        "checked_at": checked_at.replace("+00:00", "Z"),
        "refresh_seconds": config["refresh_seconds"],
        "devices": check_all(config["devices"], config["timeout_seconds"]),
    }


class LanternServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse would let two copies share one port silently.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, config):
        self.config = config
        server = config["server"]
        super().__init__((server["host"], server["port"]), RequestHandler)


class RequestHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/status":
            self._send_json(200, build_status(self.server.config))
        elif path in STATIC_FILES:
            name, content_type = STATIC_FILES[path]
            self._send(200, content_type, (STATIC_DIR / name).read_bytes())
        else:
            self._send_json(404, {"error": "Not found"})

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


def main():
    try:
        config = load_config()
    except ConfigError as error:
        print(f"Config problem: {error}", file=sys.stderr)
        return 1

    host, port = config["server"]["host"], config["server"]["port"]
    try:
        server = LanternServer(config)
    except OSError as error:
        print(
            f"Could not start on {host}:{port}: {error}\n"
            'Another program may be using that port. Try a different "port" or '
            '"host" under "server" in config.json.',
            file=sys.stderr,
        )
        return 1

    shown_host = "127.0.0.1" if host == "0.0.0.0" else host
    print(f"LANtern is running at http://{shown_host}:{port}")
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
