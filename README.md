# LANtern

> Your little window into the network.

A lightweight, self-hosted dashboard that shows which devices and services on
your home network are reachable. It uses only Python's standard library, so
there is nothing else to install.

![Six lanterns on three wires. Four are lit for online devices, and two have gone dark for offline ones.](docs/screenshot.png)

- Every device is a lantern: lit when it is online, dark when it is not
- Brighter lanterns answer faster, and dark ones say what went wrong
- Refreshes on its own, and pauses when you are not looking
- Sort devices into groups, each on its own wire
- Private by default: only your own computer can open it

## Try the demo

You need [Python](https://www.python.org/downloads/) 3.10 or newer and
[Git](https://git-scm.com/downloads). Download the project:

```
git clone https://github.com/ItzYaBoiQuickzy/LANtern.git
cd LANtern
```

No Git? Choose **Code > Download ZIP** on GitHub, unzip it and open a terminal
in that folder.

Then start the demo and open <http://127.0.0.1:8080>:

| Windows | Linux |
|---|---|
| `py app.py --demo` | `python3 app.py --demo` |

It shows made-up devices and checks nothing on your network, so there is no
setup.

## Quick start

1. Download the project, as shown above.

2. Create your config, then edit `config.json` to list your own devices:

   | Windows | Linux |
   |---|---|
   | `copy config.example.json config.json` | `cp config.example.json config.json` |

3. Start LANtern:

   | Windows | Linux |
   |---|---|
   | `py app.py` | `python3 app.py` |

4. Open <http://127.0.0.1:8080>.

Press Ctrl+C in the terminal to stop it. Restart it after changing the config.

## Configuration

```json
{
  "server": { "host": "127.0.0.1", "port": 8080 },
  "timeout_seconds": 2,
  "refresh_seconds": 30,
  "devices": [
    { "name": "Router", "group": "Network", "host": "192.168.1.1", "port": 80 },
    { "name": "Tablet", "host": "192.168.1.60" }
  ]
}
```

| Setting | Meaning | Default |
|---|---|---|
| `server.host` | Address LANtern listens on | `127.0.0.1` (this computer only) |
| `server.port` | Port for the dashboard | `8080` |
| `timeout_seconds` | The longest a check of one device can take, up to 30 | `2` |
| `refresh_seconds` | Time between automatic checks, from 5 to 3600. `0` turns them off | `30` |
| `devices` | List of devices, each with a `name`, a `host` and an optional `port` and `group` | Required |

To use another port for one run, add `--port`, as in `py app.py --port 8081`
(`python3 app.py --port 8081` on Linux).

`host` is an IP address or a hostname on its own, without `http://` or a port.

With a `port`, LANtern checks that service. Common ports are 80 or 443 for web
pages, 22 for SSH and 445 for Windows file sharing. Without a `port`, LANtern
pings the device instead, using its IPv4 address.

Git ignores `config.json`, so your device details stay out of your commits.

## What "offline" means

For a device with a port, LANtern tries to open a TCP connection. "Offline"
means that port could not be reached. The device itself may still be on, with
that service stopped or blocked by a firewall.

For a device without a port, "offline" means it did not answer a ping. Some
devices ignore pings, and sleeping phones often do not answer. If a device is on
but looks offline, give it a port to check.

Each offline device shows a reason:

| Reason | Likely cause |
|---|---|
| Connection refused | The device answered, but nothing is running on that port |
| Timed out | The device is off, the address is wrong or a firewall is blocking it |
| Hostname not found | The name in `host` could not be looked up |
| Network unreachable | Your computer has no route to that address |
| No reply to ping | The device is off, asleep or ignoring pings |
| Ping failed | The `ping` command could not do its job, for example because it lacks permission or there is no network |
| Ping is not installed | On Linux, install your system's ping package, often called `iputils-ping` |

On Windows, a refused connection can also show as "Timed out".

The response time is how long the connection took to open, including looking up
the address of a hostname. For pings, it is the time that `ping` reports.

## Viewing it from other devices

By default, only the computer running LANtern can open the dashboard. To allow
others on your network, set `server.host` to `0.0.0.0` and restart. Your
firewall may also ask for permission.

Then open `http://<this computer's IP address>:8080` on the other device. To
find the address, run `ipconfig` on Windows or `hostname -I` on Linux.

> **Warning:** LANtern has no login. With LAN access on, anyone on your network
> can see your device names, addresses and status. Never expose it to the
> internet.

## API

`GET /api/status` checks every device and returns:

```json
{
  "checked_at": "2026-12-31T12:00:00Z",
  "refresh_seconds": 30,
  "demo": false,
  "devices": [
    {
      "name": "Router",
      "group": "Network",
      "host": "192.168.1.1",
      "port": 80,
      "status": "online",
      "response_ms": 2.4,
      "error": null
    }
  ]
}
```

When a device is offline, `response_ms` is `null` and `error` holds the reason.
`group` and `port` are `null` for devices without one. `demo` is `true` in demo mode.

## Roadmap

- **v0.3.0:** finds the devices on your network by itself
- **v0.4.0:** device types, alerts for unknown devices, uptime history and graphs
- **v0.5.0:** live network map, login, Docker

## Contributing

Bug reports and improvements are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
