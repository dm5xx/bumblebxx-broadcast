// Ethernet for WT32-ETH01: ESP32 EMAC + LAN8720 (PHY address 1),
// MDC GPIO23, MDIO GPIO18, external 50 MHz clock on GPIO0, oscillator enable on GPIO16.

#include "net.h"
#include "config.h"
#include "bridge.h"
#include "port.h"
#include "esp_eth.h"
#include "esp_netif.h"
#include "esp_event.h"
#include "driver/gpio.h"
#include <atomic>

namespace net {
namespace {

const char* TAG = "net";
constexpr gpio_num_t OSC_ENABLE = GPIO_NUM_16;

esp_netif_t*          netif = nullptr;
std::atomic<bool>     linkUp{false};
std::atomic<uint32_t> curIp{0};

void applyStaticIp() {
    const auto& c = cfg::c;
    esp_netif_dhcpc_stop(netif);   // "already stopped" error is fine
    esp_netif_ip_info_t info{};
    info.ip.addr = c.ip;
    info.netmask.addr = c.mask;
    info.gw.addr = c.gw;
    esp_netif_set_ip_info(netif, &info);
    esp_netif_dns_info_t dns{};
    dns.ip.type = ESP_IPADDR_TYPE_V4;
    dns.ip.u_addr.ip4.addr = c.dns;
    esp_netif_set_dns_info(netif, ESP_NETIF_DNS_MAIN, &dns);
}

void onEth(void*, esp_event_base_t, int32_t id, void*) {
    if (id == ETHERNET_EVENT_CONNECTED) {
        linkUp = true;
        LOGI(TAG, "Link up");
        if (!cfg::c.dhcp) applyStaticIp();
    } else if (id == ETHERNET_EVENT_DISCONNECTED) {
        linkUp = false;
        LOGW(TAG, "Link down");
    }
}

void onIp(void*, esp_event_base_t, int32_t, void* data) {
    auto* e = (ip_event_got_ip_t*)data;
    LOGI(TAG, "IP %s", ipStr(e->ip_info.ip.addr).s);
}

// Reports link/IP changes to the bridge (which rebuilds on change)
void watch(void*) {
    for (;;) {
        uint32_t ip = 0;
        esp_netif_ip_info_t info;
        if (linkUp && esp_netif_get_ip_info(netif, &info) == ESP_OK) ip = info.ip.addr;
        curIp = ip;
        bridge::setLocalIp(ip);
        vTaskDelay(pdMS_TO_TICKS(250));
    }
}

} // namespace

void begin() {
    gpio_reset_pin(OSC_ENABLE);
    gpio_set_direction(OSC_ENABLE, GPIO_MODE_OUTPUT);
    gpio_set_level(OSC_ENABLE, 1);
    vTaskDelay(pdMS_TO_TICKS(20));

    esp_netif_config_t ncfg = ESP_NETIF_DEFAULT_ETH();
    netif = esp_netif_new(&ncfg);
    esp_netif_set_hostname(netif, cfg::c.name);

    eth_mac_config_t mac_config = ETH_MAC_DEFAULT_CONFIG();
    eth_esp32_emac_config_t emac{};
    emac.smi_gpio.mdc_num = 23;
    emac.smi_gpio.mdio_num = 18;
    emac.interface = EMAC_DATA_INTERFACE_RMII;
    emac.clock_config.rmii.clock_mode = EMAC_CLK_EXT_IN;
    emac.clock_config.rmii.clock_gpio = EMAC_CLK_IN_GPIO;
    emac.dma_burst_len = ETH_DMA_BURST_LEN_32;
    esp_eth_mac_t* mac = esp_eth_mac_new_esp32(&emac, &mac_config);

    eth_phy_config_t phy_config = ETH_PHY_DEFAULT_CONFIG();
    phy_config.phy_addr = 1;
    phy_config.reset_gpio_num = -1;
    esp_eth_phy_t* phy = esp_eth_phy_new_lan87xx(&phy_config);

    esp_eth_config_t ecfg = ETH_DEFAULT_CONFIG(mac, phy);
    esp_eth_handle_t eth = nullptr;
    ESP_ERROR_CHECK(esp_eth_driver_install(&ecfg, &eth));
    ESP_ERROR_CHECK(esp_netif_attach(netif, esp_eth_new_netif_glue(eth)));
    ESP_ERROR_CHECK(esp_event_handler_register(ETH_EVENT, ESP_EVENT_ANY_ID, onEth, nullptr));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_ETH_GOT_IP, onIp, nullptr));
    ESP_ERROR_CHECK(esp_eth_start(eth));

    xTaskCreatePinnedToCore(watch, "netwatch", 3072, nullptr, 3, nullptr, 0);
}

uint32_t ip() { return curIp; }

} // namespace net
