idf_component_register(
    SRCS "main.c" "mpu6050.c" "hap_replay.c" "app_replay.c" "app_capture.c"
    INCLUDE_DIRS "."
    REQUIRES head_angle_core
    PRIV_REQUIRES driver esp_timer
)
