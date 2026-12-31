"""LANtern: your little window into the network."""

import json
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"

DEFAULT_HOST = "127.0.0.1"  # Only this computer can connect.
DEFAULT_PORT = 8080
DEFAULT_TIMEOUT = 2
MAX_TIMEOUT = 30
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

    devices = raw.get("devices")
    if not isinstance(devices, list):
        raise ConfigError('"devices" must be a list, like "devices": [ ... ].')

    return {
        "server": {
            "host": _read_text(server, "host", '"server"', DEFAULT_HOST),
            "port": _read_port(server, '"server"', DEFAULT_PORT),
        },
        "timeout_seconds": timeout,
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
    return {
        "name": name,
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
    except (OSError, UnicodeError):  # UnicodeError: a malformed hostname.
        return {**device, "status": "offline", "response_ms": None}
    return {**device, "status": "online", "response_ms": round(elapsed * 1000, 1)}


def check_all(devices, timeout):
    """Check every device at the same time, keeping the config order."""
    if not devices:
        return []
    workers = min(len(devices), MAX_PARALLEL_CHECKS)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda device: check_device(device, timeout), devices))


def main():
    try:
        config = load_config()
    except ConfigError as error:
        print(f"Config problem: {error}", file=sys.stderr)
        return 1

    for result in check_all(config["devices"], config["timeout_seconds"]):
        line = f"{result['status']:<8} {result['name']} ({result['host']}:{result['port']})"
        if result["response_ms"] is not None:
            line += f" {result['response_ms']} ms"
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
