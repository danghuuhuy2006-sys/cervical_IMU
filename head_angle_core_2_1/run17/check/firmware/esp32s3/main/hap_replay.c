#include "hap_replay.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void hap_replay_init(hap_replay_t *r)
{
    hap_config_default(&r->cfg);
    hap_stream_init(&r->stream, &r->cfg);
    r->lines = 0u;
}

size_t hap_fmt_out_row(char *out, size_t cap, uint32_t idx, uint32_t ts_us, const hap_output_t *o)
{
    /* đúng định dạng của c/host_test/replay.c và golden/replay.py */
    int n = snprintf(out, cap, "%lu,%lu,%.9g,%.9g,%.9g,%.9g,%.9g,%.9g,%d,%d,%.9g",
                     (unsigned long)idx, (unsigned long)ts_us,
                     (double)o->pitch_raw, (double)o->roll_raw, (double)o->pitch_smooth, (double)o->roll_smooth,
                     (double)o->beta1, (double)o->beta2, o->zupt1 ? 1 : 0, o->zupt2 ? 1 : 0, (double)o->yaw_raw);
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0u;
}

size_t hap_fmt_raw_row(char *out, size_t cap, uint32_t seq, uint64_t ts_us, const hap_sample_t *x)
{
    int n = snprintf(out, cap, "%lu,%llu,%.9g,%.9g,%.9g,%.9g,%.9g,%.9g,%.9g,%.9g,%.9g,%.9g,%.9g,%.9g",
                     (unsigned long)seq, (unsigned long long)ts_us,
                     (double)x->a1[0], (double)x->a1[1], (double)x->a1[2], (double)x->g1[0], (double)x->g1[1], (double)x->g1[2],
                     (double)x->a2[0], (double)x->a2[1], (double)x->a2[2], (double)x->g2[0], (double)x->g2[1], (double)x->g2[2]);
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0u;
}

size_t hap_fmt_calib(char *out, size_t cap, const hap_calib_report_t *r)
{
    int n = snprintf(out, cap, "rounds=%d converged=%d vib=%d bias1=%.9g %.9g %.9g bias2=%.9g %.9g %.9g",
                     r->rounds, r->converged ? 1 : 0, r->vibration_warning ? 1 : 0,
                     (double)r->bias1[0], (double)r->bias1[1], (double)r->bias1[2],
                     (double)r->bias2[0], (double)r->bias2[1], (double)r->bias2[2]);
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0u;
}

int hap_parse_raw_row(const char *line, uint32_t *seq, uint32_t *ts_us, hap_sample_t *x)
{
    char *end;
    const char *p = line;
    double s = strtod(p, &end);
    if (end == p || *end != ',') { return -1; }
    *seq = (uint32_t)s;
    p = end + 1;
    unsigned long long ts = strtoull(p, &end, 10);
    if (end == p || *end != ',') { return -1; }
    *ts_us = (uint32_t)ts;                       /* modulo 2^32, đúng như lõi dùng */
    p = end + 1;
    float *dst[12] = { &x->a1[0], &x->a1[1], &x->a1[2], &x->g1[0], &x->g1[1], &x->g1[2],
                       &x->a2[0], &x->a2[1], &x->a2[2], &x->g2[0], &x->g2[1], &x->g2[2] };
    for (int i = 0; i < 12; i++) {
        *dst[i] = strtof(p, &end);
        if (end == p) { return -1; }
        p = (*end == ',') ? end + 1 : end;
    }
    x->ts_us = *ts_us;
    return 0;
}

/* Xử lý một mẫu bằng luồng của lõi; ghi một dòng trả lời (không có tiền tố) và loại dòng vào *kind ('A','C','D'). */
static size_t process_sample(hap_replay_t *r, uint32_t idx, const hap_sample_t *x, char *out, size_t cap, char *kind)
{
    hap_stream_t *s = &r->stream;
    if (s->state == HAP_STATE_COLLECTING) {
        (void)hap_stream_push_calib(s, x);
        if (s->state == HAP_STATE_WARMUP) {
            while (!hap_stream_warmup_round(s)) { }
            *kind = 'C';
            return hap_fmt_calib(out, cap, hap_stream_report(s));
        }
        *kind = 'A';
        int n = snprintf(out, cap, "%lu", (unsigned long)(idx + 1u));
        return (n > 0 && (size_t)n < cap) ? (size_t)n : 0u;
    }
    hap_output_t o;
    if (!hap_stream_step(s, x, &o)) { *kind = 'E'; return 0u; }
    *kind = 'D';
    return hap_fmt_out_row(out, cap, idx, x->ts_us, &o);
}

static size_t put_line(char *out, size_t cap, char tag, const char *body, size_t blen)
{
    if (cap < blen + 5u) { return 0u; }
    out[0] = '@'; out[1] = tag; out[2] = ' ';
    memcpy(out + 3, body, blen);
    out[3 + blen] = '\n';
    out[4 + blen] = '\0';
    return blen + 4u;
}

size_t hap_replay_line(hap_replay_t *r, const char *line, char *out, size_t cap)
{
    while (*line == ' ' || *line == '\t') { line++; }
    if (*line == '\0') { return 0u; }
    char body[256];
    if (strncmp(line, "#HELLO", 6) == 0) {
        int n = snprintf(body, sizeof body, "HAP1 fs=50 calib=%u", (unsigned)r->cfg.calib_samples);
        return put_line(out, cap, 'R', body, (size_t)n);
    }
    if (strncmp(line, "#RESET", 6) == 0) {
        hap_replay_init(r);
        return put_line(out, cap, 'A', "reset", 5u);
    }
    if (line[0] == '#') { return put_line(out, cap, 'E', "unknown", 7u); }

    uint32_t seq, ts;
    hap_sample_t x;
    if (hap_parse_raw_row(line, &seq, &ts, &x) != 0) { return put_line(out, cap, 'E', "parse", 5u); }
    char kind = 'E';
    size_t n = process_sample(r, r->lines, &x, body, sizeof body, &kind);
    r->lines++;
    if (kind == 'E' || n == 0u) { return put_line(out, cap, 'E', "state", 5u); }
    return put_line(out, cap, kind, body, n);
}

size_t hap_capture_sample(hap_replay_t *r, uint32_t seq, uint64_t ts_us, const hap_sample_t *x, char *out, size_t cap)
{
    char body[256];
    size_t n = hap_fmt_raw_row(body, sizeof body, seq, ts_us, x);
    size_t w = put_line(out, cap, 'S', body, n);
    if (w == 0u) { return 0u; }
    char kind = 'E';
    size_t m = process_sample(r, r->lines, x, body, sizeof body, &kind);
    r->lines++;
    if (kind == 'A') { return w; }                       /* đang hiệu chuẩn: chỉ in dòng thô */
    if (kind == 'E' || m == 0u) { return w; }
    size_t w2 = put_line(out + w, cap - w, kind, body, m);
    return w2 ? w + w2 : w;
}
