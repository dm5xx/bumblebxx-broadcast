// UDP broadcast <-> TCP mesh
//
// Flow:
//   local UDP broadcast (listened port) -> to all connected peers (TCP)
//   frame from a peer                   -> sent locally as 255.255.255.255:<port>,
//                                          always on the original port – even if this
//                                          node does not listen on that port itself
// Frames received from peers are NEVER passed on to other peers (split horizon).
// Every node connects to every other node (full mesh), so loops across the mesh
// are impossible.
//
// Wire-Format (TCP):
//   Hello: 'B''R''G''1' + FNV1a(key) (u32 BE)      – once per connection
//   Frame: len (u16 BE) | port (u16 BE) | payload  – 4 bytes overhead
//   Ping : len=0, port=0
//
// Who connects to whom: the node with the numerically lower IP initiates,
// the higher one accepts. So there is exactly one connection per pair.

#include "bridge.h"
#include "config.h"
#include "port.h"
#include "lwip/sockets.h"
#include "lwip/inet.h"
#include <fcntl.h>
#include <errno.h>
#include <cstring>
#include <cstdlib>
#include <algorithm>

namespace bridge {
namespace {

const char* TAG = "bridge";

constexpr size_t   MAX_PAYLOAD = 1472;               // max. UDP payload without fragmentation
constexpr size_t   HDR         = 4;
constexpr size_t   HELLO_LEN   = 8;
constexpr size_t   RX_CAP      = HDR + MAX_PAYLOAD;
constexpr size_t   TX_CAP      = 4096;               // send buffer per peer, dropped on overflow
constexpr uint32_t PING_MS     = 1000;
constexpr uint32_t DEAD_MS     = 4000;               // no byte received -> connection dead
constexpr uint32_t HELLO_MS    = 3000;
constexpr uint32_t CONNECT_MS  = 3000;
constexpr uint32_t BACKOFF_MIN = 250;
constexpr uint32_t BACKOFF_MAX = 4000;
constexpr uint32_t DEDUP_MS    = 50;                 // echo suppression
constexpr int      DEDUP_N     = 32;
constexpr int      UDP_BATCH   = 32;                 // max. datagrams per socket and loop pass
constexpr int      TCP_BATCH   = 8;

const uint8_t MAGIC[4] = {'B', 'R', 'G', '1'};

enum class St : uint8_t { Idle, Connecting, Hello, Up };
// Reason for the last disconnect – shown in the UI (e.g. mismatching TCP port)
enum class Err : uint8_t { None, Refused, Unreach, Timeout, Hello, Key, Dead, Io, Proto };

struct Peer {
    uint32_t ip = 0;          // network byte order
    bool     initiator = false;
    int      fd = -1;
    St       st = St::Idle;
    uint32_t tState = 0, lastRx = 0, lastTx = 0, nextTry = 0, backoff = BACKOFF_MIN;
    size_t   rxLen = 0, txLen = 0;
    uint8_t* rx = nullptr;
    uint8_t* tx = nullptr;
    uint32_t rxFrames = 0, txFrames = 0, drops = 0, connects = 0;
    Err      err = Err::None;
};

struct PortSock {          // port this node listens on
    uint16_t port = 0;
    int      fd = -1;
};

struct PortStat {          // counters per port (listened + send-only)
    uint16_t port;
    bool     listen;
    uint32_t in, out, err;
};
constexpr int MAX_STATS = 24;

Peer     peers[cfg::MAX_PEERS];
int      nPeers = 0;
PortSock ports[cfg::MAX_PORTS];
int      nPorts = 0;
int      listenFd = -1;
int      sendFd = -1;     // broadcast for ports this node does not listen on
PortStat stats[MAX_STATS];
volatile int nStats = 0;
uint32_t otherOut = 0;   // ports that no longer fit into the table

volatile uint32_t myIp = 0;
uint32_t keyHash = 0;
uint32_t ownDrops = 0, dupDrops = 0, rejected = 0;

struct { uint32_t h, t; } dedup[DEDUP_N];
int dedupPos = 0;

uint8_t buf[HDR + MAX_PAYLOAD + 1];   // used by the bridge task only; one spare byte shows a datagram that is too long

// ---------------------------------------------------------------- helpers

inline uint32_t fnv(const uint8_t* d, size_t n, uint32_t h = 2166136261u) {
    while (n--) { h ^= *d++; h *= 16777619u; }
    return h;
}
inline uint32_t hashPkt(uint16_t port, const uint8_t* d, size_t n) {
    uint8_t p[2] = {uint8_t(port >> 8), uint8_t(port)};
    return fnv(d, n, fnv(p, 2));
}
inline uint16_t be16(const uint8_t* p) { return uint16_t(p[0]) << 8 | p[1]; }
inline uint32_t be32(const uint8_t* p) {
    return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}
inline bool due(uint32_t now, uint32_t t) { return int32_t(now - t) >= 0; }
inline bool wouldBlock() { return errno == EAGAIN || errno == EWOULDBLOCK; }

bool isDup(uint32_t h, uint32_t now) {
    for (auto& e : dedup)
        if (e.h == h && now - e.t < DEDUP_MS) return true;
    return false;
}
void remember(uint32_t h, uint32_t now) {
    dedup[dedupPos] = {h, now};
    dedupPos = (dedupPos + 1) % DEDUP_N;
}

void setNonBlock(int fd) {
    int f = fcntl(fd, F_GETFL, 0);
    fcntl(fd, F_SETFL, f | O_NONBLOCK);
}

void tuneTcp(int fd) {
    int one = 1;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
    setsockopt(fd, SOL_SOCKET, SO_KEEPALIVE, &one, sizeof one);
#ifdef TCP_KEEPIDLE
    int idle = 3, intvl = 1, cnt = 3;
    setsockopt(fd, IPPROTO_TCP, TCP_KEEPIDLE, &idle, sizeof idle);
    setsockopt(fd, IPPROTO_TCP, TCP_KEEPINTVL, &intvl, sizeof intvl);
    setsockopt(fd, IPPROTO_TCP, TCP_KEEPCNT, &cnt, sizeof cnt);
#endif
}

Peer* findPeer(uint32_t ip) {
    for (int i = 0; i < nPeers; i++) if (peers[i].ip == ip) return &peers[i];
    return nullptr;
}
PortSock* findPort(uint16_t port) {
    for (int i = 0; i < nPorts; i++) if (ports[i].port == port) return &ports[i];
    return nullptr;
}

PortStat* stat(uint16_t port, bool listen = false) {
    int n = nStats;
    for (int i = 0; i < n; i++) if (stats[i].port == port) return &stats[i];
    if (n >= MAX_STATS) return nullptr;
    stats[n] = PortStat{port, listen, 0, 0, 0};
    nStats = n + 1;
    return &stats[n];
}

const char* errName(Err e) {
    switch (e) {
        case Err::Refused: return "refused";
        case Err::Unreach: return "unreach";
        case Err::Timeout: return "timeout";
        case Err::Hello:   return "hello";
        case Err::Key:     return "key";
        case Err::Dead:    return "dead";
        case Err::Io:      return "io";
        case Err::Proto:   return "proto";
        default:           return "";
    }
}

Err connectErr(int e) {
    if (e == ECONNREFUSED || e == ECONNRESET) return Err::Refused;
    if (e == EHOSTUNREACH || e == ENETUNREACH) return Err::Unreach;
    if (e == ETIMEDOUT) return Err::Timeout;
    return Err::Io;
}

const char* stName(St s) {
    switch (s) {
        case St::Connecting: return "connecting";
        case St::Hello:      return "hello";
        case St::Up:         return "up";
        default:             return "down";
    }
}

// ---------------------------------------------------------------- peers

void closePeer(Peer& p, uint32_t now, Err why) {
    if (p.fd >= 0) {
        ::close(p.fd);
        if (p.st == St::Up)
            LOGI(TAG, "%s disconnected (%s)", ipStr(p.ip).s, errName(why));
    }
    p.err = why;
    p.fd = -1;
    p.st = St::Idle;
    p.rxLen = p.txLen = 0;
    p.nextTry = now + p.backoff;
    p.backoff = std::min(p.backoff * 2, BACKOFF_MAX);
}

// Sends a complete frame or drops it as a whole (framing stays intact).
// Returns false = socket broken, peer was closed.
bool rawSend(Peer& p, const uint8_t* d, size_t n, uint32_t now) {
    if (p.txLen == 0) {
        int s = ::send(p.fd, d, n, 0);
        if (s == (int)n) { p.lastTx = now; return true; }
        if (s < 0) {
            if (!wouldBlock()) { closePeer(p, now, Err::Io); return false; }
            s = 0;
        }
        p.lastTx = now;
        d += s; n -= s;            // remainder always fits (n <= RX_CAP < TX_CAP)
    } else if (p.txLen + n > TX_CAP) {
        p.drops++;                 // peer too slow: drop rather than queue up
        return true;
    }
    memcpy(p.tx + p.txLen, d, n);
    p.txLen += n;
    return true;
}

void flush(Peer& p, uint32_t now) {
    if (!p.txLen) return;
    int s = ::send(p.fd, p.tx, p.txLen, 0);
    if (s < 0) {
        if (!wouldBlock()) closePeer(p, now, Err::Io);
        return;
    }
    p.txLen -= s;
    if (p.txLen) memmove(p.tx, p.tx + s, p.txLen);
    p.lastTx = now;
}

void onConnected(Peer& p, uint32_t now) {
    p.st = St::Hello;
    p.tState = p.lastRx = now;
    p.rxLen = p.txLen = 0;
    uint8_t h[HELLO_LEN];
    memcpy(h, MAGIC, 4);
    h[4] = keyHash >> 24; h[5] = keyHash >> 16; h[6] = keyHash >> 8; h[7] = keyHash;
    rawSend(p, h, sizeof h, now);
}

void startConnect(Peer& p, uint32_t now) {
    int fd = ::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (fd < 0) { p.nextTry = now + 1000; return; }
    setNonBlock(fd);
    tuneTcp(fd);
    sockaddr_in a{};
    a.sin_family = AF_INET;
    a.sin_port = htons(cfg::c.tcpPort);
    a.sin_addr.s_addr = p.ip;
#ifdef BRIDGE_HOST_TEST
    sockaddr_in local{};
    local.sin_family = AF_INET;
    local.sin_addr.s_addr = myIp;
    if (::bind(fd, (sockaddr*)&local, sizeof local) < 0) {
        ::close(fd);
        p.nextTry = now + 1000;
        return;
    }
#endif
    p.fd = fd;
    p.tState = now;
    int r = ::connect(fd, (sockaddr*)&a, sizeof a);
    if (r == 0) onConnected(p, now);
    else if (errno == EINPROGRESS) p.st = St::Connecting;
    else closePeer(p, now, connectErr(errno));
}

void onConnectDone(Peer& p, uint32_t now) {
    int err = 0;
    socklen_t l = sizeof err;
    getsockopt(p.fd, SOL_SOCKET, SO_ERROR, &err, &l);
    if (err) closePeer(p, now, connectErr(err));
    else onConnected(p, now);
}

// Frame from a peer -> broadcast locally, always on the original port
void onFrame(Peer& p, uint16_t port, const uint8_t* d, size_t len, uint32_t now) {
    if (port == 0) return;                        // ping (or invalid)
    p.rxFrames++;
    remember(hashPkt(port, d, len), now);         // recognise our own echo later
    PortSock* ps = findPort(port);                // if this node listens on the port, send from that socket
    int fd = ps ? ps->fd : sendFd;
    PortStat* st = stat(port);
    sockaddr_in dst{};
    dst.sin_family = AF_INET;
    dst.sin_port = htons(port);
    dst.sin_addr.s_addr = INADDR_BROADCAST;
    bool ok = fd >= 0 && ::sendto(fd, d, len, 0, (sockaddr*)&dst, sizeof dst) >= 0;
    if (st) (ok ? st->out : st->err)++;
    else if (ok) otherOut++;
}

void onReadable(Peer& p, uint32_t now) {
    for (int it = 0; it < TCP_BATCH; it++) {
        int n = ::recv(p.fd, p.rx + p.rxLen, RX_CAP - p.rxLen, 0);
        if (n == 0) { closePeer(p, now, Err::Io); return; }
        if (n < 0) {
            if (wouldBlock()) return;
            closePeer(p, now, Err::Io);
            return;
        }
        p.rxLen += n;
        p.lastRx = now;

        size_t off = 0;
        if (p.st == St::Hello) {
            if (p.rxLen < HELLO_LEN) continue;
            if (memcmp(p.rx, MAGIC, 4) != 0 || be32(p.rx + 4) != keyHash) {
                LOGI(TAG, "%s: wrong key", ipStr(p.ip).s);
                rejected++;
                closePeer(p, now, Err::Key);
                p.nextTry = now + BACKOFF_MAX;
                return;
            }
            off = HELLO_LEN;
            p.st = St::Up;
            p.err = Err::None;
            p.backoff = BACKOFF_MIN;
            p.connects++;
            LOGI(TAG, "%s connected", ipStr(p.ip).s);
        }
        while (p.rxLen - off >= HDR) {
            const uint8_t* f = p.rx + off;
            uint16_t len = be16(f), port = be16(f + 2);
            if (len > MAX_PAYLOAD) { closePeer(p, now, Err::Proto); return; }
            if (p.rxLen - off < HDR + len) break;
            onFrame(p, port, f + HDR, len, now);
            off += HDR + len;
        }
        if (off) {
            p.rxLen -= off;
            if (p.rxLen) memmove(p.rx, p.rx + off, p.rxLen);
        }
    }
}

void acceptAll(uint32_t now) {
    for (;;) {
        sockaddr_in a{};
        socklen_t l = sizeof a;
        int fd = ::accept(listenFd, (sockaddr*)&a, &l);
        if (fd < 0) return;
        Peer* p = findPeer(a.sin_addr.s_addr);
        if (!p) { ::close(fd); rejected++; continue; }   // not in the node list
        if (p->fd >= 0) ::close(p->fd);                   // replace old (possibly dead) connection
        p->fd = fd;
        setNonBlock(fd);
        tuneTcp(fd);
        onConnected(*p, now);
    }
}

// ---------------------------------------------------------------- UDP

void onUdp(PortSock& ps, uint32_t now) {
    PortStat* st = stat(ps.port, true);
    for (int it = 0; it < UDP_BATCH; it++) {
        sockaddr_in src{};
        socklen_t sl = sizeof src;
        int n = ::recvfrom(ps.fd, buf + HDR, MAX_PAYLOAD + 1, 0, (sockaddr*)&src, &sl);
        if (n < 0) return;
        // Longer than a frame can carry: read cut off it would travel on as if it were complete. Dropped and
        // counted, as the Python node does.
        if (n > (int)MAX_PAYLOAD) { if (st) st->err++; continue; }
        if (src.sin_addr.s_addr == myIp) { ownDrops++; continue; }   // our own broadcast
        uint32_t h = hashPkt(ps.port, buf + HDR, n);
        if (isDup(h, now)) { dupDrops++; continue; }                // echo of a mesh frame
        if (st) st->in++;
        buf[0] = n >> 8;       buf[1] = n;
        buf[2] = ps.port >> 8; buf[3] = ps.port;
        for (int i = 0; i < nPeers; i++) {
            Peer& p = peers[i];
            if (p.st != St::Up) continue;
            if (rawSend(p, buf, HDR + n, now)) p.txFrames++;
        }
    }
}

// ---------------------------------------------------------------- lifecycle

void teardown() {
    for (int i = 0; i < nPorts; i++) if (ports[i].fd >= 0) ::close(ports[i].fd);
    for (int i = 0; i < nPeers; i++) if (peers[i].fd >= 0) ::close(peers[i].fd);
    if (listenFd >= 0) ::close(listenFd);
    if (sendFd >= 0) ::close(sendFd);
    listenFd = sendFd = -1;
    nPorts = nPeers = 0;
    nStats = 0;
    otherOut = 0;
}

void setup(uint32_t ip) {
    const auto& c = cfg::c;
    keyHash = fnv((const uint8_t*)c.key, strlen(c.key));
    uint32_t now = millis();
    int one = 1;

    for (uint8_t i = 0; i < c.nPorts; i++) {
        int fd = ::socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (fd < 0) continue;
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
        setsockopt(fd, SOL_SOCKET, SO_BROADCAST, &one, sizeof one);
        sockaddr_in a{};
        a.sin_family = AF_INET;
        a.sin_port = htons(c.ports[i]);
        a.sin_addr.s_addr = htonl(INADDR_ANY);     // receives 255.255.255.255, subnet broadcast and unicast
        if (::bind(fd, (sockaddr*)&a, sizeof a) < 0) {
            LOGI(TAG, "UDP %u bind failed", c.ports[i]);
            ::close(fd);
            continue;
        }
        setNonBlock(fd);
        PortSock& ps = ports[nPorts++];
        ps = PortSock{};
        ps.port = c.ports[i];
        ps.fd = fd;
        stat(ps.port, true);
    }

    sendFd = ::socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (sendFd >= 0) {
        setsockopt(sendFd, SOL_SOCKET, SO_BROADCAST, &one, sizeof one);
        setNonBlock(sendFd);
    }

    listenFd = ::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (listenFd >= 0) {
        setsockopt(listenFd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
        sockaddr_in a{};
        a.sin_family = AF_INET;
        a.sin_port = htons(c.tcpPort);
#ifdef BRIDGE_HOST_TEST
        a.sin_addr.s_addr = ip;
#else
        a.sin_addr.s_addr = htonl(INADDR_ANY);
#endif
        if (::bind(listenFd, (sockaddr*)&a, sizeof a) < 0 || ::listen(listenFd, 4) < 0) {
            LOGI(TAG, "TCP %u listen failed", c.tcpPort);
            ::close(listenFd);
            listenFd = -1;
        } else {
            setNonBlock(listenFd);
        }
    }

    for (uint8_t i = 0; i < c.nNodes && nPeers < cfg::MAX_PEERS; i++) {
        uint32_t nip = c.nodes[i];
        if (nip == ip) continue;                   // own IP may be in the list
        Peer& p = peers[nPeers++];
        uint8_t* rx = p.rx; uint8_t* tx = p.tx;     // reuse buffers
        p = Peer{};
        p.rx = rx ? rx : (uint8_t*)malloc(RX_CAP);
        p.tx = tx ? tx : (uint8_t*)malloc(TX_CAP);
        if (!p.rx || !p.tx) {                       // out of memory: without buffers the peer cannot be served
            LOGI(TAG, "no memory for peer %s", ipStr(nip).s);
            nPeers--;
            break;
        }
        p.ip = nip;
        p.initiator = ntohl(ip) < ntohl(nip);
        p.nextTry = now;
    }
    LOGI(TAG, "active: %d UDP ports, %d peers, TCP %u", nPorts, nPeers, c.tcpPort);
}

void housekeeping(uint32_t now) {
    for (int i = 0; i < nPeers; i++) {
        Peer& p = peers[i];
        switch (p.st) {
            case St::Idle:
                if (p.initiator && due(now, p.nextTry)) startConnect(p, now);
                break;
            case St::Connecting:
                if (now - p.tState > CONNECT_MS) closePeer(p, now, Err::Timeout);
                break;
            case St::Hello:
                if (now - p.tState > HELLO_MS) closePeer(p, now, Err::Hello);
                break;
            case St::Up:
                if (now - p.lastRx > DEAD_MS) { closePeer(p, now, Err::Dead); break; }
                if (now - p.lastTx >= PING_MS) {
                    static const uint8_t ping[HDR] = {0, 0, 0, 0};
                    rawSend(p, ping, HDR, now);
                }
                break;
        }
    }
}

void task(void*) {
    uint32_t built = 0, lastHk = 0;
    for (;;) {
        uint32_t ip = myIp;
        if (ip != built) {
            teardown();
            built = ip;
            if (ip) setup(ip);
        }
        if (!ip) { vTaskDelay(pdMS_TO_TICKS(100)); continue; }

        fd_set r, w;
        FD_ZERO(&r);
        FD_ZERO(&w);
        int mx = -1;
        auto add = [&](int fd, fd_set& s) { FD_SET(fd, &s); if (fd > mx) mx = fd; };
        for (int i = 0; i < nPorts; i++) add(ports[i].fd, r);
        if (listenFd >= 0) add(listenFd, r);
        for (int i = 0; i < nPeers; i++) {
            Peer& p = peers[i];
            if (p.fd < 0) continue;
            if (p.st != St::Connecting) add(p.fd, r);
            if (p.st == St::Connecting || p.txLen) add(p.fd, w);
        }

        int n = 0;
        if (mx >= 0) {
            timeval tv{0, 20000};
            n = ::select(mx + 1, &r, &w, nullptr, &tv);
            if (n < 0) vTaskDelay(pdMS_TO_TICKS(5));
        } else {
            vTaskDelay(pdMS_TO_TICKS(20));
        }
        uint32_t now = millis();

        if (n > 0) {
            for (int i = 0; i < nPorts; i++)
                if (FD_ISSET(ports[i].fd, &r)) onUdp(ports[i], now);
            for (int i = 0; i < nPeers; i++) {
                Peer& p = peers[i];
                int fd = p.fd;
                if (fd < 0) continue;
                if (FD_ISSET(fd, &w)) {
                    if (p.st == St::Connecting) onConnectDone(p, now);
                    else flush(p, now);
                }
                if (p.fd == fd && p.st != St::Connecting && FD_ISSET(fd, &r)) onReadable(p, now);
            }
            if (listenFd >= 0 && FD_ISSET(listenFd, &r)) acceptAll(now);
        }

        if (now - lastHk >= 50) { housekeeping(now); lastHk = now; }
    }
}

} // namespace

// ---------------------------------------------------------------- API

void start() {
    xTaskCreatePinnedToCore(task, "bridge", 6144, nullptr, 10, nullptr, 1);
}

void setLocalIp(uint32_t ipNet) { myIp = ipNet; }

std::string statusJson() {
    std::string s;
    s.reserve(1536);
    char tmp[240];
    snprintf(tmp, sizeof tmp,
             "{\"name\":\"%s\",\"ip\":\"%s\",\"tcpPort\":%u,\"uptime\":%lu,\"heap\":%u,"
             "\"ownDrops\":%lu,\"dupDrops\":%lu,\"otherOut\":%lu,\"rejected\":%lu,\"ports\":[",
             cfg::c.name, ipStr(myIp).s, cfg::c.tcpPort, (unsigned long)(millis() / 1000),
             (unsigned)freeHeap(), (unsigned long)ownDrops, (unsigned long)dupDrops,
             (unsigned long)otherOut, (unsigned long)rejected);
    s += tmp;
    int n = nStats;
    for (int i = 0; i < n; i++) {
        const PortStat& p = stats[i];
        snprintf(tmp, sizeof tmp, "%s{\"port\":%u,\"listen\":%s,\"in\":%lu,\"out\":%lu,\"err\":%lu}", i ? "," : "",
                 p.port, p.listen ? "true" : "false", (unsigned long)p.in, (unsigned long)p.out,
                 (unsigned long)p.err);
        s += tmp;
    }
    s += "],\"peers\":[";
    for (int i = 0; i < nPeers; i++) {
        const Peer& p = peers[i];
        snprintf(tmp, sizeof tmp,
                 "%s{\"ip\":\"%s\",\"state\":\"%s\",\"dir\":\"%s\",\"err\":\"%s\",\"rx\":%lu,\"tx\":%lu,"
                 "\"drops\":%lu,\"connects\":%lu,\"queued\":%u}",
                 i ? "," : "", ipStr(p.ip).s, stName(p.st),
                 p.initiator ? "out" : "in", errName(p.err), (unsigned long)p.rxFrames,
                 (unsigned long)p.txFrames, (unsigned long)p.drops, (unsigned long)p.connects,
                 (unsigned)p.txLen);
        s += tmp;
    }
    s += "]}";
    return s;
}

} // namespace bridge
