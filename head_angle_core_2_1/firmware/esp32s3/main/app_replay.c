/* app_replay.c - chế độ Replay: nhận RAW CSV từ PC qua UART, chạy lõi, trả kết quả. CHƯA chạy thử trên chip. */
#include <string.h>
#include "driver/uart.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "hap_replay.h"
#include "board_config.h"

#ifdef CONFIG_ESP_CONSOLE_UART_BAUDRATE
#define HAP_BAUD CONFIG_ESP_CONSOLE_UART_BAUDRATE
#else
#define HAP_BAUD 921600
#endif

static hap_replay_t s_rep;              /* ~8 KB, đặt ở vùng tĩnh */

void hap_app_replay(void)
{
    esp_log_level_set("*", ESP_LOG_NONE);        /* log chen vào dòng trả lời; PC cũng bỏ qua dòng không có '@' */
    const uart_port_t port = (uart_port_t)CONFIG_HAP_UART_NUM;
    uart_config_t cfg = {
        .baud_rate = HAP_BAUD,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    uart_driver_install(port, 4096, 0, 0, NULL, 0);
    uart_param_config(port, &cfg);
    uart_set_pin(port, CONFIG_HAP_UART_TX, CONFIG_HAP_UART_RX, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE);   /* -1 = giữ mặc định */

    hap_replay_init(&s_rep);
    static const char ready[] = "@R HAP1 fs=50 calib=150\n";
    uart_write_bytes(port, ready, sizeof ready - 1);

    static char line[512], out[512];
    size_t n = 0;
    for (;;) {
        uint8_t c;
        if (uart_read_bytes(port, &c, 1, portMAX_DELAY) != 1) { continue; }
        if (c == '\n') {
            line[n] = '\0';
            size_t w = hap_replay_line(&s_rep, line, out, sizeof out);
            if (w) { uart_write_bytes(port, out, w); }
            n = 0;
        } else if (c != '\r' && n < sizeof line - 1) {
            line[n++] = (char)c;
        }
    }
}
