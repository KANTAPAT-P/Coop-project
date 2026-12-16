# PoC ขั้น 1: บอร์ดเขียว (ESP32-WROOM-32 + MPU6050) → WiFi → MQTT → ThingsBoard
# build: idf.py set-target esp32 && idf.py build flash monitor
cmake_minimum_required(VERSION 3.22)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(poc_mpu6050)
