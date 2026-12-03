# bumblebxx broadcast

![Bumblebxx Broadcast logo](docs/images/bumblebxx_broadcast.svg)

### Forward UDP broadcasts across routed networks and Layer 3 VPNs

A device sends UDP to `255.255.255.255`—for example, to discover a radio, controller, or other service on its local network. A Layer 3 router normally does not forward this limited broadcast to other networks. A WireGuard tunnel does not turn two LANs into one broadcast domain either.

**bumblebxx broadcast bridges that gap:** deploy one bridge node on each LAN. Each node receives UDP traffic on its configured ports, transports the datagrams through the routed VPN over TCP, and broadcasts them again on the same UDP port in the remote LAN. Devices and their discovery protocols do not need to be changed.

> **In short:** receive a local UDP broadcast → carry it through the VPN over TCP → broadcast it on the same UDP port in the other LAN.

![Diagram: forwarding UDP broadcasts across a Layer 3 WireGuard VPN between four sites (two WT32-ETH01, Debian server, Debian desktop app) and a WireGuard client PC (Windows app)](docs/images/architecture.svg)

**Important:** This is not a Layer 2 tunnel. The bridge binds only the explicitly configured UDP ports. UDP packets received on those ports—including broadcasts and unicast packets addressed to the bridge IP—are sent as broadcasts in the destination LAN. ARP, DHCP, multicast, TCP, and other traffic are not transparently tunneled.

## Quick start

### Example setup

Two separate LANs are connected by WireGuard. The routers route traffic between the LANs; the bridge nodes are reachable using their LAN IP addresses.

| Setting | Site A | Site B |
|---|---|---|
| LAN | `192.168.10.0/24` | `192.168.20.0/24` |
| Bridge IP | `192.168.10.50` | `192.168.20.50` |
| UDP ports received locally | `4992` | `4992` |
| Mesh TCP port | `5555` | `5555` |
| All nodes | `192.168.10.50`, `192.168.20.50` | same list |
| Shared key | your own secret value | same value |

The IP addresses and keys are **examples**. Use reachable addresses for your network and replace the default shared key.

### 1. Prepare the network

- Connect one **WT32-ETH01** by Ethernet to each LAN. Instead of a WT32-ETH01, a site can also use a PC node: the desktop app on Windows/Debian or the console server (see [PC versions](#pc-versions)); WT32 and PC nodes can be mixed.
- Assign each node a static IP or DHCP reservation. The LAN subnets must be different.
- Ensure that the bridge IP addresses are routable in both directions through WireGuard.
- Allow TCP between the bridge nodes on the configured mesh port (default `5555`). The node with the numerically lower IP initiates the connection to the node with the higher IP.
- Devices must send their UDP broadcasts on their local LAN. The bridge must listen on the UDP destination port.

### 2. Start the firmware and open the web UI

On first boot, the node gets an IP address through DHCP. Find it in your router's DHCP lease list or on the serial console, then open it in a browser:

```text
http://192.168.10.50/
```

Use the actual address assigned in your network. The web UI runs on HTTP port `80`.

### 3. Configure both nodes

Open **Settings** and configure each node:

1. Set a unique name and a static IP or DHCP reservation.
2. Under **UDP ports this node listens on**, enter the local discovery ports; in this example, `4992`.
3. Set **Mesh TCP port** to the same value on both nodes; in this example, `5555`.
4. Under **All nodes**, enter the same complete list of bridge IP addresses, one per line. You may include the node's own IP.
5. Set the same custom **Shared key** on every node.
6. Set an **Admin password** for the web UI.

Click **Save & restart**. The UDP port lists may differ between nodes. For discovery in both directions, each node whose LAN generates those broadcasts must listen on the relevant UDP port.

![Settings page mockup with example values](docs/images/settings-mockup.svg)

### 4. Verify the connection

Open **Status** on either node. A healthy two-node mesh shows **connected** and `1/1 peers connected`. The status page refreshes automatically. Then test discovery with the device or service whose broadcasts you want to forward.

![Status page mockup with example values](docs/images/status-mockup.svg)

The illustrations are **UI mockups with example data**, not screenshots from a running device. Their UI labels match the current English-language web interface.

## What gets forwarded?

Each node opens a local receiver for every configured UDP port. A datagram received on one of those ports is sent to all connected mesh nodes. Each receiving node broadcasts the payload as `255.255.255.255:<original port>` on its own LAN.

Example: FlexRadio/SmartSDR discovery.

1. A device sends discovery on UDP port `4992` in the LAN at Site A.
2. Bridge A receives it and transports it through WireGuard over the TCP mesh.
3. Bridge B sends it as a local broadcast on UDP port `4992`.
4. SmartSDR at Site B can discover the radio. Control, audio, and panadapter traffic then flows directly between the client and radio; it is not carried by the bridge.

The bridge changes the UDP source address. Receivers see the bridge node's IP on their own LAN, not the original device's IP.

### Limitations

- Only datagrams on configured **UDP receive ports** are transported. A UDP unicast addressed to the bridge IP on one of these ports is also broadcast in the destination LAN; its unicast destination is not preserved.
- There is no transparent forwarding of ARP, DHCP, IPv6, multicast, TCP, or UDP traffic on unconfigured ports.
- The bridge does not change device or discovery configuration.
- Maximum UDP payload: **1472 bytes**.
- A slow peer may lose complete datagrams when its bounded send buffer is full.

## Web UI

The UI has three tabs:

| Tab | Contents |
|---|---|
| **Status** | Mesh connection state, peer IP addresses, connection direction, RX/TX counters, drops, and UDP port statistics |
| **Settings** | Hostname, DHCP or static network settings, UDP ports, mesh port, node list, and shared key |
| **Update** | Running firmware information, `firmware.bin` upload, and device restart |

The status page reports actionable errors where possible. **TCP port?** indicates a port mismatch or firewall issue. **key** means the shared keys do not match. **offline** points to a routing, VPN, or reachability problem.

### Access control

An admin password can be configured; the username is `admin`. If no password is set, the web UI does not require login. The password is sent using HTTP Basic Authentication: **the web UI does not provide HTTPS.** Restrict access to a trusted network and do not expose port 80 to the public internet.

## Installation, build, and flashing

### Requirements

- PlatformIO Core and the ESP-IDF platform specified in `platformio.ini`
- WT32-ETH01 (ESP32 with LAN8720 PHY), 4 MB flash
- For initial flashing: USB-to-TTL adapter with 3.3 V UART logic

### Build the firmware

```sh
pio run
```

### Initial flash

The WT32-ETH01 has no USB port. Connect the adapter using **TX→RX0, RX→TX0, GND, and 5 V**. To enter flash mode, pull IO0 to GND, flash the board, then release IO0 and reset it.

```sh
pio run -t upload
pio device monitor
```

The serial console runs at 115200 baud. Available commands:

| Command | Action |
|---|---|
| `status` | Print mesh status as JSON |
| `reboot` | Restart the device |
| `reset` | Erase configuration and restart |

After changing `sdkconfig.defaults` or `partitions.csv`, clean and rebuild once:

```sh
pio run -t fullclean
pio run
```

The partition table must be flashed over USB during initial setup. After that, firmware can be uploaded from the **Update** tab. Upload `.pio/build/wt32-eth01/firmware.bin` (or the copy `dist/firmware.bin` made by `batch.sh`)—not `bootloader.bin` or `partitions.bin`.

## PC versions

Besides the WT32-ETH01 firmware there are two PC versions. Both use the same TCP protocol and can join a mesh with WT32 nodes; all nodes must use the same TCP port, node list, and shared key.

| Version | Platform | File |
|---|---|---|
| Desktop app | Windows x64 | `bumblebxx-broadcast.exe` |
| Desktop app | Debian amd64 | `bumblebxx-broadcast_<version>_amd64.deb` |
| Server (console) | Debian/Linux, any OS with Python 3.10+ | `bumblebxx_server.py` (single file, standard library only) |

The latest builds are in [`dist/`](dist/) of this repository; to build them yourself, see [Build all versions](#build-all-versions).

On every PC node, the operating system's firewall must allow inbound TCP on the mesh port (from the other bridge nodes) and inbound UDP on the configured UDP ports. On Windows, allow the app when the firewall prompts on first start. On Linux, UDP or TCP ports below 1024 can only be opened as root.

### Desktop app (Windows, Debian)

The desktop app (Qt/PySide6) looks like the web UI of the WT32-ETH01: the same **Status**, **Settings**, and **Update** tabs, cards, and status pills. Changes for a PC:

- **Settings → Network** contains only the name and an optional **Local IPv4** address. The PC's own network settings are not changed. Leave Local IPv4 empty: then the node chooses the source address for each peer route itself. If you set it, it is used for all peers and binds the TCP listener to that address.
- There is no admin password, because there is no web server.
- **Update** shows the version and configuration file. To update, install the new `.exe` or `.deb`; settings are kept. **Restart** restarts the bridge.

The app starts the bridge automatically if a configuration exists and stops it when the window closes. On first start without a configuration it opens **Settings**. Configuration: `%APPDATA%\bumblebxx\config.json` (Windows), `~/.config/bumblebxx/config.json` (Linux).

**Windows:** run `bumblebxx-broadcast.exe`; no installation is needed. The file is unsigned, so SmartScreen may ask for confirmation. Being a single-file build, it takes a few seconds to start.

**Debian (amd64, desktop with X11/XWayland):** install, start from the application menu or the terminal, remove with `apt remove`:

```sh
sudo apt install ./bumblebxx-broadcast_<version>_amd64.deb
bumblebxx-broadcast
sudo apt remove bumblebxx-broadcast
```

The package installs the app to `/opt/bumblebxx-broadcast/`, the command `/usr/bin/bumblebxx-broadcast`, a menu entry, and an icon. Qt itself is included; `apt` installs the required system libraries (X11/xcb, OpenGL, fontconfig). The package does not include a system service; for headless operation use the server.

### Debian server (single file)

`bumblebxx_server.py` runs standalone and is controlled entirely from the console. It needs only Python 3.10+ (on Debian 12: the preinstalled `python3`), no further packages:

```sh
python3 bumblebxx_server.py
```

The menu shows the status like the web UI (mesh, peers with error hints, UDP port table) and offers: live status (refreshes every 2 s), settings (name, UDP ports, TCP port, nodes, shared key, local IPv4), start/stop, restart, and log. **Save & restart** in the settings menu validates the values, saves them, and restarts the bridge. Leaving the menu stops the bridge.

For continuous operation, use headless mode with systemd. The configuration is created once in the menu as root, or written as an example and edited:

```sh
sudo install -m 755 bumblebxx_server.py /usr/local/bin/
sudo /usr/local/bin/bumblebxx_server.py --config /etc/bumblebxx/config.json   # configure in the menu, exit with 0
sudo /usr/local/bin/bumblebxx_server.py --systemd-unit | sudo tee /etc/systemd/system/bumblebxx.service
sudo systemctl enable --now bumblebxx
journalctl -u bumblebxx -f
```

The service runs as root and reads `/etc/bumblebxx/config.json`. Stop the service (`sudo systemctl stop bumblebxx`) before you use the menu with the same configuration, because both would open the same ports; after changes, start it again with `sudo systemctl restart bumblebxx`.

| Option | Effect |
|---|---|
| *(none)* | Interactive console menu |
| `--service` | Headless in the foreground, logs to stdout (systemd) |
| `--config <file>` | Configuration file (default: `~/.config/bumblebxx/config.json`, as root `/etc/bumblebxx/config.json`) |
| `--check-config` | Validate the configuration |
| `--write-example-config` | Write an example configuration |
| `--systemd-unit` | Print a systemd unit for this file |

## Project structure

| Path | Contents |
|---|---|
| `src/` | WT32-ETH01 firmware (ESP-IDF), including the embedded web UI (`web.cpp`) and logo (`logo.h`) |
| `server/bumblebxx_server.py` | Python node: protocol, configuration, bridge, console menu, service mode |
| `desktop/` | Qt desktop app (`bumblebxx_desktop.py`, logo drawing `logo.py`, icon generator, `requirements.txt`, Debian packaging) |
| `test/` | Host tests: C++ bridge (`host/`, `test_bridge.py`), Python server and interop (`python/`), runner `run.sh` |
| `docs/images/` | Logos, diagram, UI mockups |
| `dist/` | Latest build results |
| `batch.sh` | Builds and tests everything |
| `platformio.ini`, `sdkconfig.defaults`, `partitions.csv`, `CMakeLists.txt` | Firmware build configuration |

## Build all versions

`batch.sh` builds all versions into `dist/`. The repository contains everything needed for this (sources, build scripts, pinned Python build requirements in `desktop/requirements.txt`, PlatformIO platform version in `platformio.ini`) plus the last build results in `dist/`; a fresh `git clone` followed by `./batch.sh` rebuilds everything.

```sh
./batch.sh                 # test firmware server exe deb
./batch.sh exe deb         # only selected targets
```

| Target | Result | Builds on |
|---|---|---|
| `test` | C++ bridge, Python server, firmware/Python interop | Linux / WSL |
| `firmware` | `dist/firmware.bin` | Windows or Linux (`pio`) |
| `server` | `dist/bumblebxx_server.py` (compile check + unit tests) | Windows or Linux |
| `exe` | `dist/bumblebxx-broadcast.exe` (PyInstaller, one file) | Windows only |
| `deb` | `dist/bumblebxx-broadcast_<version>_amd64.deb` | Linux / WSL |

### Requirements

| Host | Needed |
|---|---|
| Windows | Git for Windows (Git Bash), Python 3.10+, PlatformIO Core (`pio`), WSL with a Debian distribution |
| Debian/WSL | the packages from the `apt install` line below |

Python packages (PySide6, PyInstaller) are installed by `batch.sh` itself; the ESP-IDF toolchain is downloaded by PlatformIO on the first firmware build.

### Restore and build from scratch

```sh
git clone https://github.com/dm5xx/bumblebxx-broadcast.git
cd bumblebxx-broadcast
./batch.sh
```

On Windows, start `batch.sh` in Git Bash. `test` and `deb` then run automatically in WSL (`WSL_DISTRO`, default `Debian`). PySide6 and PyInstaller are installed in separate virtual environments (`build/venv-win`, in WSL `~/.cache/bumblebxx-build`). The version comes from `__version__` in `server/bumblebxx_server.py`.

One-time setup of the Debian/WSL build system (Qt runtime libraries are also needed at build time):

```sh
sudo apt install python3-venv binutils g++ libgl1 libegl1 libfontconfig1 libfreetype6 libdbus-1-3 libglib2.0-0 libxkbcommon0 libxkbcommon-x11-0 libx11-xcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render0 libxcb-render-util0 libxcb-shape0 libxcb-shm0 libxcb-sync1 libxcb-util1 libxcb-xfixes0 libxcb-xkb1
```

## Tests

```sh
bash test/run.sh
```

The script builds the actual bridge code as a host program and tests, among other things, ordered forwarding of 500 packets, connection negotiation, frame reassembly, split horizon, wrong keys, and peer timeouts. It then tests the Python server (`test/python`), including a mesh connection between the Python server and the C++ bridge. If Node.js is installed, it also checks the syntax of the embedded JavaScript blocks.

Requirements: Linux or WSL, `g++`, Python 3.10+, and optionally Node.js. The loopback tests use multiple `127.0.0.x` addresses.

## Technical details

### Mesh and packet flow

- Each node knows the IP addresses of all mesh nodes; maximum **16 nodes**.
- The mesh is fully connected. Exactly one TCP connection is used per node pair.
- The node with the numerically lower IP initiates the connection; the other node accepts it.
- The default TCP port is `5555`; it must be the same on all nodes.
- Packets received from a peer are sent only to the local LAN, never forwarded to other peers (**split horizon**). This prevents broadcast loops in the mesh.
- The bridge suppresses its own broadcasts and short-lived echoes using a 50 ms hash cache.

### TCP protocol

| Message | Format |
|---|---|
| Handshake | `BRG1` + 32-bit FNV-1a hash of the shared key |
| UDP frame | Payload length (16-bit, big endian) + UDP port (16-bit, big endian) + payload |
| Ping | UDP frame with length `0` and port `0` |

Each UDP frame has four bytes of overhead. `TCP_NODELAY` is enabled. The receive buffer can hold one maximum-size UDP datagram; the send buffer is bounded per peer. Under load, complete packets are dropped rather than partially sent.

### Resources and reliability

- Up to **16 UDP ports** per node can receive local broadcasts.
- A packet received from a peer is broadcast locally on its original port, even if the receiving node is not listening on that port.
- Ping interval: 1 second; a connection is considered lost after 4 seconds without received bytes.
- Reconnect backoff: 250 ms to 4 seconds.
- The bridge task runs on ESP32 core 1; Ethernet, lwIP, and the web server run on core 0.
- Configuration is stored in NVS flash. The web UI and static logo are part of the firmware.

### Firmware updates and partitions

If a new OTA image fails to start, the bootloader can roll back to the previous firmware. A new image is marked valid only after the device has run with an IP address for at least 15 seconds.

| Partition | Size | Purpose |
|---|---:|---|
| `nvs` | 20 KiB | Configuration |
| `otadata` | 8 KiB | OTA slot selection |
| `app0` | 1.94 MiB | Firmware slot 0 |
| `app1` | 1.94 MiB | Firmware slot 1 |
| `coredump` | 64 KiB | Crash dump |

The web UI is included in the firmware; SPIFFS/LittleFS is not used.

## Security notes

- Change the default shared key `change-me` before using the mesh in production.
- On PC nodes the shared key is stored in plain text in `config.json`; on Linux the file is readable only by its owner (mode `0600`).
- The handshake uses a **32-bit FNV-1a hash**. This is not modern cryptographic authentication and does not encrypt mesh traffic.
- The web UI uses HTTP without TLS; a password does not prevent eavesdropping on an untrusted network.
- Run the mesh TCP port and web UI only over trusted, routed networks—for example, inside a secured WireGuard VPN.
- Limit firewall rules to the required bridge nodes and ports.

## Troubleshooting

| Symptom | Check |
|---|---|
| No peers / **offline** | Node IP list, WireGuard tunnel, routes, and firewall between bridge IP addresses |
| **TCP port?** on the initiating node | Same TCP port on both nodes; allow TCP from the node with the lower IP |
| **waiting** on the accepting node | The node with the lower IP must be able to initiate; check its firewall and mesh port |
| **key** | Shared keys must match exactly on all nodes |
| Peer connected, discovery missing | Add the UDP port on the node receiving the local broadcast; check the device's source and destination port |
| PC node: no peers or no broadcasts | Firewall of the PC: allow inbound TCP on the mesh port and UDP on the configured ports |
| PC node: bridge **stopped** with an error | Port already in use (another bridge instance, e.g. the systemd service), or a port below 1024 without root |
| Web UI unreachable | Check DHCP lease/IP, HTTP port 80, and local Ethernet |
| Connection remains down after a network change | Check routes between LAN subnets and the static IP/DHCP reservation |
