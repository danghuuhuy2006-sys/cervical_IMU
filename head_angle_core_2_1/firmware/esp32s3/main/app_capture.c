/* app_capture.c - chế độ Capture: đọc hai MPU6050 thật ở 50 Hz, chạy lõi, in "@S/@C/@D" ra console.
 * Vòng lấy mẫu mô phỏng loop() của .ino: giữ nhịp tuyệt đối, đặt lại mốc nếu trễ quá 2 chu kỳ, tự init lại sau 5 lần lỗi liên tiếp. */
#include <stdio.h>
#include <stdlib.h>
#include "esp_err.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "board_config.h"
#include "hap_replay.h"
#include "mpu6050.h"

#if defined(CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG)
#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#endif

#if defined(CONFIG_HAP_MODE_CAPTURE)

static hap_replay_t s_rep;              /* ~8 KB */

#ifdef CONFIG_HAP_ROUND_LIKE_STAGE1
/* Giai đoạn 1 gửi "%.4f"/"%.5f" qua BLE rồi PC đọc lại; làm y hệt để kết quả khớp quy trình đã công bố */
static float q_stage1(float v, const char *fmt)
{
    char b[24];
    snprintf(b, sizeof(b), fmt, (double)v);
    return strtof(b, NULL);
}
#define QA(v) q_stage1((v), "%.4f")
#define QG(v) q_stage1((v), "%.5f")
#else
#define QA(v) (v)
#define QG(v) (v)
#endif

void hap_app_capture(void)
{
#if defined(CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG)
    if (!usb_serial_jtag_is_driver_installed()) {
        usb_serial_jtag_driver_config_t usb_cfg = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
        usb_cfg.rx_buffer_size = 256;
        usb_cfg.tx_buffer_size = 4096;
        ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb_cfg));
    }
    usb_serial_jtag_vfs_use_driver();
#endif

    if (!mpu_bus_init() || !mpu_init(MPU_T13) || !mpu_init(MPU_HEAD)) {
        fputs("@E mpu init\n", stdout);
        fflush(stdout);
        for (;;) {
            vTaskDelay(pdMS_TO_TICKS(1000));
        }
    }
    hap_replay_init(&s_rep);
    fputs("@R HAP1 capture fs=50\n", stdout);
    fflush(stdout);

    uint64_t last_us = (uint64_t)esp_timer_get_time();
    uint32_t seq = 0;
    int err_streak = 0;
    static char out[640];
    for (;;) {
        uint64_t now = (uint64_t)esp_timer_get_time();
        if (now - last_us < HAP_SAMPLE_US) {
            vTaskDelay(pdMS_TO_TICKS(1));
            continue;
        }
        if (now - last_us > HAP_SAMPLE_US * 2u) {
            last_us = now;
        } else {
            last_us += HAP_SAMPLE_US;
        }

        mpu_raw_t d1, d2;
        bool ok1 = mpu_read(MPU_T13, &d1);
        bool ok2 = mpu_read(MPU_HEAD, &d2);
        if (!ok1 || !ok2) {
            if (++err_streak >= HAP_MAX_ERR_STREAK) {
                (void)mpu_init(MPU_T13);
                (void)mpu_init(MPU_HEAD);
                err_streak = 0;
            }
            continue;
        }
        err_streak = 0;

        hap_sample_t x;
        x.ts_us = (uint32_t)now;
        x.a1[0] = QA(d1.ax * HAP_ACCEL_SCALE);
        x.a1[1] = QA(d1.ay * HAP_ACCEL_SCALE);
        x.a1[2] = QA(d1.az * HAP_ACCEL_SCALE);
        x.g1[0] = QG(d1.gx * HAP_GYRO_SCALE);
        x.g1[1] = QG(d1.gy * HAP_GYRO_SCALE);
        x.g1[2] = QG(d1.gz * HAP_GYRO_SCALE);
        x.a2[0] = QA(d2.ax * HAP_ACCEL_SCALE);
        x.a2[1] = QA(d2.ay * HAP_ACCEL_SCALE);
        x.a2[2] = QA(d2.az * HAP_ACCEL_SCALE);
        x.g2[0] = QG(d2.gx * HAP_GYRO_SCALE);
        x.g2[1] = QG(d2.gy * HAP_GYRO_SCALE);
        x.g2[2] = QG(d2.gz * HAP_GYRO_SCALE);
        seq++;

        size_t n = hap_capture_sample(&s_rep, seq, now, &x, out, sizeof(out));
        if (n > 0) {
            fwrite(out, 1, n, stdout);
            fflush(stdout);
        }
    }
}

#else
void hap_app_capture(void)
{
}
#endif
