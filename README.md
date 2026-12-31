# LANtern

> Your little window into the network.

A lightweight, self-hosted dashboard that shows which services on your home
network are reachable. It uses only Python's standard library, so there is
nothing else to install.

![LANtern dashboard showing six example devices](docs/screenshot.png)

## Quick start

You need [Python](https://www.python.org/downloads/) 3.10 or newer.

1. Download the project:

   ```
   git clone https://github.com/ItzYaBoiQuickzy/LANtern.git
   cd LANtern
   ```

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
  "devices": [
    { "name": "Router", "host": "192.168.1.1", "port": 80 }
  ]
}
```

| Setting | Meaning | Default |
|---|---|---|
| `server.host` | Address LANtern listens on | `127.0.0.1` (this computer only) |
| `server.port` | Port for the dashboard | `8080` |
| `timeout_seconds` | How long to wait for each connection, up to 30 | `2` |
| `devices` | List of devices, each with a `name`, `host` and `port` | Required |

`host` can be an IP address or a hostname. Common ports are 80 or 443 for web
pages, 22 for SSH and 445 for Windows file sharing.

Git ignores `config.json`, so your device details stay out of your commits.

## What "offline" means

LANtern tries to open a TCP connection to the port you chose. "Offline" means
that port could not be reached. The device itself may still be on, with that
service stopped or blocked by a firewall.

The response time is how long the connection took to open. For hostnames, it
includes looking up the address.

## Viewing it from other devices

By default, only the computer running LANtern can open the dashboard. To allow
others on your network, set `server.host` to `0.0.0.0` and restart. Your
firewall may also ask for permission.

> **Warning:** LANtern has no login. With LAN access on, anyone on your network
> can see your device names, addresses and status. Never expose it to the
> internet.

## API

`GET /api/status` checks every device and returns:

```json
{
  "checked_at": "2026-12-31T12:00:00Z",
  "devices": [
    {
      "name": "Router",
      "host": "192.168.1.1",
      "port": 80,
      "status": "online",
      "response_ms": 2.4
    }
  ]
}
```

`response_ms` is `null` when a device is offline.

## Roadmap

- **v0.2.0:** auto refresh, device groups, better error reporting
- **v0.3.0:** uptime history, graphs, persistence
- **v0.4.0:** authentication, Docker, deployment docs

## Contributing

Bug reports and improvements are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
