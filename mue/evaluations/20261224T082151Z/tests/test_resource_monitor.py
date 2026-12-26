"""Check the sampler against a real, local, short-lived process."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

EVAL = Path(__file__).resolve().parents[1]


class MonitorTests(unittest.TestCase):
    def test_samples_process_tree_and_system(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            phase = root / "phase.json"
            phase.write_text(json.dumps({"phase": "unit_test"}), encoding="utf-8")
            output = root / "metrics.csv"
            stop = root / "stop"
            child = subprocess.Popen([
                sys.executable, "-c",
                "import time; end=time.monotonic()+2.6\nwhile time.monotonic()<end: pass",
            ])
            monitor = subprocess.Popen([
                sys.executable, str(EVAL / "scripts" / "resource_monitor.py"),
                "--pid", str(child.pid), "--output", str(output), "--phase-file", str(phase),
                "--stop-file", str(stop), "--trial-id", "unit",
            ], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(child.wait(timeout=10), 0)
            stop.write_text("stop", encoding="utf-8")
            _, error = monitor.communicate(timeout=10)
            self.assertEqual(monitor.returncode, 0, error.decode("utf-8", errors="replace"))
            with output.open(encoding="utf-8", newline="") as source:
                rows = list(csv.DictReader(source))
            alive = [row for row in rows if row["root_alive"] == "True"]
            self.assertGreaterEqual(len(alive), 2)
            self.assertTrue(all(row["phase"] == "unit_test" for row in rows))
            self.assertTrue(any(float(row["root_cpu_seconds_cumulative"]) > 0 for row in alive))
            self.assertTrue(any(row["tree_cpu_pct_normalized"] != "" for row in alive))
            self.assertTrue(all(int(row["system_memory_available_bytes"]) > 0 for row in rows))
            wall_delta = (datetime.fromisoformat(alive[1]["timestamp_utc"])
                          - datetime.fromisoformat(alive[0]["timestamp_utc"])).total_seconds()
            elapsed_delta = float(alive[1]["elapsed_seconds"]) - float(alive[0]["elapsed_seconds"])
            self.assertAlmostEqual(wall_delta, elapsed_delta, delta=0.1)


if __name__ == "__main__":
    unittest.main()
