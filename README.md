<div align="center">

# LANtern

**Your little window into the network.**

Start it, and it finds the devices on your home network by itself.<br>
Every device becomes a lantern: lit when it is online, dark when it is not.

[![Tests](https://github.com/ItzYaBoiQuickzy/LANtern/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ItzYaBoiQuickzy/LANtern/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/ItzYaBoiQuickzy/LANtern?color=d9b26f)](https://github.com/ItzYaBoiQuickzy/LANtern/releases)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-2b3557)
![No packages to install](https://img.shields.io/badge/packages%20to%20install-0-2b3557)
[![MIT license](https://img.shields.io/badge/license-MIT-2b3557)](LICENSE)

[Try the demo](#try-the-demo) | [Quick start](#quick-start) | [Guide](docs/GUIDE.md) | [Contribute](CONTRIBUTING.md)

![Lanterns hanging on wires. Lit ones are online, dark ones are offline, and three carry a New badge.](docs/screenshot.png)

</div>

## Why LANtern

- **No setup.** It scans your network and adds what it finds. Writing a config is optional.
- **Nothing to install** besides Python. No packages, no Docker, no database server, no admin rights.
- **One look is enough.** The headline tells you what is down, and dark lanterns say why. Brighter lanterns answer faster.
- **Yours to arrange.** Rename devices, hang them in groups, or hide the ones you don't care about. They keep their names when their address changes.
- **Private.** No cloud, no account. By default, only your own computer can open it.

## Try the demo

You need [Python](https://www.python.org/downloads/) 3.10 or newer and
[Git](https://git-scm.com/downloads).

```
git clone https://github.com/ItzYaBoiQuickzy/LANtern.git
cd LANtern
```

No Git? Choose **Code > Download ZIP** on GitHub, unzip it and open a terminal in
that folder.

| Windows | Linux |
|---|---|
| `py app.py --demo` | `python3 app.py --demo` |

Open <http://127.0.0.1:8080>. The devices are made up, and nothing on your network
is touched.

## Quick start

| Windows | Linux |
|---|---|
| `py app.py` | `python3 app.py` |

Open <http://127.0.0.1:8080>. Your devices appear after a few seconds. Press Ctrl+C
in the terminal to stop.

> [!IMPORTANT]
> LANtern pings every address on your network when it starts, and every 10 minutes
> after that. Only use it on networks you own or have permission to scan. You can
> [turn scanning off](docs/GUIDE.md#scanning).

The [guide](docs/GUIDE.md) covers everything else: checking a specific service,
opening LANtern on your phone, and what to do when a device is missing.

## Roadmap

- **v0.3.0:** finds the devices on your network by itself
- **v0.4.0:** device types, alerts for unknown devices, uptime history and graphs
- **v0.5.0:** live network map, login, Docker

## Contributing

First-time contributors are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) walks you
through your first pull request, step by step.

## License

[MIT](LICENSE)
