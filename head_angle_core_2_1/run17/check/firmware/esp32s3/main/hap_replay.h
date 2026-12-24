/* hap_replay.h - phần KHÔNG phụ thuộc ESP-IDF của firmware: giao thức replay và định dạng dòng dữ liệu.
 * Biên dịch được cả trên máy tính (host/fake_device.c) lẫn trên ESP32-S3, nên kiểm thử trên máy tính
 * cũng kiểm đúng mã sẽ chạy trên chip (trừ phần đọc cảm biến và cổng nối tiếp).
 *
 * GIAO THỨC DÒNG (ASCII, mỗi dòng kết thúc '\\n'):
 *   PC -> thiết bị : "#HELLO"            -> "@R HAP1 fs=50 calib=150"
 *                    "#RESET"            -> "@A reset"          (đặt lại luồng, bắt đầu từ hiệu chuẩn)
 *                    một dòng RAW CSV    -> trả đúng MỘT dòng:
 *                         "@A <n>"            n = số dòng đã nhận (đang thu mẫu hiệu chuẩn)
 *                         "@C rounds=..."     báo cáo hiệu chuẩn (trả ở dòng hiệu chuẩn cuối, sau khi warm-up xong)
 *                         "@D <OUT CSV row>"  một dòng kết quả cùng định dạng golden.replay
 *                         "@E <lý do>"        dòng lỗi (không đọc được)
 * Tiền tố '@' để PC bỏ qua các dòng log khởi động của ESP-IDF.
 *
 * CHẾ ĐỘ CAPTURE (cảm biến thật): mỗi mẫu in tối đa hai dòng:
 *   "@S <RAW CSV row>"                    mẫu thô đúng như lõi nhận (để golden phát lại)
 *   "@C ..." hoặc "@D ..."                như trên
 */
#ifndef HAP_REPLAY_H
#define HAP_REPLAY_H

#include <stddef.h>
#include <stdint.h>
#include "hap_stream.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    hap_stream_t stream;     /* ~8 KB */
    hap_config_t cfg;
    uint32_t     lines;      /* số dòng dữ liệu đã nhận từ lúc reset (idx của dòng kế tiếp) */
} hap_replay_t;

void hap_replay_init(hap_replay_t *r);

/* Xử lý một dòng PC gửi (không có '\\n'). Ghi câu trả lời (kết thúc '\\n') vào out.
 * Trả số byte đã ghi, hoặc 0 nếu không có câu trả lời (dòng trống). */
size_t hap_replay_line(hap_replay_t *r, const char *line, char *out, size_t cap);

/* Chế độ capture: nhận một mẫu (đã đổi đơn vị), ghi 1 hoặc 2 dòng ("@S ...", rồi "@C ..." hoặc "@D ...") vào out. */
size_t hap_capture_sample(hap_replay_t *r, uint32_t seq, uint64_t ts_us, const hap_sample_t *x, char *out, size_t cap);

/* Định dạng (dùng chung để chắc chắn khớp c/host_test/replay.c và golden.replay) */
size_t hap_fmt_out_row(char *out, size_t cap, uint32_t idx, uint32_t ts_us, const hap_output_t *o);   /* không có '\\n' ở cuối */
size_t hap_fmt_raw_row(char *out, size_t cap, uint32_t seq, uint64_t ts_us, const hap_sample_t *x);   /* không có '\\n' ở cuối */
size_t hap_fmt_calib(char *out, size_t cap, const hap_calib_report_t *rep);
/* Đọc một dòng RAW CSV "seq,ts_us,a1x..g2z". Trả 0 nếu đọc được, -1 nếu lỗi. */
int hap_parse_raw_row(const char *line, uint32_t *seq, uint32_t *ts_us, hap_sample_t *x);

#ifdef __cplusplus
}
#endif
#endif
