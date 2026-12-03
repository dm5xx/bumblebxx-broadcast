# bumblebee broadcast – UDP broadcast mesh (WT32-ETH01, ESP-IDF)

Forwards UDP broadcasts between up to **16 networks**, e.g. across a WireGuard link between FRITZ!Box routers.
Every node connects to every other node via TCP (full mesh).

- Each node has **its own list of UDP ports** it listens on (comma-separated, e.g. `5555, 5556, 4992`, max. 16).
  The list is empty by default. A node with an empty list only receives.
- Whatever a node hears is sent to all other nodes. Each of them broadcasts it as `255.255.255.255:<original port>`,
  **always on the original port**, even if that node does not listen on the port itself.
- The **mesh TCP port** defaults to 5555. It can be changed, but must be the same on all nodes.

## Technology
- Pure **ESP-IDF 5.3** (PlatformIO `framework = espidf`), no Arduino.
- The bridge task runs on **core 1** with a non-blocking `select()` loop. Ethernet, lwIP and the web server run on **core 0**.
- 4 bytes of overhead per packet (`len u16 | port u16 | payload`), TCP_NODELAY, no memory allocation in the data path.
- Split horizon and full mesh mean no loops. Own broadcasts and echoes (50 ms hash) are dropped.
- If a peer is too slow, whole packets are dropped (4 KB buffer per peer). Nothing queues up and the framing stays intact.
- Ping every second. A dead connection is detected after 4 s, followed by a reconnect with 0.25–4 s backoff.
- `sdkconfig.defaults`:
  - 48 lwIP sockets
  - larger UDP/TCP queues and Ethernet DMA buffers
  - lwIP in IRAM, `-O2`, 240 MHz, FreeRTOS at 1 kHz
  - rollback on a failed update
  - coredump to flash
- Firmware update via the web UI with a progress display. New firmware is marked valid only after it has run with
  an IP for 15 s. If it crashes before that, the bootloader automatically starts the previous firmware.

## Build and flash
The WT32-ETH01 has no USB port. You need a USB-TTL adapter (3.3 V) wired as follows:
TX→RX0, RX→TX0, GND, 5 V. **Pull IO0 to GND for flashing**, then release it and press reset.
```
pio run -t upload
pio device monitor
```
- The first build downloads ESP-IDF and takes a few minutes.
- After changing `sdkconfig.defaults` or `partitions.csv`, run `pio run -t fullclean` once.
- The partition table must be flashed **once via USB**. Later updates can be done in the web UI
  (**Update** tab, file `.pio/build/wt32-eth01/firmware.bin`).

## Tests
```
bash test/run.sh
```
- **Bridge tests** (`test/test_bridge.py`): the real `src/bridge.cpp` is built as a host program
  (`test/host/`, POSIX sockets instead of lwIP). Python plays the other mesh nodes over `127.0.0.x`.
  Covered: forwarding of 500 packets in order, initiator/acceptor roles, reassembly of frames split into single bytes,
  broadcast on the original port, split horizon (no relaying, no echo), wrong key, unknown IP,
  refused TCP port, ping and dead-peer detection.
- **Web UI**: syntax check of the embedded JavaScript (needs `node`, skipped otherwise).
- Requirements: Linux, `g++`, `python3`. macOS only routes `127.0.0.1` on loopback, so the tests need Linux
  (or WSL / a container).

### CI (GitHub Actions)
`.github/workflows/ci.yml` runs on every push and pull request:
- **host-tests**: `bash test/run.sh`
- **firmware**: builds the firmware with ESP-IDF via PlatformIO, checks that it fits an app slot and attaches
  `firmware.bin`, `bootloader.bin` and `partitions.bin` as a downloadable artifact.

## Partitions (4 MB)
| Name | Size | Purpose |
|---|---|---|
| nvs | 20 KB | configuration |
| otadata | 8 KB | which app slot is active |
| app0 / app1 | 1.94 MB each | two slots for updates via the web UI |
| coredump | 64 KB | crash analysis |

## Setup
1. On first boot the node gets an IP via DHCP. The address is shown in the serial monitor and in the router.
2. Open `http://<ip>/` in a browser and go to the **Settings** tab. Give every node a **static IP** or a DHCP reservation.
3. Use the **same values on all nodes** for:
   - the node list (all IPs, the own IP may be included)
   - the TCP port (default 5555)
   - the shared key
4. Enter the UDP ports each node should listen on. The lists may differ per node.

The node with the lower IP always initiates the connection.

**Mismatching TCP port:** You set the port on each node yourself. If it does not match, the UI shows it:
- The initiating node (lower IP) reports "TCP port?", and the header shows the red pill "check TCP port".
- The other node cannot detect the problem. It shows "Waiting for this node to connect".
- A wrong key is shown as "key", an unreachable node as "offline".

## FRITZ!Box / WireGuard
- Connect the networks with a WireGuard LAN-to-LAN link. The subnets must differ,
  e.g. 192.168.178.0/24 and 192.168.179.0/24.
- Packets are routed without NAT, so every node sees the real IP of its peers.

## FlexRadio discovery (port 4992)
If a node listens on 4992, all other nodes broadcast the discovery on 4992 in their networks. SmartSDR clients there
then see the radios and connect **directly over WireGuard** to the radio. The bridge only carries the discovery,
not the audio and panadapter streams.

## Serial commands (115200 baud)
`status` · `reboot` · `reset` (factory reset, e.g. after entering a wrong static IP)

## Limits
- At most 16 nodes and 16 listened UDP ports per node. Sending works on any number of ports.
- At most 1472 bytes of payload per packet.
- Receivers see the bridge's IP as the sender, not the IP of the original device.
