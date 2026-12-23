# จับเวลาการคำนวณตัวชี้วัดต่อหน้าต่าง (4,096 จุด × 3 แกน @ 3,200 Hz) ด้วยข้อมูลสังเคราะห์ ไม่ต้องมีเซ็นเซอร์
# build: idf.py set-target esp32 && idf.py build flash monitor   (ESP32-S3: set-target esp32s3)
cmake_minimum_required(VERSION 3.22)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(bench_features)
