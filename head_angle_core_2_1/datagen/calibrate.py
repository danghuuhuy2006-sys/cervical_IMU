"""Hiệu chỉnh mô phỏng với sáu người và kiểm thử độc lập trên bốn người."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from .dataset import make_dataset, params_hash
from .empirical import features, fit_axis, replay
from .params import Params
from .recordings import AXES, align, key, split_rows

HERE = Path(__file__).resolve().parent
DEFAULT_DATA = HERE.parents[3] / "dataset"


def save_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        writer.writeheader()
        writer.writerows(rows)


def roster(rows):
    return {role: sorted({key(r["subject"]) for r in rows if r["role"] == role}) for role in ("fit", "test")}


def load_sessions(args, rows, fit_hashes=()):
    preview = args.action == "preview"
    role = "test" if args.action == "evaluate" else "fit"
    audit, sessions = [], []
    seen = set(fit_hashes)
    for row in rows:
        if row["role"] != role:
            continue
        name = row["session"]
        report = dict(session=name, subject=row["subject"], axis=row["axis"], status="error")
        audit.append(report)
        try:
            paths = []
            for directory in (args.data / "IMU", args.data):
                matches = [p for p in directory.glob("*.csv") if key(p.stem) == key(name)]
                if len(matches) != 1:
                    raise ValueError(f"Cần đúng một tệp {directory.name}/{name}.csv")
                paths.append(matches[0])
            hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
            if seen.intersection(hashes):
                raise ValueError("Tệp trùng nội dung với phiên đã dùng. Kiểm tra chia nhóm.")
            info, track = align(*paths, row, preview)
            report.update(info)
            if info["corr"] < 0.8 or (preview and row["verified"] != "1" and abs(info["offset_s"]) >= 10):
                raise ValueError("Tương quan thấp hoặc độ trễ chạm biên. Kiểm tra đồng bộ, trục và mốc.")
            report["status"] = "verified" if row["verified"] == "1" else "preview"
            seen.update(hashes)
            sessions.append((row, track))
        except (ValueError, IndexError, StopIteration, OSError) as exc:
            report["error"] = str(exc) or "CSV trống hoặc sai định dạng."
            print(f"{name}: {report['error']}")
    save_csv(args.out / "audit.csv", audit)
    if preview:
        by_name = {r["session"]: r for r in audit if r["status"] == "preview"}
        draft = []
        for row in rows:
            candidate = by_name.get(row["session"])
            if candidate:
                row = dict(row, **{k: candidate[k] for k in ("offset_s", "sign", "zero_deg")})
            draft.append(row)
        save_csv(args.out / "split_draft.csv", draft)
    if len(sessions) != len(audit) and not preview:
        raise ValueError(f"Chưa đủ phiên hợp lệ cho {role}. Xem {args.out / 'audit.csv'}.")
    if not all(any(r["axis"] == axis for r, _ in sessions) for axis in AXES):
        raise ValueError("Cần ít nhất một phiên dùng được cho mỗi trục.")
    return sessions, sorted(seen)


def fit(args, rows):
    sessions, hashes = load_sessions(args, rows)
    groups = {axis: [] for axis in AXES}
    aligned = args.out / "aligned"
    aligned.mkdir()
    for row, track in sessions:
        t, ref, speed, measured, _, _ = track
        axis = row["axis"]
        ideal_delta, _ = replay(track, axis)
        # ideal_delta - delta_real = góc IMU đo - góc do golden lý tưởng ước lượng.
        err = ideal_delta - (ref - measured)
        np.savetxt(aligned / (row["session"] + ".csv"),
                   np.column_stack((t, ref, measured, speed, ref - measured, ideal_delta, err)),
                   fmt="%.7f", delimiter=",", comments="",
                   header="elapsed_s,ref_deg,imu_deg,ref_dps,delta_real_deg,delta_ideal_deg,imu_minus_ideal_deg")
        groups[axis].append((key(row["subject"]), t, features(ref, speed), err))
    profile = dict(mode=args.action, roster=roster(rows), fit_hashes=hashes,
                   fit_sessions=[row["session"] for row, _ in sessions],
                   params_sha256=params_hash(Params()), axes={a: fit_axis(groups[a]) for a in AXES})
    with (args.out / "profile.json").open("w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2, allow_nan=False)
    print(f"{args.action}: {len(sessions)} phiên. Hồ sơ ở {args.out / 'profile.json'}")
    return profile


def generate(args, profile):
    if args.subjects < 1 or args.seq < 1 or args.seconds < 6 or not np.isfinite(args.seconds):
        raise ValueError("Cần số người và số phiên dương, thời lượng ít nhất 6 s.")
    if profile["mode"] == "preview":
        print("CHẠY THỬ. Mốc tự căn và sai lệch góc chưa được xác nhận. Không dùng huấn luyện chính thức.")
    out = args.out / "syn"
    rows = make_dataset(out, n_subjects=args.subjects, seq_per_subject=args.seq, seconds=args.seconds,
                        seed=args.seed, profile=profile, paired_control=args.paired)
    report = []
    for row in rows:
        with np.load(out / row["file"]) as z:
            meta = json.loads(str(z["meta"]))
            delta = z["delta"][z["valid"]]
            report.append(dict(file=row["file"], n_valid=len(delta), n_clipped=meta["n_clipped"],
                               pitch_mae_deg=np.mean(abs(delta[:, 0])), roll_mae_deg=np.mean(abs(delta[:, 1]))))
    save_csv(args.out / "quality.csv", report)
    print(f"{len(rows)} phiên, {sum(r['n_valid'] for r in report)} mẫu hợp lệ tại {out}")
    print(f"Tổng số giá trị IMU bị kẹp biên: {sum(r['n_clipped'] for r in report)}. Xem quality.csv.")


def metrics(delta):
    return dict(bias=float(delta.mean()), mae=float(abs(delta).mean()), rmse=float(np.sqrt(np.mean(delta ** 2))),
                p95=float(np.percentile(abs(delta), 95)))


def evaluate(args, rows, profile):
    if args.repeats < 1:
        raise ValueError("Cần ít nhất một lần phát lại.")
    sessions, _ = load_sessions(args, rows, profile["fit_hashes"])
    report = []
    rng = np.random.default_rng(args.seed)
    for row, track in sessions:
        _, ref, speed, measured, _, _ = track
        real = ref - measured
        trials = [replay(track, row["axis"], profile, int(rng.integers(2**31))) for _ in range(args.repeats)]
        for phase, mask in (("all", np.ones(len(real), bool)), ("positive", speed > 5),
                            ("negative", speed < -5), ("slow", abs(speed) <= 5)):
            if not mask.any():
                continue
            entry = dict(subject=row["subject"], axis=row["axis"], session=row["session"], phase=phase,
                         n=int(mask.sum()), repeats=args.repeats, seed=args.seed,
                         clipped_all_trials=sum(count for _, count in trials))
            observed = metrics(real[mask])
            simulated = metrics(np.concatenate([delta[mask] for delta, _ in trials]))
            for k, value in observed.items():
                entry[f"real_{k}_deg"] = value
                entry[f"sim_{k}_deg"] = simulated[k]
                entry[f"gap_{k}_deg"] = simulated[k] - value
            report.append(entry)
    save_csv(args.out / "comparison.csv", report)
    print(f"Đã đối chiếu {len(sessions)} phiên của 4 người. Xem {args.out / 'comparison.csv'}.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("preview", "fit", "generate", "evaluate"):
        sub = commands.add_parser(action)
        sub.add_argument("--out", required=True, type=Path, help="Thư mục mới hoặc trống")
        sub.add_argument("--split", type=Path, default=HERE / "split_6_4.csv")
        if action != "generate":
            sub.add_argument("--data", type=Path, default=DEFAULT_DATA)
        if action in ("generate", "evaluate"):
            sub.add_argument("--profile", type=Path, required=True)
        if action != "fit":
            sub.add_argument("--seed", type=int, default=42)
        if action in ("generate", "preview"):
            sub.add_argument("--subjects", type=int, default=3 if action == "preview" else 100)
            sub.add_argument("--seq", type=int, default=1 if action == "preview" else 5)
            sub.add_argument("--seconds", type=float, default=30 if action == "preview" else 120)
            sub.add_argument("--paired", action="store_true")
        if action == "evaluate":
            sub.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    try:
        rows = split_rows(args.split)
        if args.out.exists() and any(args.out.iterdir()):
            raise ValueError("Thư mục đầu ra có dữ liệu. Chọn --out khác để không trộn các lần chạy.")
        args.out.mkdir(parents=True, exist_ok=True)
        if args.action in ("fit", "preview"):
            profile = fit(args, rows)
        else:
            profile = json.loads(args.profile.read_text(encoding="utf-8"))
            if (profile["mode"] != "fit" or profile["roster"] != roster(rows)
                    or profile["params_sha256"] != params_hash(Params())
                    or any(profile["axes"][a]["subjects"] != 6 for a in AXES)):
                raise ValueError("Cần hồ sơ fit chính thức, cùng nhóm 6/4 và cùng tham số nền.")
        if args.action in ("preview", "generate"):
            generate(args, profile)
        elif args.action == "evaluate":
            evaluate(args, rows, profile)
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
