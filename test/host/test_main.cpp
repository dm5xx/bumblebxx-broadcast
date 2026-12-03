// Host test harness: runs the real bridge.cpp against POSIX sockets.
//
// Environment:
//   MYIP    own IP (default 127.0.0.2)        TCP     mesh TCP port (default 5555)
//   UDP     listened UDP ports, comma list    KEY     shared key (default "secret")
//   RUN_MS  run time before printing status (default 3000)
// Arguments: node IPs.
// Output: log lines, then one line "STATUS <json>".
#include "bridge.h"
#include "config.h"
#include "port.h"
#include <cstdlib>
#include <cstring>
#include <string>

static const char* env(const char* k, const char* d) {
    const char* v = getenv(k);
    return v && *v ? v : d;
}

int main(int argc, char** argv) {
    auto& c = cfg::c;
    cfg::defaults(c);
    strncpy(c.name, "test", sizeof c.name - 1);
    strncpy(c.key, env("KEY", "secret"), sizeof c.key - 1);
    c.tcpPort = (uint16_t)atoi(env("TCP", "5555"));
    std::string err;
    if (!cfg::parsePorts(c, env("UDP", ""), err)) { fprintf(stderr, "UDP: %s\n", err.c_str()); return 2; }
    std::string nodes;
    for (int i = 1; i < argc; i++) { nodes += argv[i]; nodes += ','; }
    if (!cfg::parseNodes(c, nodes, err)) { fprintf(stderr, "nodes: %s\n", err.c_str()); return 2; }
    uint32_t me;
    if (!cfg::parseIp(env("MYIP", "127.0.0.2"), me)) { fprintf(stderr, "MYIP invalid\n"); return 2; }

    bridge::start();
    bridge::setLocalIp(me);
    vTaskDelay(atoi(env("RUN_MS", "3000")));
    printf("STATUS %s\n", bridge::statusJson().c_str());
    fflush(stdout);
    return 0;
}
