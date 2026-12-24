#include "mpu6050.h"
#include "board_config.h"
#include "driver/i2c_master.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define REG_PWR_MGMT_1 0x6B
#define REG_SMPLRT_DIV 0x19
#define REG_CONFIG     0x1A
#define REG_GYRO_CFG   0x1B
#define REG_ACCEL_CFG  0x1C
#define REG_ACCEL_CFG2 0x1D
#define REG_ACCEL_XOUT 0x3B
#define REG_WHO_AM_I   0x75
#define REG_USER_CTRL  0x6A
#define REG_FIFO_EN    0x23

static i2c_master_bus_handle_t s_bus = NULL;
static i2c_master_dev_handle_t s_dev[2] = { NULL, NULL };
static const uint8_t s_addr[2] = { HAP_ADDR_T13, HAP_ADDR_HEAD };

bool mpu_bus_init(void)
{
    if (s_bus != NULL) {
        return true;
    }
    i2c_master_bus_config_t cfg = {
        .i2c_port = HAP_I2C_PORT,
        .sda_io_num = CONFIG_HAP_I2C_SDA,
        .scl_io_num = CONFIG_HAP_I2C_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    if (i2c_new_master_bus(&cfg, &s_bus) != ESP_OK) {
        s_bus = NULL;
        return false;
    }
    for (int i = 0; i < 2; i++) {
        i2c_device_config_t dc = {
            .dev_addr_length = I2C_ADDR_BIT_LEN_7,
            .device_address = s_addr[i],
            .scl_speed_hz = HAP_I2C_FREQ_HZ,
        };
        if (i2c_master_bus_add_device(s_bus, &dc, &s_dev[i]) != ESP_OK) {
            for (int j = 0; j < i; j++) {
                (void)i2c_master_bus_rm_device(s_dev[j]);
                s_dev[j] = NULL;
            }
            (void)i2c_del_master_bus(s_bus);
            s_bus = NULL;
            return false;
        }
    }
    vTaskDelay(pdMS_TO_TICKS(250));            /* delay(250) trong setup() của .ino */
    return true;
}

static bool write_reg(mpu_id_t id, uint8_t reg, uint8_t val)
{
    uint8_t b[2] = { reg, val };
    return i2c_master_transmit(s_dev[id], b, 2, HAP_I2C_TIMEOUT_MS) == ESP_OK;
}

bool mpu_init(mpu_id_t id)
{
    if (!write_reg(id, REG_PWR_MGMT_1, 0x80)) {
        return false;                          /* reset thiết bị */
    }
    vTaskDelay(pdMS_TO_TICKS(150));
    if (!write_reg(id, REG_PWR_MGMT_1, 0x01)) {
        return false;                          /* đánh thức, nguồn xung PLL trục X */
    }
    vTaskDelay(pdMS_TO_TICKS(50));
    if (!write_reg(id, REG_SMPLRT_DIV, 0x09)) {
        return false;                          /* 1 kHz / (1 + 9) = 100 Hz nội bộ khi bật DLPF */
    }
    if (!write_reg(id, REG_CONFIG, 0x04)) {
        return false;                          /* DLPF_CFG = 4, khoảng 20 Hz */
    }
    if (!write_reg(id, REG_GYRO_CFG, 0x00)) {
        return false;                          /* ±250 °/s */
    }
    if (!write_reg(id, REG_ACCEL_CFG, 0x00)) {
        return false;                          /* ±2 g */
    }
    (void)write_reg(id, REG_ACCEL_CFG2, 0x04); /* hỗ trợ thêm DLPF gia tốc trên MPU6500/clone */
    if (!write_reg(id, REG_USER_CTRL, 0x00)) {
        return false;
    }
    if (!write_reg(id, REG_FIFO_EN, 0x00)) {
        return false;
    }
    uint8_t reg = REG_WHO_AM_I, who = 0;       /* .ino chỉ kiểm tra có đọc được, không so giá trị */
    return i2c_master_transmit_receive(s_dev[id], &reg, 1, &who, 1, HAP_I2C_TIMEOUT_MS) == ESP_OK;
}

bool mpu_read(mpu_id_t id, mpu_raw_t *d)
{
    uint8_t reg = REG_ACCEL_XOUT, b[14];
    if (i2c_master_transmit_receive(s_dev[id], &reg, 1, b, sizeof(b), HAP_I2C_TIMEOUT_MS) != ESP_OK) {
        return false;
    }
    d->ax   = (int16_t)((b[0]  << 8) | b[1]);
    d->ay   = (int16_t)((b[2]  << 8) | b[3]);
    d->az   = (int16_t)((b[4]  << 8) | b[5]);
    d->temp = (int16_t)((b[6]  << 8) | b[7]);
    d->gx   = (int16_t)((b[8]  << 8) | b[9]);
    d->gy   = (int16_t)((b[10] << 8) | b[11]);
    d->gz   = (int16_t)((b[12] << 8) | b[13]);
    return true;
}
