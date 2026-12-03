#pragma once
// Host replacement for the ESP-IDF parts of port.h (used by the host tests only).
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <thread>

inline uint32_t millis() {
    using namespace std::chrono;
    return (uint32_t)duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
}
inline uint32_t freeHeap() { return 100000; }
#define LOGI(tag, fmt, ...) (printf("[%s] " fmt "\n", tag, ##__VA_ARGS__), fflush(stdout))
#define LOGW LOGI
#define pdMS_TO_TICKS(x) (x)
inline void vTaskDelay(int ms) { std::this_thread::sleep_for(std::chrono::milliseconds(ms)); }
inline void xTaskCreatePinnedToCore(void (*f)(void*), const char*, int, void*, int, void*, int) {
    std::thread(f, nullptr).detach();
}
