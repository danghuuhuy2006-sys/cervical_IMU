#!/usr/bin/env python3
"""Phát lại RAW CSV vào firmware (chế độ replay) qua cổng nối tiếp và ghi đầu ra của firmware thành OUT CSV.

    # firmware thật (ESP32-S3 nạp ở chế độ Replay)
    python3 tools/serial_replay.py vectors/synthetic_20s_in.csv firmware.csv --port /dev/ttyUSB0 --baud 921600 --check
    # thiết bị giả trên máy tính (không cần chip)
    python3 tools/serial_replay.py in.csv firmware.csv --cmd "firmware/esp32s3/host/fake_device" --check

--check: chạy golden (float32) trên cùng RAW CSV rồi so khớp bằng golden.compare với ngưỡng --tol (mặc định 0,05 độ).
Mã thoát: 0 = chạy xong (và đạt nếu có --check); 1 = so khớp KHÔNG đạt; 2 = lỗi giao tiếp.
Giao thức xem firmware/esp32s3/main/hap_replay.h. Dòng không bắt đầu bằng '@' (log khởi động) bị bỏ qua.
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

HEADER = "idx,ts_us,pitch_raw,roll_raw,pitch_smooth,roll_smooth,beta1,beta2,zupt1,zupt2,yaw_raw"


class CommError(Exception):
    pass


def request(io, line, timeout):
    io.write_line(line)
    end = time.monotonic() + timeout
    while True:
        left = end - time.monotonic()
        if left <= 0:
            raise CommError(f"hết giờ chờ trả lời cho: {line[:60]}")
        try:
            l = io.read_line(left)
        except EOFError as e:
            raise CommError(str(e))
        if l is None:
            continue
        if l.startswith("@"):
            return l


def handshake(io, tries, wait):
    for _ in range(tries):
        try:
            r = request(io, "#HELLO", wait)
            if r.startswith("@R HAP1"):
                return r
        except CommError:
            pass
    raise CommError("thiết bị không trả lời #HELLO (đã nạp chế độ Replay chưa? đúng cổng và baud chưa?)")


def run(raw_path, out_path, io, timeout, calib_timeout, hello_tries):
    lines = [l.strip() for l in open(raw_path, encoding="utf-8").read().splitlines()]
    rows = [l for l in lines[1:] if l]
    banner = handshake(io, hello_tries, 1.0)
    print("thiết bị:", banner, file=sys.stderr)
    r = request(io, "#RESET", timeout)
    if not r.startswith("@A"):
        raise CommError("không reset được luồng: " + r)
    calib, out_rows = None, []
    for i, row in enumerate(rows):
        r = request(io, row, calib_timeout if (i == 149) else timeout)
        tag, _, body = r.partition(" ")
        if tag == "@A":
            continue
        if tag == "@C":
            calib = body
        elif tag == "@D":
            out_rows.append(body)
        elif tag == "@E":
            raise CommError(f"thiết bị báo lỗi ở dòng dữ liệu {i}: {body}")
        else:
            raise CommError(f"trả lời lạ ở dòng {i}: {r[:60]}")
        if i % 200 == 0:
            print(f"  {i}/{len(rows)}", file=sys.stderr)
    if calib is None:
        raise CommError(f"chưa nhận báo cáo hiệu chuẩn (cần ít nhất 150 mẫu, có {len(rows)})")
    with open(out_path, "w") as f:
        f.write("# calib " + calib + "\n" + HEADER + "\n")
        for l in out_rows:
            f.write(l + "\n")
    return len(out_rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("raw"); ap.add_argument("out")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--port"); g.add_argument("--cmd")
    ap.add_argument("--baud", type=int, default=921600)
    ap.add_argument("--timeout", type=float, default=5.0, help="giây chờ trả lời cho mỗi dòng")
    ap.add_argument("--calib-timeout", type=float, default=60.0, help="giây chờ dòng hiệu chuẩn cuối (warm-up chạy lâu hơn)")
    ap.add_argument("--hello-tries", type=int, default=10)
    ap.add_argument("--check", action="store_true", help="so khớp với golden sau khi chạy")
    ap.add_argument("--tol", type=float, default=0.05)
    ap.add_argument("--golden-out", help="nơi ghi đầu ra golden (mặc định: <out>.golden.csv)")
    a = ap.parse_args(argv)
    io = open_io(a.port, a.baud, a.cmd)
    try:
        n = run(a.raw, a.out, io, a.timeout, a.calib_timeout, a.hello_tries)
    except CommError as e:
        print("LỖI GIAO TIẾP:", e, file=sys.stderr)
        return 2
    finally:
        io.close()
    print(f"đã ghi {n} dòng kết quả của firmware vào {a.out}", file=sys.stderr)
    if not a.check:
        return 0
    g = a.golden_out or a.out + ".golden.csv"
    subprocess.check_call([sys.executable, "-m", "golden.replay", a.raw, g], cwd=ROOT, env=dict(os.environ, HAP_DTYPE="float32"))
    from golden.compare import compare
    rep = compare(g, a.out, a.tol)
    print(rep.to_text())
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
