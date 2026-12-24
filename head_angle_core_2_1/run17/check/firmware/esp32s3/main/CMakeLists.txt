idf_component_register(
    SRCS "main.c" "mpu6050.c" "hap_replay.c" "app_replay.c" "app_capture.c"
    INCLUDE_DIRS "."
    REQUIRES head_angle_core
    PRIV_REQUIRES esp_driver_i2c esp_driver_uart esp_driver_usb_serial_jtag vfs esp_timer
)
