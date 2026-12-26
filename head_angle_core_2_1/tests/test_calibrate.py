"""Chạy trực tiếp bằng python tests/test_calibrate.py. Không dùng bản ghi người thật."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datagen.calibrate import main, save_csv
from datagen.empirical import features, fit_axis, rotation_error
from datagen.recordings import AXES, align, optical, split_rows


class CalibrationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        (self.base / "IMU").mkdir()
        self.split = self.base / "people.csv"
        self.rows = []
        for i in range(10):
            for axis in AXES:
                self.rows.append(dict(subject=f"P{i}", role="fit" if i < 6 else "test",
                                      session=f"P{i}_{axis}", axis=axis, offset_s=0.2,
                                      sign=1, zero_deg=3, verified="1"))
        save_csv(self.split, self.rows)

    def record(self, row):
        name, axis = row["session"] + ".csv", row["axis"]
        amp = 12 + self.rows.index(row)
        t = np.arange(0, 10, 0.02)
        video = np.arange(0, 10, 1 / 60)
        w = 2 * np.pi * 0.4
        ref = amp * np.sin(w * (t - 0.2))
        z = 1.05 * ref - 0.03 * amp * w * np.cos(w * (t - 0.2))
        np.savetxt(self.base / "IMU" / name, np.c_[t + 300, z], delimiter=",",
                   comments="", header=f"timestamp_s,rel_{axis}_deg")
        np.savetxt(self.base / name, np.c_[video - 2, 3 + amp * np.sin(w * video)], delimiter=",",
                   comments="", header="Time,angle_deg")

    def command(self, action, folder, *options):
        args = [action, "--split", str(self.split), "--out", str(self.base / folder)]
        if action != "generate":
            args.extend(["--data", str(self.base)])
        with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            main(args + list(options))

    def test_split_and_missing(self):
        with self.assertRaises(SystemExit):
            self.command("fit", "missing")
        self.assertFalse((self.base / "missing/profile.json").exists())
        self.rows[-1]["subject"] = "p0"
        save_csv(self.split, self.rows)
        with self.assertRaises(ValueError):
            split_rows(self.split)

    def test_alignment_and_verification(self):
        row = self.rows[0]
        self.record(row)
        paths = self.base / "IMU/P0_pitch.csv", self.base / "P0_pitch.csv"
        info, (t, ref, _, _, _, _) = align(*paths, row, False)
        self.assertGreater(info["corr"], 0.98)
        self.assertLess(np.max(abs(ref[20:-20] - 12 * np.sin(2 * np.pi * 0.4 * t[20:-20]))), 0.01)
        with self.assertRaises(ValueError):
            align(*paths, dict(row, verified="0"), False)

    def test_kinovea_coordinates_and_unwrap(self):
        path = self.base / "coords.csv"
        t = np.arange(0, 6, 1 / 60)
        a = np.radians(178 + 5 * np.sin(t))
        z = np.zeros_like(t)
        np.savetxt(path, np.c_[t, z, z, np.cos(a), np.sin(a)], comments="", delimiter=";",
                   header="Time;AngleToVertical 1/1/X;AngleToVertical 1/1/Y;AngleToVertical 1/3/X;AngleToVertical 1/3/Y")
        path.write_text(path.read_text().replace(".", ","))
        _, y = optical(path, "pitch")
        self.assertLess(np.max(abs(y[20:-20] - np.degrees(a[20:-20]))), 0.01)
        np.savetxt(path, np.c_[t, z, z, z + 1, z, np.cos(a), np.sin(a)], comments="", delimiter=",",
                   header="Time,Angle 1/o/X,Angle 1/o/Y,Angle 1/a/X,Angle 1/a/Y,Angle 1/b/X,Angle 1/b/Y")
        _, y = optical(path, "roll")
        # OB quay ngược chiều kim đồng hồ so với OA trong hệ tọa độ CSV.
        self.assertLess(np.max(abs(y[20:-20] - np.degrees(a[20:-20]))), 0.01)

    def test_known_model(self):
        t = np.arange(0, 20, 0.02)
        x = features(20 * np.sin(t), 20 * np.cos(t))
        model = fit_axis([("A", t, x, x @ np.array([3.0, -4.0]))])
        np.testing.assert_allclose(model["beta_deg"], [3, -4], atol=1e-5)
        angle = 20 * np.sin(t)
        result = rotation_error({"axes": dict.fromkeys(AXES, model)}, angle, angle * 0,
                                50, 150, np.random.default_rng(0))
        self.assertTrue(np.allclose(result[:150], 0))
        self.assertTrue(np.allclose(result[:, 0], 0, atol=1e-6))
        self.assertGreater(np.corrcoef(result[250:, 1], (x @ [3, -4])[250:])[0, 1], 0.99)

    def test_end_to_end(self):
        # Chưa có tệp của nhóm test khi chạy fit và generate.
        for row in self.rows[:12]:
            self.record(row)
        self.command("fit", "fit")
        path = self.base / "fit/profile.json"
        original = path.read_bytes()
        profile = json.loads(original)
        self.assertEqual(profile["axes"]["pitch"]["subjects"], 6)
        self.assertGreater(profile["axes"]["pitch"]["beta_deg"][0], 0)
        self.assertLess(profile["axes"]["pitch"]["beta_deg"][1], 0)
        opts = ["--profile", str(path), "--subjects", "1", "--seq", "1", "--seconds", "15", "--paired"]
        for out in ("first", "second"):
            self.command("generate", out, *opts)
        with (np.load(self.base / "first/syn/S000_00.npz") as a,
              np.load(self.base / "second/syn/S000_00.npz") as b):
            np.testing.assert_array_equal(a["g2"], b["g2"])
            np.testing.assert_allclose(a["delta"], a["theta_ref"] - a["theta_base"], atol=1e-5)
            self.assertTrue(np.nanmax(abs(a["theta_base_noSTA"] - a["theta_base"])) > 0.1)
            self.assertFalse(a["valid"][:150].any())
        for row in self.rows[12:]:
            self.record(row)
        self.command("evaluate", "holdout", "--profile", str(path), "--repeats", "1")
        with (self.base / "holdout/comparison.csv").open(encoding="utf-8-sig") as f:
            result = list(csv.DictReader(f))
        self.assertEqual(len([r for r in result if r["phase"] == "all"]), 8)
        self.assertEqual({r["subject"] for r in result}, {"P6", "P7", "P8", "P9"})
        self.assertEqual(path.read_bytes(), original)
        (self.base / "P6_pitch.csv").write_bytes((self.base / "P0_pitch.csv").read_bytes())
        with self.assertRaises(SystemExit):
            self.command("evaluate", "leak", "--profile", str(path))
        profile["mode"] = "preview"
        path.write_text(json.dumps(profile))
        with self.assertRaises(SystemExit):
            self.command("generate", "invalid", *opts)


if __name__ == "__main__":
    unittest.main()
