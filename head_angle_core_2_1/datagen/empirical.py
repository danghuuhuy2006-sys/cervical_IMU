"""Mô hình sai lệch góc tương đương, ước lượng riêng cho từng trục."""
import numpy as np
from scipy.optimize import least_squares, nnls
from scipy.signal import butter, sosfilt, sosfiltfilt

from .recordings import AXES


def replay(track, axis, profile=None, seed=0):
    """Phát lại quỹ đạo qua IMU lý tưởng hoặc mô phỏng hiệu chỉnh. Không dùng góc IMU thật."""
    from .dataset import sample_subject, simulate_sequence
    from .params import Params

    t, _, _, _, video, ref = track
    p = Params()
    start = p.motion.static_s + 1.0
    seconds = int(np.ceil(t[-1] + start + 1))
    grid = np.arange(seconds * p.fs_sim) / p.fs_sim - start
    angles = np.zeros((len(grid), 2))
    idx = AXES.index(axis)
    # Nối mềm từ đứng yên tới đầu phần giao, kể cả khi video bắt đầu giữa chuyển động.
    ramp = 0.5 - 0.5 * np.cos(np.pi * np.clip(grid + 1, 0, 1))
    angles[:, idx] = np.interp(grid, video, ref) * ramp
    subject = sample_subject(np.random.default_rng(seed), "replay", "mid", p)
    simulated = profile is not None
    seq = simulate_sequence(subject, p, seconds=seconds, seed=seed, sta_on=simulated, noise_on=simulated,
                            mount_on=simulated, reference_track=angles, profile=profile)
    elapsed = (seq["ts_us"] - seq["ts_us"][0]) / 1e6 - start
    valid = seq["valid"]
    delta = np.interp(t, elapsed[valid], seq["delta"][valid, idx])
    return delta, seq["meta"]["n_clipped"]


def features(angle, velocity):
    # Bão hòa tại biên mô phỏng để hạn chế ngoại suy khi vận tốc video có đột biến.
    return np.column_stack((np.clip(angle / 60, -1.2, 1.2), np.clip(velocity / 150, -1.2, 1.2)))


def envelope(x):
    return np.column_stack((np.ones(len(x)), np.abs(x)))


def residual_cutoff(t, residual):
    """Xấp xỉ tần số cắt Butterworth bậc 2 từ thời điểm tự tương quan giảm còn 0,5."""
    r = residual - np.mean(residual)
    for lag in range(1, min(101, len(t) // 2)):
        ok = np.abs(t[lag:] - t[:-lag] - lag / 50) < 0.008
        if ok.sum() < 20:
            break
        left, right = r[:-lag][ok], r[lag:][ok]
        corr = (left @ right) / max(np.linalg.norm(left) * np.linalg.norm(right), 1e-12)
        if corr < 0.5:
            return float(np.clip(0.228 * 50 / lag, 0.15, 5))
    return 0.15


def fit_axis(sessions):
    # Một người có nhiều phiên vẫn chỉ có tổng trọng số bằng một người khác.
    counts = {}
    for sid, t, x, err in sessions:
        counts[sid] = counts.get(sid, 0) + len(t)
    x = np.vstack([s[2] for s in sessions])
    y = np.concatenate([s[3] for s in sessions])
    w = np.sqrt(np.concatenate([np.full(len(t), 1 / counts[sid]) for sid, t, _, _ in sessions]))
    if np.linalg.matrix_rank(x) < 2 or not np.isfinite(y).all():
        raise ValueError("Không đủ biến thiên góc và tốc độ để hiệu chỉnh.")
    # Hồi quy bền vững, không thêm hệ số chặn vì góc đã được đưa về tư thế trung tính.
    def objective(beta):
        e = x @ beta - y
        return w * e * np.sqrt(2 / (1 + np.hypot(1, e / 2)))

    beta = least_squares(objective, np.zeros(2)).x
    residual = y - x @ beta
    # E|N(0,sigma²)| = sigma * sqrt(2/pi). Hệ số không âm theo |góc| và |vận tốc|.
    sigma, _ = nnls(w[:, None] * envelope(x), w * abs(residual) * np.sqrt(np.pi / 2))
    cuts = {}
    for sid, t, xx, err in sessions:
        cuts.setdefault(sid, []).append(residual_cutoff(t, err - xx @ beta))
    return dict(beta_deg=beta.tolist(), sigma_deg=sigma.tolist(),
                feature_limit=np.percentile(abs(x), 99.5, axis=0).tolist(),
                error_limit_deg=float(np.percentile(abs(y), 99.5)),
                fc_hz=float(np.median([np.median(v) for v in cuts.values()])),
                subjects=len(counts), samples=len(y))


def rotation_error(profile, pitch, roll, fs, k0, rng):
    """Góc lệch IMU trừ góc nền lý tưởng. Nhãn AI có dấu ngược, do golden tính lại."""
    phi = np.zeros((len(pitch), 3))
    ramp = np.clip((np.arange(len(pitch)) - k0) / fs, 0, 1)
    for axis, angle, col in (("pitch", pitch, 1), ("roll", roll, 0)):
        model = profile["axes"][axis]
        x = features(angle, np.gradient(angle) * fs)
        limit = np.asarray(model["feature_limit"])
        x = np.clip(x, -limit, limit)
        sos = butter(2, model["fc_hz"], fs=fs, output="sos")
        noise = sosfilt(sos, rng.standard_normal(len(angle)))
        noise = (noise - noise.mean()) / max(noise.std(), 1e-12)
        err = x @ model["beta_deg"] + (envelope(x) @ model["sigma_deg"]) * noise
        # Giới hạn ngoại suy và làm mượt chỗ chuyển động đổi chiều trước khi tính gyro.
        bound = model["error_limit_deg"]
        smooth = sosfiltfilt(butter(2, 6, fs=fs, output="sos"), np.clip(err, -bound, bound))
        phi[:, col] = np.radians(ramp * np.clip(smooth, -bound, bound))
    return phi
