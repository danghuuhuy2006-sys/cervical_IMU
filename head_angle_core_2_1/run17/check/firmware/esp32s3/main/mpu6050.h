/* mpu6050.h - đọc hai MPU6050 qua I2C, cấu hình đúng như initMPU()/readMPU() trong .ino.
 * Dùng API I2C master mới (driver/i2c_master.h) của ESP-IDF v5.2+. CHƯA biên dịch/chạy thử trên chip. */
#ifndef MPU6050_H
#define MPU6050_H
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum { MPU_T13 = 0, MPU_HEAD = 1 } mpu_id_t;
typedef struct { int16_t ax, ay, az, temp, gx, gy, gz; } mpu_raw_t;

bool mpu_bus_init(void);                      /* tạo bus I2C và thêm hai thiết bị 0x69, 0x68 */
bool mpu_init(mpu_id_t id);                   /* reset, cấu hình DLPF 20 Hz, ±2 g, ±250 °/s như .ino */
bool mpu_read(mpu_id_t id, mpu_raw_t *d);     /* đọc 14 byte từ thanh ghi 0x3B */

#ifdef __cplusplus
}
#endif

#endif
