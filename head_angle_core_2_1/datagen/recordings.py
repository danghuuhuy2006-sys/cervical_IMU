"""Đọc đúng một trục tham chiếu cho từng cặp IMU và Kinovea 2D."""
import csv
from pathlib import Path
import unicodedata

import numpy as np
from scipy.signal import butter, sosfiltfilt


AXES = ("pitch", "roll")


def key(name):
    return unicodedata.normalize("NFC", name.strip()).casefold()


def split_rows(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    subjects = {}
    sessions = set()
    for row in rows:
        sid, session = key(row["subject"]), key(row["session"])
        role, axis = row["role"], row["axis"]
        if not sid or role not in ("fit", "test") or axis not in AXES:
            raise ValueError(f"Người, nhóm hoặc trục không hợp lệ: {row}")
        if not session or session in sessions or Path(session).name != session:
            raise ValueError(f"Tên phiên trùng hoặc không hợp lệ: {session}")
        sessions.add(session)
        owner, axes = subjects.setdefault(sid, (role, set()))
        if owner != role:
            raise ValueError(f"Người xuất hiện ở cả hai nhóm: {sid}")
        axes.add(axis)
    if (len(subjects) != 10 or sum(r == "fit" for r, _ in subjects.values()) != 6
            or any(len(axes) != 2 for _, axes in subjects.values())):
        raise ValueError("Cần đúng 6 người fit và 4 người test, mỗi người đủ pitch và roll.")
    return rows


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        delimiter = ";" if ";" in f.readline() else ","
        f.seek(0)
        reader = csv.reader(f, delimiter=delimiter)
        header = [col.strip() for col in next(reader)]
        data = [r for r in reader if r]

    def column(name):
        idx = header.index(name)
        return np.array([float(row[idx].replace(",", ".")) for row in data])

    return header, column


def check_time(t, y):
    if (len(t) < 50 or not np.isfinite(t).all() or not np.isfinite(y).all()
            or np.any(np.diff(t) <= 0) or t[-1] - t[0] < 5):
        raise ValueError("Cần ít nhất 5 s dữ liệu hữu hạn, timestamp tăng liên tục.")


def optical(path, axis):
    header, col = read_csv(path)
    t = col("Time")
    if "angle_deg" in header:
        angle = col("angle_deg")
    else:
        def point(name):
            return col(name + "/X") + 1j * col(name + "/Y")

        if axis == "pitch":
            line = point("AngleToVertical 1/3") - point("AngleToVertical 1/1")
        else:
            origin = point("Angle 1/o")
            arm = point("Angle 1/b") - origin
            other = point("Angle 1/a") - origin
            if np.any(np.abs(other) < 1e-8):
                raise ValueError("Điểm O và A trùng nhau.")
            line = arm * np.conj(other)
        if np.any(np.abs(line) < 1e-8):
            raise ValueError("Không xác định được góc từ các mốc trùng nhau.")
        angle = np.degrees(np.unwrap(np.angle(line)))
    check_time(t, angle)
    hz = 1 / np.median(np.diff(t))
    if hz < 20 or np.max(np.diff(t)) > 0.1:
        raise ValueError("Kiểm tra tốc độ hoặc khoảng trống trong video.")
    # Lọc hai chiều trước khi hạ mẫu, tránh thêm trễ vào nhãn.
    angle = sosfiltfilt(butter(4, 6, fs=hz, output="sos"), angle)
    return t - t[0], angle


def propose_sync(t, measured, video, angle):
    """Chỉ để khảo sát. Tìm độ trễ cố định, không co giãn đồng hồ theo chuyển động."""
    best = (-1, 0, 1)
    for offset in np.arange(-10, 10.01, 0.02):
        take = (t >= offset) & (t <= offset + video[-1])
        if take.sum() < max(150, 0.7 * min(len(t), video[-1] * 50)):
            continue
        x = measured[take]
        y = np.interp(t[take] - offset, video, angle)
        x, y = x - x.mean(), y - y.mean()
        corr = (x @ y) / max(np.linalg.norm(x) * np.linalg.norm(y), 1e-12)
        if abs(corr) > best[0]:
            best = (abs(corr), round(float(offset), 4), 1 if corr >= 0 else -1)
    return best[1:]


def align(imu_path, optical_path, row, preview):
    axis = row["axis"]
    _, col = read_csv(imu_path)
    t, measured = col("timestamp_s"), col(f"rel_{axis}_deg")
    check_time(t, measured)
    t -= t[0]
    if abs(np.median(np.diff(t)) - 0.02) > 0.002:
        raise ValueError("IMU cần luồng 50 Hz.")
    video, angle = optical(optical_path, axis)
    if row["verified"] == "1":
        offset, sign, zero = (float(row[k]) for k in ("offset_s", "sign", "zero_deg"))
        if sign not in (-1, 1) or not np.isfinite([offset, zero]).all():
            raise ValueError("Cần offset_s và zero_deg hữu hạn, sign bằng ±1.")
    elif preview:
        offset, sign = propose_sync(t, measured, video, angle)
        zero = float(np.median(angle[video <= 0.5]))
    else:
        raise ValueError("Chưa xác nhận mốc đồng bộ, chiều và tư thế trung tính.")
    video += offset
    # Trừ timestamp tuyệt đối có thể làm lệch mốc trùng nhau vài phần nghìn tỷ giây.
    take = (t >= video[0] - 1e-8) & (t <= video[-1] + 1e-8)
    if take.sum() < 200:
        raise ValueError("Phần giao IMU và video dưới 200 mẫu.")
    t, measured = t[take], measured[take]
    ref = sign * (angle - zero)
    truth = np.interp(t, video, ref)
    speed = np.interp(t, video, np.gradient(ref, video))
    if min(np.std(truth), np.std(measured)) < 1:
        raise ValueError("Phiên không đủ biến thiên góc.")
    corr = float(np.corrcoef(truth, measured)[0, 1])
    info = dict(offset_s=offset, sign=sign, zero_deg=zero, corr=corr, samples=len(t),
                max_gap_s=float(np.diff(t).max()), mae_deg=float(np.mean(abs(truth - measured))))
    return info, (t - t[0], truth, speed, measured, video - t[0], ref)
