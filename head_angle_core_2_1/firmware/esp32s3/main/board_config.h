/* board_config.h - hằng số phần cứng, lấy đúng từ esp32_dual_mpu6050_ble_fix.ino. */
#ifndef BOARD_CONFIG_H
#define BOARD_CONFIG_H
#include "sdkconfig.h"

#ifdef __cplusplus
extern "C" {
#endif

#define HAP_I2C_PORT        0            /* I2C_NUM_0 */
#define HAP_I2C_FREQ_HZ     400000       /* Wire.setClock(400000) */
#define HAP_I2C_TIMEOUT_MS  20           /* Wire.setTimeOut(20) */
#define HAP_ADDR_T13        0x69         /* cảm biến 1: thân (T1-T3) */
#define HAP_ADDR_HEAD       0x68         /* cảm biến 2: đầu */
#define HAP_SAMPLE_RATE_HZ  50
#define HAP_SAMPLE_US       (1000000ULL / HAP_SAMPLE_RATE_HZ)
#define HAP_MAX_ERR_STREAK  5

/* Hệ số đổi đơn vị: dải ±2 g (16384 LSB/g) và ±250 °/s (131 LSB/(°/s)), giống .ino */
#define HAP_ACCEL_SCALE     (1.0f / 16384.0f)
#define HAP_GYRO_SCALE      (1.0f / 131.0f * 0.017453293f)

#ifdef __cplusplus
}
#endif

#endif
