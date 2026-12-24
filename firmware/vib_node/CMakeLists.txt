# vib_node: ADXL345 (SPI) → ESP32-S3 · ขั้นที่ 1 = อ่าน FIFO + ประกอบหน้าต่าง + พิมพ์สรุป
# build: idf.py set-target esp32s3 && idf.py build flash monitor
cmake_minimum_required(VERSION 3.22)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(vib_node)
