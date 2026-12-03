#include "config.h"
#include "port.h"
#include "nvs.h"
#include <cstring>
#include <cctype>

namespace cfg {

Config c;
static const char* NS = "bridge";

void defaults(Config& t) {
    memset(&t, 0, sizeof t);
    t.version = VERSION;
    strncpy(t.name, "bumblebee-bc", sizeof t.name - 1);
    t.dhcp    = 1;
    t.ip      = mkIp(192, 168, 178, 250);
    t.gw      = mkIp(192, 168, 178, 1);
    t.mask    = mkIp(255, 255, 255, 0);
    t.dns     = t.gw;
    t.tcpPort = DEFAULT_TCP_PORT;
    t.nPorts  = 0;                         // UDP list empty by default
    strncpy(t.key, "change-me", sizeof t.key - 1);
}

void load() {
    bool ok = false;
    nvs_handle_t h;
    if (nvs_open(NS, NVS_READONLY, &h) == ESP_OK) {
        size_t len = sizeof c;
        ok = nvs_get_blob(h, "cfg", &c, &len) == ESP_OK && len == sizeof c && c.version == VERSION;
        nvs_close(h);
    }
    if (!ok) defaults(c);
    c.name[sizeof c.name - 1] = 0;
    c.key[sizeof c.key - 1] = 0;
    c.adminPass[sizeof c.adminPass - 1] = 0;
    if (c.nPorts > MAX_PORTS) c.nPorts = MAX_PORTS;
    if (c.nNodes > MAX_NODES) c.nNodes = MAX_NODES;
    if (!c.tcpPort) c.tcpPort = DEFAULT_TCP_PORT;
}

bool save() {
    nvs_handle_t h;
    if (nvs_open(NS, NVS_READWRITE, &h) != ESP_OK) return false;
    bool ok = nvs_set_blob(h, "cfg", &c, sizeof c) == ESP_OK && nvs_commit(h) == ESP_OK;
    nvs_close(h);
    return ok;
}

void factoryReset() {
    nvs_handle_t h;
    if (nvs_open(NS, NVS_READWRITE, &h) == ESP_OK) {
        nvs_erase_all(h);
        nvs_commit(h);
        nvs_close(h);
    }
}

// Strict: exactly four decimal octets
bool parseIp(const std::string& s, uint32_t& out) {
    uint8_t b[4];
    int part = 0, val = -1;
    for (size_t i = 0; i <= s.size(); i++) {
        char ch = i < s.size() ? s[i] : '.';
        if (ch >= '0' && ch <= '9') {
            val = (val < 0 ? 0 : val * 10) + (ch - '0');
            if (val > 255) return false;
        } else if (ch == '.') {
            if (val < 0 || part > 3) return false;
            b[part++] = (uint8_t)val;
            val = -1;
        } else {
            return false;
        }
    }
    if (part != 4) return false;
    out = mkIp(b[0], b[1], b[2], b[3]);
    return true;
}

// Splits on comma, semicolon, space, newline
template <typename F>
static bool forEachToken(const std::string& s, F f) {
    std::string tok;
    for (size_t i = 0; i <= s.size(); i++) {
        char ch = i < s.size() ? s[i] : ',';
        if (ch == ',' || ch == ';' || ch == ' ' || ch == '\n' || ch == '\r' || ch == '\t') {
            if (!tok.empty() && !f(tok)) return false;
            tok.clear();
        } else {
            tok += ch;
        }
    }
    return true;
}

bool parsePorts(Config& t, const std::string& s, std::string& err) {
    uint16_t tmp[MAX_PORTS];
    uint8_t n = 0;
    bool ok = forEachToken(s, [&](const std::string& tok) {
        long v = 0;
        for (char ch : tok) {
            if (ch < '0' || ch > '9' || v > 65535) { v = -1; break; }
            v = v * 10 + (ch - '0');
        }
        if (v < 1 || v > 65535) { err = "Invalid UDP port: " + tok; return false; }
        for (uint8_t j = 0; j < n; j++) if (tmp[j] == v) return true;
        if (n >= MAX_PORTS) { err = "At most " + std::to_string(MAX_PORTS) + " UDP ports"; return false; }
        tmp[n++] = (uint16_t)v;
        return true;
    });
    if (!ok) return false;
    memcpy(t.ports, tmp, sizeof tmp);
    t.nPorts = n;
    return true;
}

bool parseNodes(Config& t, const std::string& s, std::string& err) {
    uint32_t tmp[MAX_NODES];
    uint8_t n = 0;
    bool ok = forEachToken(s, [&](const std::string& tok) {
        uint32_t v;
        if (!parseIp(tok, v) || v == 0) { err = "Invalid node IP: " + tok; return false; }
        for (uint8_t j = 0; j < n; j++) if (tmp[j] == v) return true;
        if (n >= MAX_NODES) { err = "At most " + std::to_string(MAX_NODES) + " nodes"; return false; }
        tmp[n++] = v;
        return true;
    });
    if (!ok) return false;
    memcpy(t.nodes, tmp, sizeof tmp);
    t.nNodes = n;
    return true;
}

bool validName(const std::string& s) {
    if (s.empty() || s.size() >= sizeof(Config::name)) return false;
    for (char ch : s)
        if (!(isalnum((unsigned char)ch) || ch == '-')) return false;
    return true;
}

std::string portsToString(const Config& t) {
    std::string r;
    for (uint8_t i = 0; i < t.nPorts; i++) {
        if (i) r += ", ";
        r += std::to_string(t.ports[i]);
    }
    return r;
}

std::string nodesToString(const Config& t) {
    std::string r;
    for (uint8_t i = 0; i < t.nNodes; i++) {
        if (i) r += "\n";
        r += ipStr(t.nodes[i]).s;
    }
    return r;
}

} // namespace cfg
