FILE(GLOB_RECURSE app_sources ${CMAKE_SOURCE_DIR}/src/*.cpp)

idf_component_register(
    SRCS ${app_sources}
    INCLUDE_DIRS "."
    REQUIRES esp_eth esp_netif esp_event esp_http_server nvs_flash app_update
             esp_timer esp_partition lwip driver mbedtls esp_system log freertos
)
