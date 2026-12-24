/* fake_device.c - thiết bị GIẢ chạy trên máy tính, dùng đúng mã main/hap_replay.c và lõi C của ESP32-S3.
 * Dùng để kiểm thử tools/serial_replay.py và tools/serial_capture.py khi chưa có chip.
 *
 *   ./fake_device                       chế độ replay: đọc dòng từ stdin, trả lời trên stdout
 *   ./fake_device --capture raw.csv     chế độ capture: coi từng dòng raw.csv là một mẫu cảm biến, in "@S/@C/@D"
 *   --offset X     cộng X độ vào pitch_raw của mọi dòng "@D" (để thử đường fail của so khớp)
 *   --boot-noise   in vài dòng log giả trước khi sẵn sàng (giống log khởi động của ESP-IDF)
 *   --silent       không bao giờ trả lời (để thử timeout)
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hap_replay.h"

static double g_offset = 0.0;

static void emit(const char *buf)
{
    if (g_offset != 0.0 && strncmp(buf, "@D ", 3) == 0) {
        char tmp[512];
        strncpy(tmp, buf, sizeof tmp - 1); tmp[sizeof tmp - 1] = '\0';
        char *p = tmp + 3;
        for (int c = 0; c < 2; c++) { p = strchr(p, ','); if (!p) { break; } p++; }   /* p -> đầu trường thứ 3 (pitch_raw) */
        if (p) {
            char *e; double v = strtod(p, &e);
            char head[512]; size_t hl = (size_t)(p - tmp);
            memcpy(head, tmp, hl); head[hl] = '\0';
            printf("%s%.9g%s", head, v + g_offset, e);
            fflush(stdout);
            return;
        }
    }
    fputs(buf, stdout);
    fflush(stdout);
}

static void emit_lines(char *buf)       /* buf có thể chứa 2 dòng */
{
    char *s = buf;
    while (*s) {
        char *nl = strchr(s, '\n');
        if (!nl) { break; }
        char saved = nl[1]; nl[1] = '\0';
        emit(s);
        nl[1] = saved;
        s = nl + 1;
    }
}

int main(int argc, char **argv)
{
    const char *capture = NULL; int noise = 0, silent = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--capture") && i + 1 < argc) { capture = argv[++i]; }
        else if (!strcmp(argv[i], "--offset") && i + 1 < argc) { g_offset = atof(argv[++i]); }
        else if (!strcmp(argv[i], "--boot-noise")) { noise = 1; }
        else if (!strcmp(argv[i], "--silent")) { silent = 1; }
    }
    static hap_replay_t r;
    hap_replay_init(&r);
    if (noise) {
        fputs("ESP-ROM:esp32s3-20210327\nrst:0x1 (POWERON),boot:0x8 (SPI_FAST_FLASH_BOOT)\nI (312) cpu_start: Starting scheduler on PRO CPU.\n", stdout);
        fflush(stdout);
    }
    char buf[1024], line[512];
    if (capture) {
        FILE *f = fopen(capture, "r");
        if (!f) { perror("fopen"); return 2; }
        fputs("@R HAP1 capture fs=50\n", stdout); fflush(stdout);
        if (!fgets(line, sizeof line, f)) { return 2; }                /* bỏ tiêu đề */
        while (fgets(line, sizeof line, f)) {
            uint32_t seq, ts; hap_sample_t x;
            unsigned long long ts64 = 0;
            const char *c1 = strchr(line, ','); if (c1) { ts64 = strtoull(c1 + 1, NULL, 10); }
            if (hap_parse_raw_row(line, &seq, &ts, &x) != 0) { fputs("@E parse\n", stdout); continue; }
            size_t n = hap_capture_sample(&r, seq, ts64, &x, buf, sizeof buf);
            if (n) { emit_lines(buf); }
        }
        fclose(f);
        return 0;
    }
    while (fgets(line, sizeof line, stdin)) {
        size_t L = strlen(line);
        while (L && (line[L - 1] == '\n' || line[L - 1] == '\r')) { line[--L] = '\0'; }
        if (silent) { continue; }
        size_t n = hap_replay_line(&r, line, buf, sizeof buf);
        if (n) { emit_lines(buf); }
    }
    return 0;
}
