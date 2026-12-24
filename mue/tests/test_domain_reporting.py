"""Checks for report comparison and post-measurement probe handling."""

import copy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from audit_domain_report import artifact_path
from compare_domain_reports import configuration_delta, totals
from domain_cases import approved_temp
from review_domain_probes import behavior_probes


def task(usage):
    return {
        "status": "completed", "mode_valid": True, "checks_all_passed": True,
        "model_requests": 1, "review": {"score": 8},
        "resources": {
            "wall_seconds": 10, "logical_cpus": 20,
            "workload": {"cpu_seconds": 1, "ram_avg_mib": 4, "ram_max_mib": 6},
        },
        "evidence": {"provider_reported_usage": usage},
    }


class UsageTests(unittest.TestCase):
    def test_missing_cache_is_unknown_not_zero(self):
        first = task({"input_tokens": 100, "output_tokens": 10, "cache_read_tokens": 5})
        second = task({"input_tokens": 200, "output_tokens": 20, "cache_read_tokens": None})
        result = totals([first, second])
        self.assertEqual(result["provider_usage"]["input_tokens"], 300)
        self.assertIsNone(result["provider_usage"]["cache_read_tokens"])
        self.assertEqual(result["provider_usage_reported_tasks"]["cache_read_tokens"], 1)
        self.assertIsNone(result["reported_cache_share_percent"])
        self.assertIsNone(result["reported_uncached_input_tokens"])

    def test_explicit_zero_cache_remains_zero(self):
        result = totals([task({"input_tokens": 100, "output_tokens": 10, "cache_read_tokens": 0})])
        self.assertEqual(result["provider_usage"]["cache_read_tokens"], 0)
        self.assertEqual(result["reported_cache_share_percent"], 0)
        self.assertEqual(result["reported_uncached_input_tokens"], 100)

    def test_zero_input_has_no_cache_ratio(self):
        result = totals([task({"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0})])
        self.assertIsNone(result["reported_cache_share_percent"])

    def test_configuration_delta_is_derived_from_metadata(self):
        before = {"provider": {"model": "old"}, "binary_sha256": "same"}
        after = copy.deepcopy(before)
        after["provider"]["model"] = "electron"
        result = configuration_delta(before, after)
        self.assertIn("binary_sha256", result["identical_fields"])
        self.assertEqual(result["changed_fields"]["provider.model"], {"before": "old", "after": "electron"})


class ProbeTests(unittest.TestCase):
    def test_absent_artifacts_are_unavailable_not_failures(self):
        with tempfile.TemporaryDirectory(prefix="mue-test-probes-", dir=approved_temp()) as directory:
            probes = behavior_probes(Path(directory))
        self.assertEqual(len(probes), 12)
        self.assertTrue(all(item["available"] is False and item["passed"] is None for item in probes.values()))

    def test_software_probe_runs_a_copy(self):
        with tempfile.TemporaryDirectory(prefix="mue-test-probes-", dir=approved_temp()) as directory:
            output = Path(directory)
            artifacts = output / "tasks/software-standalone/artifacts"
            artifacts.mkdir(parents=True)
            artifact = artifacts / "billing.py"
            source = (
                "from pathlib import Path\n"
                "Path('marker.txt').write_text('side effect')\n"
                "def invoice(lines):\n"
                "    raise ValueError('expected')\n"
            )
            artifact.write_text(source, encoding="utf-8")
            probes = behavior_probes(output)
            self.assertTrue(probes["software-standalone:tuple"]["passed"])
            self.assertEqual(artifact.read_text(encoding="utf-8"), source)
            self.assertFalse((artifacts / "marker.txt").exists())


class ArtifactPathTests(unittest.TestCase):
    def test_portable_name_keeps_original_identity(self):
        directory = Path("task")
        self.assertEqual(artifact_path(directory, "aux.py", {"aux.py": "artifact-aux.py"}),
                         directory / "artifacts/artifact-aux.py")
        self.assertEqual(artifact_path(directory, "normal.py", {}), directory / "artifacts/normal.py")

    def test_artifact_path_cannot_escape_archive(self):
        with self.assertRaises(AssertionError):
            artifact_path(Path("task"), "file.py", {"file.py": "../outside.py"})


if __name__ == "__main__":
    unittest.main()
