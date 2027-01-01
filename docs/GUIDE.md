# LANtern guide

- [The dashboard](#the-dashboard)
- [Scanning](#scanning)
- [Why is a device missing or dark?](#why-is-a-device-missing-or-dark)
- [Checking a specific service](#checking-a-specific-service)
- [All settings](#all-settings)
- [Opening LANtern on other devices](#opening-lantern-on-other-devices)
- [Your data](#your-data)
- [API](#api)

## The dashboard

Each lantern is a device. It is lit when the device answers, and brighter when it
answers faster.

- **Check now** checks the devices you can see. This also happens every 30 seconds
  while the page is open and visible.
- **Scan now** searches the network for new devices. This also happens every 10
  minutes while LANtern is running.
- **New** marks devices found in the last 24 hours.
- **Edit**, under a device that was found by a scan, lets you rename it, put it in a
  group or hide it. Clear the name to go back to the original one.
- **Hidden devices**, at the bottom of the page, lets you bring them back.

Devices that leave your network go dark. They are never deleted.

## Scanning

LANtern looks for this computer's address, such as `192.168.1.20`, and pings the 254
addresses around it. The page shows which network it scanned.

> **Only scan networks you own or have permission to scan.** On a laptop, LANtern
> scans whichever network you are connected to, so stop it or turn scanning off
> before you use it somewhere else.

To change how it scans, create a file called `config.json` next to `app.py`, then
restart LANtern:

```json
{
  "scan": { "enabled": false }
}
```

| Setting | Meaning | Default |
|---|---|---|
| `scan.enabled` | `false` turns scanning off. Found devices stay and are still checked | `true` |
| `scan.network` | The network to scan, such as `"192.168.1.0/24"` | The 256 addresses around this computer |
| `scan.minutes` | Minutes between scans, from 1 to 1440 | `10` |

Set `scan.network` if the page shows the wrong network. That can happen with a VPN,
Docker or a virtual machine. LANtern only scans private networks with at most 1,024
addresses.

## Why is a device missing or dark?

| What you see | Likely cause |
|---|---|
| The device is on, but dark with "No reply to ping" | It ignores pings. Windows PCs often do, and sleeping phones do too. If it runs a service, [check that instead](#checking-a-specific-service) |
| The device never appears | It may be on a guest network or separated Wi-Fi, or asleep during the scan. Wake it up and press **Scan now** |
| The same phone appears twice | Phones can use a random address to protect your privacy, so they can look like a new device. Hide the old one |
| A device is called `192.168.1.77` | It did not share a name. Choose **Edit** to give it one |
| A device from `config.json` also appears as a found one | LANtern could not tell they are the same. Hide the found one, or use its IP address as the `host` |

Dark lanterns always show a reason:

| Reason | Likely cause |
|---|---|
| No reply to ping | The device is off, asleep or ignoring pings |
| Not found on the network | Another device now uses its last address |
| Connection refused | The device answered, but nothing is running on that port |
| Timed out | The device is off, the address is wrong or a firewall is blocking it |
| Hostname not found | The name in `host` could not be looked up |
| Network unreachable | Your computer has no route to that address |
| Ping failed | The `ping` command could not do its job, for example because it lacks permission |
| Ping is not installed | On Linux, install your system's ping package, often called `iputils-ping` |

On Windows, a refused connection can also show as "Timed out".

## Checking a specific service

A ping only tells you that a device is on. To know whether a website, file share or
other service on it is working, list it in `config.json` with its port:

1. Copy the example, then edit `config.json`:

   | Windows | Linux |
   |---|---|
   | `copy config.example.json config.json` | `cp config.example.json config.json` |

2. Restart LANtern.

```json
{
  "devices": [
    { "name": "File server", "group": "Servers", "host": "192.168.1.20", "port": 445 },
    { "name": "Tablet", "host": "192.168.1.60" }
  ]
}
```

- `host` is an IP address or a hostname on its own, without `http://` or a port.
- Common ports are 80 or 443 for web pages, 22 for SSH and 445 for Windows file
  sharing.
- Without a `port`, LANtern pings the device, using its IPv4 address.

Devices in `config.json` win: if a scan finds the same one, only yours is shown.
Change their names and groups in the file, not on the page.

## All settings

Every setting is optional.

| Setting | Meaning | Default |
|---|---|---|
| `server.host` | Address LANtern listens on | `127.0.0.1` (this computer only) |
| `server.port` | Port for the dashboard | `8080` |
| `timeout_seconds` | The longest a check of one device can take, up to 30 | `2` |
| `refresh_seconds` | Time between automatic checks, from 5 to 3600. `0` turns them off | `30` |
| `scan` | See [Scanning](#scanning) | On |
| `devices` | See [Checking a specific service](#checking-a-specific-service) | None |

To use another port for one run, add `--port`, as in `py app.py --port 8081`
(`python3 app.py --port 8081` on Linux).

## Opening LANtern on other devices

By default, only the computer running LANtern can open the dashboard. To allow
others on your network, set `server.host` to `0.0.0.0` and restart. Your firewall may
also ask for permission.

Then open `http://<this computer's IP address>:8080` on the other device. To find the
address, run `ipconfig` on Windows or `hostname -I` on Linux.

> **Warning:** LANtern has no login. With LAN access on, anyone on your network can
> see your device names, addresses and status. Only the computer running LANtern can
> rename devices or start a scan. Never expose LANtern to the internet.

## Your data

| File | What it holds |
|---|---|
| `config.json` | Your settings |
| `lantern.db` | The devices LANtern found, with the names and groups you chose |

Both stay on your computer, next to `app.py`, and Git ignores them. To start over,
stop LANtern and delete `lantern.db`.

## API

`GET /api/status` checks every device and returns:

```json
{
  "checked_at": "2026-12-31T12:00:00Z",
  "refresh_seconds": 30,
  "demo": false,
  "can_edit": true,
  "scan": {
    "scanning": false,
    "network": "192.168.1.0/24",
    "last_scan": "2026-12-31T11:55:00Z",
    "error": null
  },
  "devices": [
    {
      "id": 1,
      "name": "phone",
      "custom_name": null,
      "group": null,
      "host": "192.168.1.9",
      "port": null,
      "new": true,
      "status": "online",
      "response_ms": 2.4,
      "error": null
    }
  ],
  "hidden": []
}
```

- When a device is offline, `response_ms` is `null` and `error` holds the reason.
- Devices from `config.json` have an `id` of `null` and no `custom_name`.
- `scan` is `null` when scanning is turned off.
