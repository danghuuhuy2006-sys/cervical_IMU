#!/usr/bin/env python3
"""Thu dữ liệu từ firmware ở chế độ Capture (đọc 2 MPU6050 thật): ghi RAW CSV đúng như lõi đã nhận và OUT CSV firmware tính ra.

    python3 tools/serial_capture.py raw_dev.csv firmware.csv --port /dev/ttyUSB0 --baud 921600 --samples 3000 --check

LƯU Ý: phải bắt đầu thu TRƯỚC khi firmware khởi động (chạy script rồi bấm nút EN/RESET trên board),
vì hiệu chuẩn dùng 150 mẫu đầu và golden phải thấy đủ các mẫu đó. Script chỉ ghi sau khi thấy dòng "@R HAP1 capture".
--check: chạy golden trên raw_dev.csv rồi so khớp với firmware.csv (ngưỡng --tol, mặc định 0,05 độ).
Mã thoát: 0 đạt, 1 so khớp không đạt, 2 lỗi thu.
"""
import argparse
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from serial_io import open_io  # noqa: E402

RAW_HEADER = "seq,ts_us,a1x,a1y,a1z,g1x,g1y,g1z,a2x,a2y,a2z,g2x,g2y,g2z"
OUT_HEADER = "idx,ts_us,pitch_raw,roll_raw,pitch_smooth,roll_smooth,beta1,beta2,zupt1,zupt2,yaw_raw"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("raw_out"); ap.add_argument("out")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--port"); g.add_argument("--cmd")
    ap.add_argument("--baud", type=int, default=921600)
    ap.add_argument("--samples", type=int, default=3000, help="dừng sau ngần này mẫu thô")
    ap.add_argument("--seconds", type=float, default=0, help="hoặc dừng sau ngần này giây (0 = không giới hạn)")
    ap.add_argument("--banner-timeout", type=float, default=15.0)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--tol", type=float, default=0.05)
    a = ap.parse_args(argv)
    io = open_io(a.port, a.baud, a.cmd)
    raw, outr, calib = [], [], None
    try:
        t0 = time.monotonic(); started = False
        print("đang chờ firmware khởi động (bấm RESET/EN trên board)...", file=sys.stderr)
        while True:
            now = time.monotonic()
            if not started and now - t0 > a.banner_timeout:
                print("LỖI: không thấy dòng '@R HAP1 capture'. Reset board sau khi chạy script.", file=sys.stderr); return 2
            if started and a.seconds and now - t_start > a.seconds: break
            try:
                l = io.read_line(1.0)
            except EOFError:
                break
            if l is None:
                continue
            if l.startswith("@R HAP1 capture"):
                started = True; t_start = time.monotonic(); raw, outr, calib = [], [], None; continue
            if not started:
                continue
            tag, _, body = l.partition(" ")
            if tag == "@S": raw.append(body)
            elif tag == "@C": calib = body
            elif tag == "@D": outr.append(body)
            if len(raw) >= a.samples: break
    finally:
        io.close()
    if not raw or calib is None:
        print(f"LỖI: thu được {len(raw)} mẫu thô, báo cáo hiệu chuẩn: {'có' if calib else 'không'} (cần >= 150 mẫu)", file=sys.stderr); return 2
    with open(a.raw_out, "w") as f:
        f.write(RAW_HEADER + "\n"); f.writelines(r + "\n" for r in raw)
    with open(a.out, "w") as f:
        f.write("# calib " + calib + "\n" + OUT_HEADER + "\n"); f.writelines(r + "\n" for r in outr)
    print(f"đã ghi {len(raw)} mẫu thô vào {a.raw_out} và {len(outr)} dòng kết quả vào {a.out}", file=sys.stderr)
    if not a.check:
        return 0
    g_out = a.out + ".golden.csv"
    subprocess.check_call([sys.executable, "-m", "golden.replay", a.raw_out, g_out], cwd=ROOT, env=dict(os.environ, HAP_DTYPE="float32"))
    from golden.compare import compare
    rep = compare(g_out, a.out, a.tol)
    print(rep.to_text())
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
