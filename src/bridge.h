#pragma once
#include <cstdint>
#include <string>

namespace bridge {

void        start();                    // starts the bridge task (core 1)
void        setLocalIp(uint32_t ipNet); // 0 = no link -> sockets are torn down
std::string statusJson();

} // namespace bridge
