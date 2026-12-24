idf_component_register(
    SRCS "app_main.c" "adxl345.c" "modbus_rtu.c" "regmap.c" "mb_slave.c"
    INCLUDE_DIRS "."
    PRIV_REQUIRES esp_driver_spi esp_driver_gpio esp_driver_uart esp_timer nvs_flash)
