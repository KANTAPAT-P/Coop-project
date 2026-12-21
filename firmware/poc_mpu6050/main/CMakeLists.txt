idf_component_register(
    SRCS "app_main.c" "sensor_mpu6050.c" "i2c_scan.c" "net.c" "espnow_link.c"
    INCLUDE_DIRS "."
    PRIV_REQUIRES esp_driver_i2c esp_wifi esp_netif esp_event nvs_flash esp_timer)
