#pragma once
// Host stub: no flash; config.cpp only needs the parsing helpers in the tests.
#include <cstddef>
#include <cstdint>
typedef int esp_err_t;
typedef uint32_t nvs_handle_t;
#define ESP_OK 0
enum nvs_open_mode_t { NVS_READONLY, NVS_READWRITE };
inline esp_err_t nvs_open(const char*, nvs_open_mode_t, nvs_handle_t*) { return 1; }
inline esp_err_t nvs_get_blob(nvs_handle_t, const char*, void*, size_t*) { return 1; }
inline esp_err_t nvs_set_blob(nvs_handle_t, const char*, const void*, size_t) { return 0; }
inline esp_err_t nvs_commit(nvs_handle_t) { return 0; }
inline esp_err_t nvs_erase_all(nvs_handle_t) { return 0; }
inline void nvs_close(nvs_handle_t) {}
