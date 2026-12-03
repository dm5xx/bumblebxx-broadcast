#pragma once
#include <cstdint>
#include <string>

namespace cfg {

constexpr uint8_t  MAX_PORTS = 16;             // UDP ports this node listens on (may be empty)
constexpr uint8_t  MAX_NODES = 16;             // entries in the node list (own IP may be included)
constexpr uint8_t  MAX_PEERS = MAX_NODES - 1;  // active TCP connections
constexpr uint16_t DEFAULT_TCP_PORT = 5555;
constexpr uint32_t VERSION = 4;

// IP addresses in network byte order
struct Config {
    uint32_t version;
    char     name[24];
    uint8_t  dhcp;
    uint32_t ip, gw, mask, dns;
    uint16_t tcpPort;
    uint8_t  nPorts;
    uint16_t ports[MAX_PORTS];
    uint8_t  nNodes;
    uint32_t nodes[MAX_NODES];
    char     key[33];
    char     adminPass[33];
};

extern Config c;

void load();
bool save();
void defaults(Config& t);
void factoryReset();

bool parseIp(const std::string& s, uint32_t& out);
bool parsePorts(Config& t, const std::string& s, std::string& err);
bool parseNodes(Config& t, const std::string& s, std::string& err);
bool validName(const std::string& s);
std::string portsToString(const Config& t);
std::string nodesToString(const Config& t);

} // namespace cfg
