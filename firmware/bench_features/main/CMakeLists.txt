idf_component_register(
    SRCS "app_main.c" "features.c"
    INCLUDE_DIRS "."
    PRIV_REQUIRES esp_timer)

# แกล้งพัง (ทดสอบว่าตัววัดจับ FIFO ล้นได้): idf.py -DBENCH_INVERT=1 build · กลับคืน: idf.py -DBENCH_INVERT=0 build
if(BENCH_INVERT)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE BENCH_INVERT=1)
endif()
