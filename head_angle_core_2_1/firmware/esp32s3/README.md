# Firmware ESP32-S3 (ESP-IDF) cho lõi head_angle_core

**Chưa biên dịch bằng ESP-IDF và chưa chạy trên chip** (môi trường tạo gói không có toolchain ESP-IDF). Đã kiểm thử trên máy tính: `main/hap_replay.c` (giao thức, định dạng dòng, máy trạng thái) cùng lõi C, thông qua `host/fake_device.c` và `tests/test_serial_replay.py`. Chưa kiểm thử: `mpu6050.c`, `app_replay.c`, `app_capture.c`, các tệp CMake/Kconfig.
**Chưa có BLE.** Giai đoạn 1 dùng thư viện BLE của Arduino; việc chuyển sang ESP-IDF (NimBLE) chưa làm. Dữ liệu ra qua cổng console.

## Hai chế độ (chọn bằng `idf.py menuconfig` > "HAP firmware")
| Chế độ | Làm gì | Dùng để |
|---|---|---|
| Replay | Nhận RAW CSV từ PC qua UART, chạy lõi, trả từng dòng kết quả | So khớp số học firmware với golden (bước FW1 đến FW3) |
| Capture | Đọc 2 MPU6050 thật 50 Hz, chạy lõi, in dòng `@S` (mẫu thô), `@C`, `@D` | Thu dữ liệu thật và kiểm firmware trên chính dữ liệu đó |

## Biên dịch và nạp
    . $IDF_PATH/export.sh                 # ESP-IDF v5.2 trở lên (dùng driver/i2c_master.h)
    cd firmware/esp32s3
    idf.py set-target esp32s3
    idf.py menuconfig                      # chọn chế độ; kiểm tra chân SDA/SCL (mặc định 4/5 là của bản ESP32-C3)
    idf.py build flash

Lõi C được nạp từ `../../c/components` (không sao chép). Baud console mặc định 921600 (tệp `sdkconfig.defaults`); PC phải dùng cùng baud.
Trên board có hai cổng USB, dùng cổng nối với UART0 (cầu USB-UART). Nếu dùng cổng USB native thì console là USB-Serial-JTAG, khi đó đổi `HAP_UART_NUM`/chân bằng menuconfig hoặc dùng một UART riêng.

## So khớp firmware với golden (chế độ Replay)
    python3 tools/serial_replay.py vectors/synthetic_20s_in.csv firmware.csv --port /dev/ttyUSB0 --baud 921600 --check
Mã thoát 0 = đạt (lệch <= 0,05 độ), 1 = không đạt, 2 = lỗi giao tiếp. Thử không cần chip: thay `--port ...` bằng `--cmd firmware/esp32s3/host/fake_device`.

## Thu dữ liệu thật rồi kiểm (chế độ Capture)
    python3 tools/serial_capture.py raw_dev.csv firmware.csv --port /dev/ttyUSB0 --baud 921600 --samples 3000 --check
Chạy script TRƯỚC rồi bấm RESET/EN trên board (golden cần thấy đủ 150 mẫu hiệu chuẩn đầu). Giữ board đứng yên 3 giây đầu.
`raw_dev.csv` là RAW CSV đúng như lõi nhận, dùng được làm vector cho `tools/record_stage1_vectors.py` và test hồi quy.

## Lưu ý quan trọng
- **Làm tròn như Giai đoạn 1** (`HAP_ROUND_LIKE_STAGE1`, mặc định bật): Giai đoạn 1 chỉ gửi gia tốc 4 chữ số và gyro 5 chữ số thập phân qua BLE nên mọi kết quả cũ tính từ số đã làm tròn. Tắt tùy chọn này thì kết quả trên chip lệch Giai đoạn 1 một chút (nhỏ).
- Phép thử Replay kiểm số học, không kiểm thời gian thực, đọc I2C hay tải CPU. Cần đo thêm trên chip: thời gian một bước, vòng warm-up, dòng tiêu thụ.
- Cấu hình MPU6050 (DLPF 0x04, SMPLRT_DIV 9, ±2 g, ±250 °/s, địa chỉ 0x69 thân và 0x68 đầu) chép từ `esp32_dual_mpu6050_ble_fix.ino`; đừng đổi nếu muốn khớp dữ liệu và tham số nhiễu Giai đoạn 1.
