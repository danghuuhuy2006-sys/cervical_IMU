"""
head_angle_monitor_ble.py (UPGRADED HIGH-PERFORMANCE VERSION)
Đo góc cúi đầu lâm sàng — 2 MPU6050 (T1-T3 + Chỏm đầu)
Đã nâng cấp theo kiến trúc Fast BLE Receiver (Batch Writing + Unblocking Queue)

Các cải tiến kết hợp từ file Fast Receiver:
  - Ghi file CSV theo lô (BATCH_SIZE = 50) tránh nghẽn I/O hệ điều hành
  - Hàng đợi bộ nhớ RAM tốc độ cao (Queue vô hạn hoặc lớn) không cản trở callback BLE
  - Giữ nguyên 100% thuật toán lâm sàng: Adaptive Madgwick, ZUPT, CRC8, LERP GUI smoothing

[FIX HIỆU NĂNG VẼ REAL-TIME — 3 nguyên nhân gây giật đã xác định và sửa]:
  1. blit=True thay vì blit=False → không full-redraw toàn figure mỗi frame,
     chỉ vẽ lại đúng 2 line + status text đã đổi.
  2. Trục X đổi sang thời gian TƯƠNG ĐỐI (mẫu mới nhất luôn ở 0), xlim cố định
     [-PLOT_WINDOW_S, 0] set MỘT LẦN lúc khởi tạo → không set_xlim mỗi frame nữa
     (bắt buộc phải làm để blit=True thật sự hiệu quả).
  3. Ghi CSV chuyển sang thread riêng (_csv_writer_loop): update() chỉ swap
     buffer rồi đẩy vào Queue (rẻ), KHÔNG còn pd.DataFrame()+to_csv() đồng bộ
     trong callback animation → hết giật định kỳ ~1 lần/giây khi flush batch.
  status_text đổi từ fig.text() sang axP.text(transform=axP.transAxes) để
  thuộc đúng 1 Axes, tương thích chuẩn với blit=True (tránh vẽ sai/bóng ma).
"""

import asyncio
import threading
import time
import math
import os
import queue
import signal
import sys

# Force unbuffered stdout — mọi print() flush ngay lập tức
try:
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
except AttributeError:
    import builtins
    _orig = builtins.print
    def _print(*a, **kw):
        kw.setdefault('flush', True)
        _orig(*a, **kw)
    builtins.print = _print

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.animation import FuncAnimation
from collections import deque
from datetime import datetime

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

# ══════════════════════════════════════════════════════════════
# CẤU HÌNH
# ══════════════════════════════════════════════════════════════
BLE_DEVICE_NAME     = "MPU6050_HEAD"

SERVICE_UUID        = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
CHAR_UUID_TX        = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"  # Notify: ESP32 → PC
CHAR_UUID_RX        = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"  # Write:  PC → ESP32

SAMPLE_RATE_HZ  = 50           # Khớp với ESP32 (50Hz)
CALIB_SECONDS   = 3
PLOT_WINDOW_S   = 15
OUTPUT_DIR      = "recordings"
BATCH_SIZE      = 50           # Cải tiến từ Fast: Ghi xuống file sau mỗi 50 gói tin

LERP_ALPHA      = 0.25         # Hệ số làm mượt giao diện (0.0 -> 1.0)

# Ngưỡng lâm sàng (CROM)
CLINICAL_PITCH_MAX =  15.0
CLINICAL_PITCH_MIN = -15.0
CLINICAL_ROLL_MAX  =  10.0
CLINICAL_ROLL_MIN  = -10.0

# Adaptive Madgwick
BETA_MIN      = 0.02
BETA_MAX      = 0.08
ACCEL_THR     = 0.08
ZERO_VEL_THR  = 0.002          # rad/s — ngưỡng coi gyro = 0 để Zero Velocity Update (ZUPT)


# ══════════════════════════════════════════════════════════════
# CRC8 & PARSING
# ══════════════════════════════════════════════════════════════
def crc8(data: str) -> int:
    crc = 0x00
    for b in data.encode("ascii"):
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) if (crc & 0x80) else (crc << 1)
        crc &= 0xFF
    return crc


def validate_and_parse(line: str):
    """
    Parse 1 dòng CSV. Trả về list[float] 16 phần tử nếu hợp lệ, None nếu không.
    Định dạng: [seq, ts_us, ax1..temp2, crc8]
    """
    parts = line.split(",")
    if len(parts) != 17:
        return None
    try:
        payload      = ",".join(parts[:16])
        expected_crc = int(parts[16])
        actual_crc   = crc8(payload)
        if expected_crc != actual_crc:
            return None
        # Đưa seq về cuối cùng để không thay đổi index array của Madgwick pipeline
        return list(map(float, parts[1:16])) + [float(parts[0])]
    except (ValueError, IndexError):
        return None


# ══════════════════════════════════════════════════════════════
# ADAPTIVE MADGWICK
# ══════════════════════════════════════════════════════════════
class AdaptiveMadgwick:
    def __init__(self, freq=100.0, beta_min=BETA_MIN, beta_max=BETA_MAX,
                 accel_thr=ACCEL_THR, zupt_thr=ZERO_VEL_THR):
        self.freq     = freq
        self.bmin     = beta_min
        self.bmax     = beta_max
        self.athr     = accel_thr
        self.zupt_thr = zupt_thr
        self.q        = [1.0, 0.0, 0.0, 0.0]
        self.beta     = beta_max

    def _adapt_beta(self, ax, ay, az):
        dev       = abs(math.sqrt(ax*ax + ay*ay + az*az) - 1.0)
        alpha     = min(dev / self.athr, 1.0)
        self.beta = self.bmin + (1.0 - alpha) * (self.bmax - self.bmin)

    def update(self, gx, gy, gz, ax, ay, az, dt=None):
        if dt is None:
            dt = 1.0 / self.freq
        self._adapt_beta(ax, ay, az)
        beta = self.beta
        q0, q1, q2, q3 = self.q

        gyro_mag = math.sqrt(gx*gx + gy*gy + gz*gz)
        if gyro_mag < self.zupt_thr:
            gx = gy = gz = 0.0

        n = math.sqrt(ax*ax + ay*ay + az*az)
        if n < 1e-6:
            q0 += 0.5 * (-q1*gx - q2*gy - q3*gz) * dt
            q1 += 0.5 * ( q0*gx + q2*gz - q3*gy) * dt
            q2 += 0.5 * ( q0*gy - q1*gz + q3*gx) * dt
            q3 += 0.5 * ( q0*gz + q1*gy - q2*gx) * dt
        else:
            ax /= n; ay /= n; az /= n
            q0q0 = q0*q0; q1q1 = q1*q1; q2q2 = q2*q2; q3q3 = q3*q3
            s0 = 4*q0*q2q2 + 2*q2*ax + 4*q0*q1q1 - 2*q1*ay
            s1 = (4*q1*q3q3 - 2*q3*ax + 4*q0q0*q1 - 2*q0*ay
                  - 4*q1 + 8*q1*q1q1 + 8*q1*q2q2 + 4*q1*az)
            s2 = (4*q0q0*q2 + 2*q0*ax + 4*q2*q3q3 - 2*q3*ay
                  - 4*q2 + 8*q2*q1q1 + 8*q2*q2q2 + 4*q2*az)
            s3 = 4*q1q1*q3 - 2*q1*ax + 4*q2q2*q3 - 2*q2*ay
            sn = math.sqrt(s0*s0 + s1*s1 + s2*s2 + s3*s3)
            if sn > 1e-6:
                s0 /= sn; s1 /= sn; s2 /= sn; s3 /= sn
            q0 += (0.5*(-q1*gx - q2*gy - q3*gz) - beta*s0) * dt
            q1 += (0.5*( q0*gx + q2*gz - q3*gy) - beta*s1) * dt
            q2 += (0.5*( q0*gy - q1*gz + q3*gx) - beta*s2) * dt
            q3 += (0.5*( q0*gz + q1*gy - q2*gx) - beta*s3) * dt

        qn = math.sqrt(q0*q0 + q1*q1 + q2*q2 + q3*q3)
        self.q = [q0/qn, q1/qn, q2/qn, q3/qn]
        return self.q[:]

    def get_q(self):   return self.q[:]
    def reset(self):   self.q = [1.0, 0.0, 0.0, 0.0]


# ══════════════════════════════════════════════════════════════
# QUATERNION UTILITIES
# ══════════════════════════════════════════════════════════════
def q_inv(q):
    return (q[0], -q[1], -q[2], -q[3])

def q_mul(q, r):
    q0,q1,q2,q3 = q; r0,r1,r2,r3 = r
    return (
        q0*r0 - q1*r1 - q2*r2 - q3*r3,
        q0*r1 + q1*r0 + q2*r3 - q3*r2,
        q0*r2 - q1*r3 + q2*r0 + q3*r1,
        q0*r3 + q1*r2 - q2*r1 + q3*r0,
    )

def q_to_euler(q):
    q0,q1,q2,q3 = q
    pitch = math.asin(max(-1.0, min(1.0, 2*(q0*q2 - q3*q1)))) * 180.0/math.pi
    roll  = math.atan2(2*(q0*q1 + q2*q3), 1 - 2*(q1*q1 + q2*q2)) * 180.0/math.pi
    return pitch, roll

def relative_pitch_roll(q_base, q_head):
    q_rel = q_mul(q_inv(q_base), q_head)
    if q_rel[0] < 0:
        q_rel = (-q_rel[0], -q_rel[1], -q_rel[2], -q_rel[3])
    return q_to_euler(q_rel)


# ══════════════════════════════════════════════════════════════
# SENSOR PIPELINE
# ══════════════════════════════════════════════════════════════
class SensorPipeline:
    BIAS_ALPHA = 2e-4

    def __init__(self, freq=100.0):
        self.madgwick   = AdaptiveMadgwick(freq=freq)
        self.gyro_bias  = [0.0, 0.0, 0.0]
        self.last_ts_us = None

    def process(self, gx, gy, gz, ax, ay, az, ts_us: float):
        gx -= self.gyro_bias[0]
        gy -= self.gyro_bias[1]
        gz -= self.gyro_bias[2]

        gyro_mag = math.sqrt(gx*gx + gy*gy + gz*gz)
        if gyro_mag < ZERO_VEL_THR:
            a = self.BIAS_ALPHA
            self.gyro_bias[0] += a * gx
            self.gyro_bias[1] += a * gy
            self.gyro_bias[2] += a * gz

        dt = None
        if self.last_ts_us is not None:
            raw_dt = (ts_us - self.last_ts_us) * 1e-6
            if 0.005 <= raw_dt <= 0.1:
                dt = raw_dt
        self.last_ts_us = ts_us
        return self.madgwick.update(gx, gy, gz, ax, ay, az, dt)

    def get_q(self):   return self.madgwick.get_q()
    def reset(self):
        self.madgwick.reset()
        self.last_ts_us = None


# ══════════════════════════════════════════════════════════════
# FAST BLE READER — Tối ưu nhận Notify và đẩy vào RAM Queue
# ══════════════════════════════════════════════════════════════
class BLEReader:
    def __init__(self, data_queue: queue.Queue):
        self.dq         = data_queue
        self.ready      = threading.Event()
        self.error      = None
        self.dropped    = 0
        self.crc_errors = 0
        self.last_seq   = None
        self.seq_gaps   = 0
        self._running   = False
        self._thread    = None
        self._loop      = None
        self._client    = None
        self._buf       = ""

    def start(self):
        self._running = True
        self._thread  = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=3)

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._ble_main())
        finally:
            self._loop.close()

    async def _scan_device(self) -> str | None:
        print(f"[BLE] Đang scan thiết bị '{BLE_DEVICE_NAME}'...")
        try:
            device = await BleakScanner.find_device_by_name(
                BLE_DEVICE_NAME, timeout=10.0
            )
            if device:
                print(f"[BLE] Tìm thấy: {device.name} @ {device.address}")
                return device.address
            else:
                print(f"[BLE] Không tìm thấy '{BLE_DEVICE_NAME}' trong 10s")
                return None
        except BleakError as e:
            print(f"[BLE] Lỗi scan: {e}")
            return None

    def _notify_handler(self, sender, data: bytearray):
        """Callback siêu nhanh từ BLE stack. Chỉ tách dòng và đẩy vào Queue."""
        self._buf += data.decode("utf-8", "ignore")
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            line = line.strip()
            if not line:
                continue
            if line.startswith(("READY:", "HEADER:")):
                print(f"[ESP32] {line}")
                if line.startswith("READY:"):
                    self.ready.set()
                continue
            if line.startswith(("ERROR:", "WARN:")):
                print(f"[ESP32] {line}")
                continue

            parsed = validate_and_parse(line)
            if parsed is None:
                self.crc_errors += 1
                if self.crc_errors == 1:
                    print(f"[BLE][!] Dòng data đầu tiên bị loại: {line[:100]!r}")
                return

            seq = int(parsed[15])
            if self.last_seq is not None:
                if seq > self.last_seq:
                    gap = seq - self.last_seq - 1
                    if gap > 0:
                        self.seq_gaps += gap
            self.last_seq = seq

            # Không bao giờ chặn thread BLE
            if self.dq.full():
                self.dropped += 1
                try:
                    self.dq.get_nowait()
                except queue.Empty:
                    pass
            try:
                self.dq.put_nowait(parsed)
            except queue.Full:
                self.dropped += 1

    async def _ble_main(self):
        while self._running:
            address = await self._scan_device()
            if address is None:
                if not self.ready.is_set():
                    self.error = f"Không tìm thấy thiết bị BLE '{BLE_DEVICE_NAME}'."
                    self.ready.set()
                    return
                await asyncio.sleep(3)
                continue

            try:
                client = BleakClient(address)
                self._client = client
                await client.connect()
                print(f"[BLE] Đã kết nối tới {address}")

                await client.start_notify(CHAR_UUID_TX, self._notify_handler)
                print("[BLE] Đã đăng ký notify, đang chờ data...", flush=True)

                if not self.ready.is_set():
                    self.ready.set()

                while self._running and client.is_connected:
                    await asyncio.sleep(0.1)

            except BleakError as e:
                print(f"[BLE] Lỗi kết nối: {e}")
                if not self.ready.is_set():
                    self.error = str(e)
                    self.ready.set()
                    return
            finally:
                try:
                    if self._client:
                        await self._client.stop_notify(CHAR_UUID_TX)
                except Exception:
                    pass
                try:
                    if self._client and self._client.is_connected:
                        await self._client.disconnect()
                except Exception:
                    pass
                self._client = None

            if self._running:
                print("[BLE] Thử reconnect sau 2s...")
                await asyncio.sleep(2)


# ══════════════════════════════════════════════════════════════
# CALIBRATION
# ══════════════════════════════════════════════════════════════
def calibrate(p1: SensorPipeline, p2: SensorPipeline,
              dq: queue.Queue, calib_s: float):
    n = int(calib_s * SAMPLE_RATE_HZ)
    print(f"\n{'═'*55}")
    print(f"  CALIBRATION: YÊU CẦU BỆNH NHÂN GIỮ YÊN TRONG {calib_s}s")
    print(f"{'═'*55}")

    samples = []
    for i in range(n):
        while dq.empty():
            time.sleep(0.001)
        samples.append(dq.get())
        bar = int((i+1)/n * 40)
        print(f"\r  [{'█'*bar}{'░'*(40-bar)}] {i+1}/{n}", end="", flush=True)

    print()
    arr = np.array(samples)

    p1.gyro_bias = np.mean(arr[:, 4:7], axis=0)
    p2.gyro_bias = np.mean(arr[:, 10:13], axis=0)

    print(f"\n  Bias T13 : {np.round(p1.gyro_bias, 4)} rad/s")
    print(f"  Bias Head: {np.round(p2.gyro_bias, 4)} rad/s")
    print("  Warmup Madgwick filter...")
    p1.reset(); p2.reset()

    CONVERGE_TOL = 0.0005
    MAX_ROUNDS   = 15
    for rnd in range(MAX_ROUNDS):
        q1_prev = p1.get_q().copy()
        q2_prev = p2.get_q().copy()
        for v in samples:
            p1.process(v[4],v[5],v[6], v[1],v[2],v[3], v[0])
            p2.process(v[10],v[11],v[12], v[7],v[8],v[9], v[0])
        d1 = np.linalg.norm(np.array(p1.get_q()) - np.array(q1_prev))
        d2 = np.linalg.norm(np.array(p2.get_q()) - np.array(q2_prev))
        print(f"    Round {rnd+1:2d}: ΔQ = [{d1:.6f}, {d2:.6f}]", end="")
        if d1 < CONVERGE_TOL and d2 < CONVERGE_TOL:
            print(" ✓ HỘI TỤ"); break
        print()
    else:
        print(f"\n  ⚠ Chưa hội tụ sau {MAX_ROUNDS} vòng.")

    qr1 = p1.get_q()
    qr2 = p2.get_q()
    print(f"{'═'*55}\n")
    return qr1, qr2


# ══════════════════════════════════════════════════════════════
# BATCH WRITING & GRACEFUL SHUTDOWN (Cải tiến từ Fast Receiver)
# ══════════════════════════════════════════════════════════════
_csv_path_ref     = ""
_csv_buffer_rows  = []
_total_saved_rows = 0
_csv_write_queue  = queue.Queue()   # batch chờ ghi, xử lý ở thread riêng — KHÔNG chặn GUI thread

def _init_csv_file(filename):
    """Tạo file và ghi Header trước"""
    header = [
        "real_time", "timestamp_s", "seq",
        "rel_pitch_deg", "rel_roll_deg", "avg_pitch_deg", "avg_roll_deg",
        "accel_x_1", "accel_y_1", "accel_z_1", "gyro_x_1", "gyro_y_1", "gyro_z_1",
        "accel_x_2", "accel_y_2", "accel_z_2", "gyro_x_2", "gyro_y_2", "gyro_z_2",
        "q1w", "q1x", "q1y", "q1z", "q2w", "q2x", "q2y", "q2z",
        "temp1_C", "temp2_C", "madgwick_beta1", "madgwick_beta2"
    ]
    pd.DataFrame(columns=header).to_csv(filename, index=False)

def _csv_writer_loop():
    """
    Chạy trên THREAD RIÊNG, tách hẳn khỏi main/GUI thread.
    Trước đây pd.DataFrame(...)+to_csv() chạy thẳng trong update() của
    FuncAnimation → mỗi khi đủ BATCH_SIZE (~1 lần/giây ở 50Hz) làm animation
    đứng khựng lại chờ ghi đĩa xong. Giờ main thread chỉ đẩy batch (list dict)
    vào Queue — rẻ, không chặn — việc ghi thật sự nằm ở đây.
    """
    while True:
        batch = _csv_write_queue.get()
        try:
            if batch is None:      # sentinel để dừng thread khi thoát chương trình
                break
            df_batch = pd.DataFrame(batch)
            df_batch.to_csv(_csv_path_ref, mode='a', header=False, index=False)
        except Exception as e:
            print(f"[CSV][LỖI] Ghi batch thất bại ({len(batch) if batch else 0} dòng có thể mất): {e}")
        finally:
            _csv_write_queue.task_done()

def _flush_csv_batch(force=False):
    """Gom lô rồi giao cho thread ghi riêng xử lý — không còn chặn animation."""
    global _csv_buffer_rows, _total_saved_rows
    if len(_csv_buffer_rows) >= BATCH_SIZE or (force and _csv_buffer_rows):
        batch = _csv_buffer_rows          # lấy tham chiếu lô hiện tại
        _csv_buffer_rows = []             # rebind sang list mới ngay — an toàn vì
                                           # chỉ main thread đụng vào _csv_buffer_rows
        _total_saved_rows += len(batch)
        _csv_write_queue.put(batch)       # giao cho _csv_writer_loop, không đợi ghi xong

def _shutdown_csv_writer():
    """
    Đẩy nốt phần dư trong buffer, báo dừng thread ghi, và ĐỢI ghi xong hết
    trước khi return. Bắt buộc gọi trước khi thoát chương trình — vì giờ ghi
    là bất đồng bộ, không gọi cái này thì có thể mất batch cuối cùng.
    """
    _flush_csv_batch(force=True)
    _csv_write_queue.put(None)
    _csv_write_queue.join()

def _emergency_save(sig, frame):
    print("\n\n[!] Nhận tín hiệu dừng — đang lưu nốt dữ liệu trong bộ đệm...")
    _shutdown_csv_writer()
    print(f"[*] Đã lưu tổng cộng {_total_saved_rows} mẫu → {_csv_path_ref}")
    sys.exit(0)


# ══════════════════════════════════════════════════════════════
# FULLSCREEN HELPER
# ══════════════════════════════════════════════════════════════
def _set_fullscreen(fig):
    mng     = fig.canvas.manager
    backend = plt.get_backend().lower()
    try:
        if "tk" in backend:
            win = mng.window
            try:
                win.state("zoomed")
            except Exception:
                win.attributes("-zoomed", True)
        elif "qt" in backend:
            mng.window.showMaximized()
        elif "wx" in backend:
            mng.frame.Maximize(True)
        else:
            mng.full_screen_toggle()
    except Exception as e:
        try:
            mng.full_screen_toggle()
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════
def main():
    global _csv_path_ref, _csv_buffer_rows, _total_saved_rows

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    sid      = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = os.path.join(OUTPUT_DIR, f"head_angle_{sid}.csv")
    _csv_path_ref = csv_path
    _init_csv_file(csv_path)

    csv_writer_thread = threading.Thread(target=_csv_writer_loop, daemon=True)
    csv_writer_thread.start()

    signal.signal(signal.SIGINT,  _emergency_save)
    signal.signal(signal.SIGTERM, _emergency_save)

    pipe_t13  = SensorPipeline(freq=SAMPLE_RATE_HZ)
    pipe_head = SensorPipeline(freq=SAMPLE_RATE_HZ)

    # Nâng cấp từ Fast: Đặt Queue lớn hơn để không rớt gói trong RAM
    dq     = queue.Queue(maxsize=1000)
    reader = BLEReader(dq)
    reader.start()

    print("[*] Đang tìm ESP32 qua BLE...", flush=True)
    connected = reader.ready.wait(timeout=20)
    if not connected:
        print("[LỖI] Timeout 20s — không kết nối được BLE.", flush=True)
        reader.stop()
        return

    if reader.error:
        print(f"[LỖI] {reader.error}")
        reader.stop()
        return

    qr1, qr2 = calibrate(pipe_t13, pipe_head, dq, CALIB_SECONDS)

    N   = PLOT_WINDOW_S * SAMPLE_RATE_HZ
    t_b = deque(maxlen=N)
    p_b = deque(maxlen=N)
    r_b = deque(maxlen=N)
    
    ui_pitch = [0.0]  
    ui_roll  = [0.0]

    pitch_sum = [0.0]
    roll_sum  = [0.0]
    n_avg     = [0]

    plt.style.use("dark_background")
    fig, (axP, axR) = plt.subplots(2, 1, figsize=(14, 8), sharex=True)
    fig.patch.set_facecolor("#0d1117")

    _set_fullscreen(fig)

    for ax in (axP, axR):
        ax.set_facecolor("#161b22")

    fig.suptitle(f"GÓC CÚI ĐẦU LÂM SÀNG  ·  {sid}  [BLE FAST]",
                 fontsize=12, fontweight="bold", color="#c9d1d9", y=0.98)

    def mk_axis(ax, ylo, yhi, rlo, rhi, ylabel, zone_color, line_color):
        ax.set_ylabel(ylabel, color="#8b949e", fontsize=9)
        ax.set_ylim(ylo, yhi)
        ax.axhline(0, color="#30363d", lw=1.0, ls="--", zorder=1)
        ax.axhspan(rlo, rhi, alpha=0.06, color=zone_color, zorder=0)
        ln, = ax.plot([], [], color=line_color, lw=1.6, zorder=2)
        ax.tick_params(colors="#8b949e", labelsize=8)
        ax.spines[:].set_color("#30363d")
        ax.grid(True, alpha=0.08, color="#8b949e")
        return ln

    lP = mk_axis(axP, -30, 30, CLINICAL_PITCH_MIN, CLINICAL_PITCH_MAX,
                 "Pitch °\n(+ Flexion)", "#3fb950", "#58a6ff")
    lR = mk_axis(axR, -30, 30, CLINICAL_ROLL_MIN,  CLINICAL_ROLL_MAX,
                 "Roll °\n(+ Phải)", "#d29922", "#ff7b72")
    axR.set_xlabel("Thời gian (s) — tương đối, 0 = mẫu mới nhất", color="#8b949e", fontsize=9)

    # Cố định xlim MỘT LẦN DUY NHẤT. Trục X giờ vẽ theo thời gian tương đối
    # (mẫu mới nhất luôn ở 0, cũ nhất ở -PLOT_WINDOW_S) nên xlim không cần
    # dịch chuyển mỗi frame nữa — đây là điều kiện bắt buộc để blit=True
    # thật sự tiết kiệm (nếu xlim vẫn đổi mỗi frame, tick/gridline vẫn phải
    # vẽ lại toàn bộ dù có bật blit).
    axP.set_xlim(-PLOT_WINDOW_S, 0)
    axR.set_xlim(-PLOT_WINDOW_S, 0)

    # status_text: đổi từ fig.text() (gắn Figure, ngoài mọi Axes) sang
    # axP.text() (gắn hẳn vào 1 Axes). Cơ chế blit của FuncAnimation cache
    # background theo từng ax.bbox — artist thuộc hẳn 1 Axes là cách chuẩn,
    # được matplotlib hỗ trợ đầy đủ để tham gia đúng vào background đó.
    status_text = axP.text(
        0.01, 0.95,
        "Pitch: --°  |  Roll: --°  |  Dropped: 0  |  CRC Err: 0  |  [BLE FAST]",
        transform=axP.transAxes,
        fontsize=9, color="#c9d1d9", fontfamily="monospace",
        verticalalignment="top", horizontalalignment="left",
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#161b22",
                  edgecolor="#30363d", alpha=0.95),
        zorder=5,
    )

    def _refresh_layout():
        try:
            fig.tight_layout(rect=[0, 0.06, 1, 0.96])
        except Exception:
            pass
        fig.canvas.draw_idle()

    def on_key_press(event):
        nonlocal qr1, qr2
        if event.key.lower() == "z":
            qr1 = pipe_t13.get_q()
            qr2 = pipe_head.get_q()
            print("\n[Tare] Góc 0° đã được đặt lại.")
        elif event.key.lower() == "s":
            _flush_csv_batch(force=True)
            print(f"\n[Snapshot] Đã chốt lưu {_total_saved_rows} mẫu → {csv_path}")
        elif event.key.lower() == "f11":
            try:
                fig.canvas.manager.full_screen_toggle()
            except Exception:
                pass
            _refresh_layout()

    fig.canvas.mpl_connect("key_press_event", on_key_press)
    fig.canvas.mpl_connect("resize_event", lambda evt: _refresh_layout())

    def update(_):
        done = 0
        while not dq.empty() and done < 20:
            v = dq.get(); done += 1

            ts_us = v[0]
            ax1, ay1, az1 = v[1], v[2], v[3]
            gx1, gy1, gz1 = v[4], v[5], v[6]
            ax2, ay2, az2 = v[7], v[8], v[9]
            gx2, gy2, gz2 = v[10], v[11], v[12]
            T1, T2        = v[13], v[14]
            seq           = int(v[15])

            q1 = pipe_t13.process(gx1, gy1, gz1, ax1, ay1, az1, ts_us)
            q2 = pipe_head.process(gx2, gy2, gz2, ax2, ay2, az2, ts_us)

            q1_adj = q_mul(q_inv(qr1), q1)
            q2_adj = q_mul(q_inv(qr2), q2)
            
            rp, rr = relative_pitch_roll(q1_adj, q2_adj)
            tn = ts_us * 1e-6
            
            ui_pitch[0] = ui_pitch[0] + LERP_ALPHA * (rp - ui_pitch[0])
            ui_roll[0]  = ui_roll[0]  + LERP_ALPHA * (rr - ui_roll[0])
            
            t_b.append(tn); p_b.append(ui_pitch[0]); r_b.append(ui_roll[0])

            pitch_sum[0] += rp; roll_sum[0] += rr; n_avg[0] += 1
            avg_p = pitch_sum[0] / n_avg[0]
            avg_r = roll_sum[0]  / n_avg[0]

            # Đẩy mẫu dữ liệu vào bộ đệm lô RAM
            _csv_buffer_rows.append({
                "real_time"     : datetime.now().strftime("%H:%M:%S.%f")[:-3],
                "timestamp_s"   : round(tn, 4),
                "seq"           : seq,
                "rel_pitch_deg" : round(rp, 3),
                "rel_roll_deg"  : round(rr, 3),
                "avg_pitch_deg" : round(avg_p, 3),
                "avg_roll_deg"  : round(avg_r, 3),
                "accel_x_1": round(ax1, 5), "accel_y_1": round(ay1, 5), "accel_z_1": round(az1, 5),
                "gyro_x_1" : round(gx1, 5), "gyro_y_1" : round(gy1, 5), "gyro_z_1" : round(gz1, 5),
                "accel_x_2": round(ax2, 5), "accel_y_2": round(ay2, 5), "accel_z_2": round(az2, 5),
                "gyro_x_2": round(gx2, 5), "gyro_y_2": round(gy2, 5), "gyro_z_2": round(gz2, 5),
                "q1w": round(q1[0],5), "q1x": round(q1[1],5),
                "q1y": round(q1[2],5), "q1z": round(q1[3],5),
                "q2w": round(q2[0],5), "q2x": round(q2[1],5),
                "q2y": round(q2[2],5), "q2z": round(q2[3],5),
                "temp1_C"       : round(T1, 2),
                "temp2_C"       : round(T2, 2),
                "madgwick_beta1": round(pipe_t13.madgwick.beta, 4),
                "madgwick_beta2": round(pipe_head.madgwick.beta, 4),
            })
            
            # Đẩy batch cho thread ghi riêng khi đủ BATCH_SIZE (xem _flush_csv_batch
            # và _csv_writer_loop) — thao tác ở đây chỉ là swap list + queue.put(),
            # rẻ, KHÔNG chặn animation chờ ghi đĩa như bản cũ.
            _flush_csv_batch()

        if not t_b:
            return lP, lR

        ta = np.array(t_b); pa = np.array(p_b); ra = np.array(r_b)
        t_rel = ta - ta[-1]     # thời gian tương đối: mẫu mới nhất luôn ở 0
        lP.set_data(t_rel, pa); lR.set_data(t_rel, ra)
        # xlim đã cố định [-PLOT_WINDOW_S, 0] lúc khởi tạo — KHÔNG set lại mỗi
        # frame nữa (trước đây set_xlim() ở đây buộc matplotlib vẽ lại toàn bộ
        # tick/gridline mỗi 50ms dù blit có bật hay không).

        cp = pa[-1]; cr = ra[-1]
        wp = " ⚠" if abs(cp) > abs(CLINICAL_PITCH_MAX) else ""
        wr = " ⚠" if abs(cr) > abs(CLINICAL_ROLL_MAX)  else ""

        status_text.set_text(
            f"Pitch: {cp:+6.1f}°{wp}   |   Roll: {cr:+6.1f}°{wr}"
            f"   |   Dropped: {reader.dropped}   |   CRC Err: {reader.crc_errors}"
            f"   |   Seq Gap: {reader.seq_gaps}"
            f"   |   [BLE FAST + LERP]"
        )
        lP.set_color("#ff7b72" if abs(cp) > abs(CLINICAL_PITCH_MAX) else "#58a6ff")
        lR.set_color("#ff7b72" if abs(cr) > abs(CLINICAL_ROLL_MAX)  else "#e3b341")

        return lP, lR, status_text

    ani = FuncAnimation(fig, update, interval=50, blit=True, cache_frame_data=False)
    print(f"[*] Đang đo qua BLE. Nhấn Z để Tare, S để chốt dữ liệu xuống CSV.")
    print(f"[*] Đóng cửa sổ hoặc Ctrl+C để lưu và thoát.")
    print(f"[*] CSV sẽ lưu tại: {csv_path}\n")

    try:
        plt.tight_layout(rect=[0, 0.06, 1, 0.96])
        plt.show()
    except KeyboardInterrupt:
        pass

    reader.stop()
    _shutdown_csv_writer()
    print(f"[*] Hoàn tất đo đạc. Tổng cộng {_total_saved_rows} mẫu đã ghi vào CSV.")


if __name__ == "__main__":
    main()