idf_component_register(
    SRCS "app_main.c" "line_check.c" "net.c" "espnow_rx.c" "route.c"
    INCLUDE_DIRS "."
    PRIV_REQUIRES esp_driver_uart esp_wifi esp_netif esp_event nvs_flash esp_timer)
