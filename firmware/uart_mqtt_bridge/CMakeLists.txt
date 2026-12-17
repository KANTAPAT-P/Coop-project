# M2 / E1: ESP32 ตัวส่งต่อ — รับ JSON ทีละบรรทัดทาง UART2 (จาก M1W) → WiFi → MQTT → ThingsBoard
# build: idf.py set-target esp32 && idf.py build flash monitor
cmake_minimum_required(VERSION 3.22)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(uart_mqtt_bridge)
