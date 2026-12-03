#pragma once
#include <cstdint>

namespace net {
void     begin();   // start Ethernet (LAN8720), DHCP or static IP from the configuration
uint32_t ip();      // current IP (network byte order), 0 = no link / no IP
} // namespace net
