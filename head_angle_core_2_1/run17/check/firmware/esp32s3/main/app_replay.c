/* app_replay.c - chế độ Replay: nhận RAW CSV từ PC qua USB-Serial-JTAG hoặc UART, chạy lõi, trả kết quả. */
#include <string.h>
#include "esp_err.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "hap_replay.h"
#include "board_config.h"

#if defined(CONFIG_HAP_REPLAY_USB_SERIAL_JTAG)
#include "driver/usb_serial_jtag.h"
#else
#include "driver/uart.h"
#endif

#if !defined(CONFIG_HAP_MODE_CAPTURE)

#ifdef CONFIG_ESP_CONSOLE_UART_BAUDRATE
#define HAP_BAUD CONFIG_ESP_CONSOLE_UART_BAUDRATE
#else
#define HAP_BAUD 921600
#endif

static hap_replay_t s_rep;              /* ~8 KB, đặt ở vùng tĩnh */

#if defined(CONFIG_HAP_REPLAY_USB_SERIAL_JTAG)
static void replay_write_all(const char *buf, size_t len)
{
    size_t sent = 0;
    while (sent < len) {
        int w = usb_serial_jtag_write_bytes(buf + sent, len - sent, pdMS_TO_TICKS(200));
        if (w <= 0) {
            break;
        }
        sent += (size_t)w;
    }
}
#endif

void hap_app_replay(void)
{
    esp_log_level_set("*", ESP_LOG_NONE);        /* log chen vào dòng trả lời; PC cũng bỏ qua dòng không có '@' */
    static const char ready[] = "@R HAP1 fs=50 calib=150\n";
    static char line[512];
    static char out[512];
    size_t n = 0;

    hap_replay_init(&s_rep);

#if defined(CONFIG_HAP_REPLAY_USB_SERIAL_JTAG)
    if (!usb_serial_jtag_is_driver_installed()) {
        usb_serial_jtag_driver_config_t usb_cfg = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
        usb_cfg.rx_buffer_size = 4096;
        usb_cfg.tx_buffer_size = 4096;
        ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb_cfg));
    }
    replay_write_all(ready, sizeof(ready) - 1);

    uint8_t rx_buf[64];
    for (;;) {
        int got = usb_serial_jtag_read_bytes(rx_buf, sizeof(rx_buf), portMAX_DELAY);
        if (got <= 0) {
            continue;
        }
        for (int i = 0; i < got; i++) {
            uint8_t c = rx_buf[i];
            if (c == '\n') {
                line[n] = '\0';
                size_t w = hap_replay_line(&s_rep, line, out, sizeof(out));
                if (w > 0) {
                    replay_write_all(out, w);
                }
                n = 0;
            } else if (c != '\r' && n < sizeof(line) - 1) {
                line[n++] = (char)c;
            }
        }
    }
#else
    const uart_port_t port = (uart_port_t)CONFIG_HAP_UART_NUM;
    uart_config_t cfg = {
        .baud_rate = HAP_BAUD,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_ERROR_CHECK(uart_driver_install(port, 4096, 0, 0, NULL, 0));
    ESP_ERROR_CHECK(uart_param_config(port, &cfg));
    ESP_ERROR_CHECK(uart_set_pin(port, CONFIG_HAP_UART_TX, CONFIG_HAP_UART_RX,
                                 UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));

    uart_write_bytes(port, ready, sizeof(ready) - 1);

    for (;;) {
        uint8_t c;
        if (uart_read_bytes(port, &c, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (c == '\n') {
            line[n] = '\0';
            size_t w = hap_replay_line(&s_rep, line, out, sizeof(out));
            if (w > 0) {
                uart_write_bytes(port, out, w);
            }
            n = 0;
        } else if (c != '\r' && n < sizeof(line) - 1) {
            line[n++] = (char)c;
        }
    }
#endif
}

#else
void hap_app_replay(void)
{
}
#endif
