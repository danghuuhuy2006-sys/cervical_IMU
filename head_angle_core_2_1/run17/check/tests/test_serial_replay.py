"""Kiểm thử đường truyền firmware <-> PC bằng THIẾT BỊ GIẢ trên máy tính (dùng đúng main/hap_replay.c và lõi C):
giao thức replay, handshake khi có log khởi động, so khớp đạt/fail theo ngưỡng 0,05, lỗi giao tiếp, và chế độ capture.
KHÔNG kiểm phần chỉ chạy trên chip: mpu6050.c, app_replay.c (UART), app_capture.c (vòng lấy mẫu).
    python3 tests/test_serial_replay.py
"""
import glob, os, shutil, subprocess, sys, tempfile
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = ".exe" if os.name == "nt" else ""
FW = f"{ROOT}/firmware/esp32s3/host/fake_device{EXE}"
REPLAY = f"{ROOT}/c/host_test/replay{EXE}"
IN = f"{ROOT}/vectors/synthetic_20s_in.csv"
SR = [sys.executable, f"{ROOT}/tools/serial_replay.py"]
SC = [sys.executable, f"{ROOT}/tools/serial_capture.py"]
if shutil.which("make"):
    subprocess.check_call(["make", "-C", f"{ROOT}/firmware/esp32s3/host", "-s"])
    subprocess.check_call(["make", "-C", f"{ROOT}/c/host_test", "-s", "replay"])
else:
    core = f"{ROOT}/c/components/head_angle_core"
    csrcs = glob.glob(f"{core}/src/*.c")
    subprocess.check_call(["gcc", "-std=c99", "-O2", "-ffp-contract=off", "-Wall", "-Wextra",
                           f"-I{core}/include", f"-I{ROOT}/firmware/esp32s3/main", "-o", FW,
                           f"{ROOT}/firmware/esp32s3/host/fake_device.c",
                           f"{ROOT}/firmware/esp32s3/main/hap_replay.c", *csrcs, "-lm"])
    subprocess.check_call(["gcc", "-std=c99", "-O2", "-ffp-contract=off", "-Wall", "-Wextra",
                           f"-I{core}/include", "-o", REPLAY, f"{ROOT}/c/host_test/replay.c", *csrcs, "-lm"])
tmp = tempfile.mkdtemp()
checks = []


def check(name, cond, info=""):
    checks.append(bool(cond)); print(("ok:   " if cond else "FAIL: ") + name + (f"   [{info}]" if info else ""))


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


# 1) replay qua tiến trình thiết bị giả: đạt, và đầu ra GIỐNG HỆT từng byte với c/host_test/replay
out = f"{tmp}/fw.csv"
r = run(SR + [IN, out, "--cmd", FW, "--check"])
check("replay + --check: mã thoát 0 (đạt ngưỡng 0,05)", r.returncode == 0, r.stdout.strip().splitlines()[0] if r.stdout.strip() else r.stderr[-200:])
subprocess.check_call([REPLAY, IN, f"{tmp}/c.csv"])
check("OUT CSV qua giao thức giống hệt từng byte với c/host_test/replay", open(out).read() == open(f"{tmp}/c.csv").read())

# 2) log khởi động lẫn vào luồng không làm hỏng handshake
r = run(SR + [IN, f"{tmp}/fw2.csv", "--cmd", FW + " --boot-noise", "--check"])
check("handshake vẫn đúng khi thiết bị in log khởi động trước", r.returncode == 0)

# 3) ngưỡng so khớp: 0,04 đạt, 0,06 fail
r = run(SR + [IN, f"{tmp}/fw3.csv", "--cmd", FW + " --offset 0.04", "--check"])
check("firmware lệch 0,04 độ -> đạt (mã thoát 0)", r.returncode == 0)
r = run(SR + [IN, f"{tmp}/fw4.csv", "--cmd", FW + " --offset 0.06", "--check"])
check("firmware lệch 0,06 độ -> FAIL (mã thoát 1)", r.returncode == 1, "KHÔNG ĐẠT" if "KHÔNG ĐẠT" in r.stdout else r.stdout[:80])

# 4) lỗi giao tiếp: thiết bị im lặng, thiếu mẫu hiệu chuẩn, dòng hỏng
r = run(SR + [IN, f"{tmp}/x.csv", "--cmd", FW + " --silent", "--hello-tries", "2"])
check("thiết bị im lặng -> mã thoát 2 (lỗi giao tiếp)", r.returncode == 2 and "HELLO" in r.stderr)
lines = open(IN).read().splitlines()
open(f"{tmp}/short.csv", "w").write("\n".join(lines[:101]) + "\n")
r = run(SR + [f"{tmp}/short.csv", f"{tmp}/y.csv", "--cmd", FW])
check("chưa đủ 150 mẫu hiệu chuẩn -> mã thoát 2", r.returncode == 2 and "150" in r.stderr)
bad = lines[:]; bad[200] = "abc,def"
open(f"{tmp}/bad.csv", "w").write("\n".join(bad) + "\n")
r = run(SR + [f"{tmp}/bad.csv", f"{tmp}/z.csv", "--cmd", FW])
check("dòng dữ liệu hỏng -> thiết bị báo @E, mã thoát 2", r.returncode == 2 and "dòng dữ liệu" in r.stderr)

# 5) chế độ capture: thu raw + kết quả, golden phát lại raw đã thu phải khớp
rawc, fwc = f"{tmp}/raw_cap.csv", f"{tmp}/fw_cap.csv"
r = run(SC + [rawc, fwc, "--cmd", f"{FW} --capture {IN}", "--samples", "100000", "--check"])
check("capture + --check: mã thoát 0", r.returncode == 0, r.stdout.strip().splitlines()[0] if r.stdout.strip() else r.stderr[-200:])
a = np.loadtxt(IN, delimiter=",", skiprows=1); b = np.loadtxt(rawc, delimiter=",", skiprows=1)
check("RAW CSV thu về trùng đầu vào (cả số dòng và giá trị)", a.shape == b.shape and np.array_equal(a, b))
check("kết quả capture giống hệt kết quả replay", open(fwc).read() == open(f"{tmp}/c.csv").read())
r = run(SC + [rawc, fwc, "--cmd", f'"{FW}" --silent', "--banner-timeout", "2"])
check("không thấy banner capture -> mã thoát 2 (nhắc reset board)", r.returncode == 2 and "Reset" in r.stderr)

print("TẤT CẢ ĐẠT" if all(checks) else "CÓ LỖI"); sys.exit(0 if all(checks) else 1)
