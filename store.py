"""Remembers the devices LANtern has found, in a small SQLite file."""

import contextlib
import sqlite3
import threading

THIS_PC = "this-pc"  # Stands in for the MAC address of the computer running LANtern.

# Each entry upgrades the file by one version. Add new ones, never edit old ones.
MIGRATIONS = [
    """
    CREATE TABLE devices (
        id INTEGER PRIMARY KEY,
        mac TEXT UNIQUE,          -- NULL when it could not be read
        ip TEXT UNIQUE,           -- NULL once another device uses the address
        hostname TEXT,
        name TEXT,                -- chosen by the user
        "group" TEXT,             -- chosen by the user
        hidden INTEGER NOT NULL DEFAULT 0,
        first_seen INTEGER NOT NULL,
        last_seen INTEGER         -- NULL until it answers a scan
    )
    """,
]


class StoreError(Exception):
    """The device file cannot be used, described in words the user can act on."""


class DeviceStore:
    """One database connection, shared safely by all threads through a lock."""

    def __init__(self, path=":memory:"):
        self._lock = threading.Lock()
        try:
            self._db = sqlite3.connect(path, check_same_thread=False)
        except sqlite3.Error as error:
            raise StoreError(f"{path} could not be opened: {error}") from None
        try:
            self._db.row_factory = sqlite3.Row
            [version] = self._db.execute("PRAGMA user_version").fetchone()
            for number, change in enumerate(MIGRATIONS[version:], version + 1):
                self._db.executescript(
                    f"BEGIN; {change}; PRAGMA user_version = {number}; COMMIT;"
                )
        except sqlite3.Error as error:
            self._db.close()
            raise StoreError(f"{path} could not be opened: {error}") from None
        if version > len(MIGRATIONS):
            self._db.close()
            raise StoreError(f"{path} was made by a newer LANtern. Please update.")

    def close(self):
        with self._lock:
            self._db.close()

    @contextlib.contextmanager
    def _transaction(self):
        with self._lock, self._db:
            yield self._db

    def devices(self):
        with self._transaction() as db:
            return [dict(row) for row in db.execute("SELECT * FROM devices ORDER BY id")]

    def record(self, found, now):
        """Save scan results, given as dicts with ip, mac, hostname and online.

        A MAC address identifies a device even when its IP address changes.
        """
        # The surest matches go first, so they claim their addresses.
        found = sorted(found, key=lambda d: (not d["online"], d["mac"] is None))
        with self._transaction() as db:
            for device in found:
                self._record_one(db, device, now)

    def _record_one(self, db, device, now):
        ip, mac = device["ip"], device["mac"]
        by_mac = db.execute("SELECT * FROM devices WHERE mac = ?", (mac,)).fetchone()
        by_ip = db.execute("SELECT * FROM devices WHERE ip = ?", (ip,)).fetchone()
        if not device["online"]:
            # It only left a trace, which may be old: add it, but change nothing.
            if by_mac is None and by_ip is None:
                db.execute(
                    "INSERT INTO devices (mac, ip, hostname, first_seen) VALUES (?, ?, ?, ?)",
                    (mac, ip, device["hostname"], now),
                )
            return
        known = by_mac
        if known is None and by_ip is not None and None in (mac, by_ip["mac"]):
            known = by_ip
        if by_ip is not None and (known is None or known["id"] != by_ip["id"]):
            db.execute("UPDATE devices SET ip = NULL WHERE id = ?", (by_ip["id"],))
        if known is None:
            db.execute(
                "INSERT INTO devices (mac, ip, hostname, first_seen, last_seen) "
                "VALUES (?, ?, ?, ?, ?)",
                (mac, ip, device["hostname"], now, now),
            )
        else:
            db.execute(
                "UPDATE devices SET mac = COALESCE(?, mac), ip = ?, "
                "hostname = COALESCE(?, hostname), last_seen = ? WHERE id = ?",
                (mac, ip, device["hostname"], now, known["id"]),
            )

    def update(self, device_id, name, group, hidden):
        """Save the user's choices. Returns False if there is no such device."""
        with self._transaction() as db:
            changed = db.execute(
                'UPDATE devices SET name = ?, "group" = ?, hidden = ? WHERE id = ?',
                (name, group, hidden, device_id),
            )
            return changed.rowcount == 1
