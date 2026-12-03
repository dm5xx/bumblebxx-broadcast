// bumblebxx broadcast – UDP broadcast mesh for WT32-ETH01 (pure ESP-IDF)
//
// Core 0: Ethernet, lwIP, web server   ·   Core 1: bridge task (select loop)

#include "config.h"
#include "bridge.h"
#include "net.h"
#include "web.h"
#include "port.h"
#include "nvs_flash.h"
#include "esp_netif.h"
#include "esp_event.h"
#include "esp_ota_ops.h"
#include <cstring>

static const char* TAG = "main";

// Serial commands (115200 baud): status | reboot | reset
static void handleCommand(const char* line) {
    if (!strcmp(line, "status")) {
        printf("%s\n", bridge::statusJson().c_str());
    } else if (!strcmp(line, "reboot")) {
        esp_restart();
    } else if (!strcmp(line, "reset")) {
        printf("Factory reset, restarting ...\n");
        cfg::factoryReset();
        vTaskDelay(pdMS_TO_TICKS(200));
        esp_restart();
    } else if (*line) {
        printf("Commands: status | reboot | reset\n");
    }
}

extern "C" void app_main() {
    esp_err_t e = nvs_flash_init();
    if (e == ESP_ERR_NVS_NO_FREE_PAGES || e == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        e = nvs_flash_init();
    }
    ESP_ERROR_CHECK(e);

    cfg::load();
    LOGI(TAG, "bumblebxx broadcast '%s', TCP %u, %u UDP ports, %u nodes", cfg::c.name, cfg::c.tcpPort,
         cfg::c.nPorts, cfg::c.nNodes);

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    net::begin();
    bridge::start();
    web::begin();

    // Mark new firmware as valid only after it has run with an IP for 15 s.
    // If it crashes before that, the bootloader starts the previous one (rollback).
    uint32_t t0 = millis();
    bool valid = false;
    char line[40];
    size_t n = 0;
    for (;;) {
        int ch = fgetc(stdin);
        if (ch == EOF) {
            clearerr(stdin);
            if (!valid && net::ip() && millis() - t0 > 15000) {
                esp_ota_mark_app_valid_cancel_rollback();
                valid = true;
                LOGI(TAG, "Firmware marked as valid");
            }
            vTaskDelay(pdMS_TO_TICKS(50));
            continue;
        }
        if (ch == '\r' || ch == '\n') {
            line[n] = 0;
            handleCommand(line);
            n = 0;
        } else if (n < sizeof line - 1) {
            line[n++] = (char)ch;
        }
    }
}
