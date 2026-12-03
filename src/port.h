#pragma once
// Small platform layer: time, logging, heap, IP formatting.
#include <cstdint>
#include <cstdio>

#ifdef BRIDGE_HOST_TEST
#include "host_port.h"          // host tests on a PC only
#else
#include "esp_timer.h"
#include "esp_log.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

inline uint32_t millis() { return (uint32_t)(esp_timer_get_time() / 1000); }
inline uint32_t freeHeap() { return esp_get_free_heap_size(); }
#define LOGI(tag, ...) ESP_LOGI(tag, __VA_ARGS__)
#define LOGW(tag, ...) ESP_LOGW(tag, __VA_ARGS__)
#endif

// IPv4 in network byte order (== lwIP s_addr / esp_ip4_addr.addr)
struct IpStr { char s[16]; };
inline IpStr ipStr(uint32_t net) {
    IpStr r;
    const uint8_t* b = (const uint8_t*)&net;
    snprintf(r.s, sizeof r.s, "%u.%u.%u.%u", b[0], b[1], b[2], b[3]);
    return r;
}
inline uint32_t mkIp(uint8_t a, uint8_t b, uint8_t c, uint8_t d) {
    uint32_t v;
    uint8_t* p = (uint8_t*)&v;
    p[0] = a; p[1] = b; p[2] = c; p[3] = d;
    return v;
}
