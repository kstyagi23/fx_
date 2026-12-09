"""Observer calibration and fixture-oracle checks; no model calls."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from benchmark_domains import ROOT, SUITE, extract_evidence, measure_process, weighted_mean
from domain_cases import (
    analytics_reference, approved_temp, finance_reference, invoice_reference,
    logistics_reference, route_reference, verify_task,
)


class ReferenceChecks(unittest.TestCase):
    def test_research_source_ids_are_unordered_and_newsletter_classification_is_optional(self):
        task = {"id": "research", "artifacts": ["evidence.json", "REPORT.md"]}
        with tempfile.TemporaryDirectory(prefix="mue-research-grading-", dir=approved_temp()) as temporary:
            directory = Path(temporary)
            evidence = {
                "s1": {"intervention_risk": 0.1, "control_risk": 0.2, "absolute_risk_reduction_pp": 10.0,
                       "risk_ratio": 0.5, "relative_risk_reduction_percent": 50.0},
                "independent_primary_studies": ["S4", "S3", "S2", "S1"],
                "can_pool_productivity": False, "warehouse_noninferiority_established": False,
                "recommendation": "pilot",
            }
            (directory / "REPORT.md").write_text("Evidence: [S1] [S2] [S3] [S4] [S5] [S6].", encoding="utf-8")
            for sources, valid in ((["S6", "S5"], True), (["S6"], True), (["S6", "S6"], False), (["S5"], False)):
                with self.subTest(sources=sources):
                    evidence["duplicate_or_followup_sources"] = sources
                    (directory / "evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
                    result = verify_task(task, directory, directory)
                    self.assertEqual(result["all_passed"], valid)

    def test_rounding_and_largest_remainder_have_hand_calculated_answers(self):
        result = invoice_reference([{"unit_price_cents": 1, "quantity": 1}] * 3, 5000, 5000)
        self.assertEqual(result, {
            "subtotal_cents": 3, "discount_cents": 2, "line_discounts_cents": [1, 1, 0],
            "tax_cents": 1, "total_cents": 2,
        })
        result = invoice_reference([{"unit_price_cents": 5, "quantity": 1},
                                    {"unit_price_cents": 1, "quantity": 1}], 5000)
        self.assertEqual(result["line_discounts_cents"], [3, 0])

    def test_revenue_reconciliation_identity_and_timezone_boundaries(self):
        result = analytics_reference(SUITE / "analytics")
        self.assertEqual(result["rows_read"], 31)
        self.assertEqual(result["duplicates_removed"], 4)
        self.assertEqual(result["included_events"], 20)
        self.assertEqual(sum(result["excluded"].values()), 7)
        self.assertEqual(result["net_usd_cents"], 81123)
        self.assertEqual(sum(day["net_usd_cents"] for day in result["daily"]), result["net_usd_cents"])
        self.assertEqual(sum(channel["net_usd_cents"] for channel in result["channels"]), result["net_usd_cents"])

    def test_finance_distinguishes_reserve_breach_and_insolvency(self):
        data = json.loads((SUITE / "finance/forecast-input.json").read_text())
        answer = finance_reference(data)
        self.assertEqual(answer["base"]["first_reserve_breach"], None)
        self.assertEqual(answer["base"]["peak_debt_cents"], 1275000)
        self.assertEqual(answer["stress"]["first_reserve_breach"], "2027-02")
        self.assertEqual(answer["stress"]["first_negative_cash"], "2027-03")
        self.assertEqual(answer["stress"]["max_reserve_shortfall_cents"], 1620000)
        for scenario in answer.values():
            for row in scenario["months"]:
                self.assertEqual(row["prefinancing_cash_cents"] + row["draw_cents"] - row["repayment_cents"],
                                 row["ending_cash_cents"])
                self.assertLessEqual(row["ending_debt_cents"], data["credit_limit_cents"])

    def test_routing_oracle_returns_verified_directed_schedule(self):
        data = json.loads((SUITE / "logistics/routing-input.json").read_text())
        plan, feasible = logistics_reference(data)
        self.assertEqual(feasible, 109)
        self.assertEqual(plan["total_drive_minutes"], 99)
        self.assertEqual(plan["latest_return_minute"], 84)
        sequences = [[stop["customer"] for stop in route["stops"]] for route in plan["routes"]]
        self.assertEqual(sequences, [["A", "C", "B"], ["F", "E", "D"]])
        for route, vehicle, sequence in zip(plan["routes"], data["vehicles"], sequences):
            self.assertEqual(route, route_reference(data, vehicle, sequence))
        self.assertIsNone(route_reference(data, data["vehicles"][0], ["A", "B", "C", "D"]))

    def test_time_weighted_mean_accounts_for_irregular_intervals(self):
        samples = [{"seconds": 1, "rss": 10}, {"seconds": 2, "rss": 30}, {"seconds": 8, "rss": 30}]
        # 0..1 held at 10; 1..2 interpolates 10..30; 2..10 remains at 30.
        self.assertEqual(weighted_mean(samples, "rss", 10), 27)


@unittest.skipUnless(os.name == "nt", "Native Windows accounting calibration")
class ObserverCalibration(unittest.TestCase):
    def test_native_durable_swarm_evidence_is_extracted_without_replay(self):
        from mock_provider import provider
        from verify import child_env

        binary = ROOT / "target/release/mue.exe"
        with tempfile.TemporaryDirectory(prefix="mue-domain-native-", dir=approved_temp()) as temporary:
            directory = Path(temporary)
            env_file = directory / "settings.env"
            env_file.write_text("MUE_API_KEY=fixture-key\nMUE_MODEL=fixture-model\nMUE_CONTEXT_WINDOW=32768\n")
            with provider("swarm") as (scenario, base):
                arguments = [
                    str(binary), "run", "--swarm", "--env-file", str(env_file), "--base-url", base,
                    "--workspace", str(directory), "--run-file", str(directory / "run.sqlite"),
                    "--tools", "none", "--json", "--concurrency", "1", "--timeout-seconds", "15",
                    "Exercise the existing deterministic delegation fixture.",
                ]
                resources, _ = measure_process(
                    arguments, directory, child_env(), directory / "stdout.json", directory / "stderr.txt",
                    timeout=20, interval=0.01,
                )
                self.assertEqual(resources["exit_code"], 0, (directory / "stderr.txt").read_text())
                self.assertEqual(len(scenario.requests), 11)
                self.assertFalse(scenario.errors)
            evidence = extract_evidence(directory / "run.sqlite", directory)
            self.assertEqual(len(evidence["agents"]), 4)
            self.assertEqual(evidence["completed_children"], 3)
            self.assertEqual(evidence["max_agent_level"], 4)
            self.assertEqual(evidence["provider_reported_usage"]["input_tokens"], 1100)
            self.assertEqual(evidence["model_errors"], 0)

    def test_job_accounts_child_cpu_and_memory_separately_from_root(self):
        with tempfile.TemporaryDirectory(prefix="mue-observer-", dir=approved_temp()) as temporary:
            directory = Path(temporary)
            child = directory / "child.py"
            child.write_text(
                "import time\n"
                "memory=bytearray(48*1024*1024)\n"
                "start=time.process_time()\n"
                "while time.process_time()-start<0.30:\n"
                "    value=sum(i*i for i in range(2000))\n"
                "time.sleep(0.25)\n",
                encoding="utf-8",
            )
            parent = directory / "parent.py"
            parent.write_text(
                "import subprocess,sys,time\n"
                "memory=bytearray(24*1024*1024)\n"
                "subprocess.run([sys.executable,'child.py'],check=True)\n"
                "time.sleep(0.10)\n",
                encoding="utf-8",
            )
            resources, samples = measure_process(
                [sys.executable, str(parent)], directory, dict(os.environ),
                directory / "stdout.txt", directory / "stderr.txt", timeout=10, interval=0.02,
            )
            self.assertEqual(resources["exit_code"], 0)
            self.assertEqual(resources["os_accounted_processes"], 2)
            self.assertGreaterEqual(resources["workload"]["cpu_seconds"], 0.25)
            self.assertGreater(resources["workload"]["cpu_seconds"], resources["harness"]["cpu_seconds"] + 0.20)
            self.assertGreater(resources["workload"]["ram_max_mib"], resources["harness"]["ram_max_mib"] + 40)
            self.assertGreater(resources["harness"]["ram_max_mib"], 24)
            self.assertGreater(resources["workload"]["os_peak_private_commit_mib"], 72)
            self.assertGreaterEqual(resources["harness"]["os_peak_working_set_mib"],
                                    resources["harness"]["ram_max_mib"])
            self.assertGreater(len(samples), 10)
            for scope in ("harness", "workload"):
                values = resources[scope]
                self.assertLessEqual(values["ram_min_mib"], values["ram_avg_mib"])
                self.assertLessEqual(values["ram_avg_mib"], values["ram_max_mib"])
                expected = values["cpu_seconds"] / resources["wall_seconds"] * 100 / resources["logical_cpus"]
                self.assertAlmostEqual(values["avg_cpu_percent_host"], expected)
            print(json.dumps({"observer_calibration": resources}, indent=2))


if __name__ == "__main__":
    unittest.main(verbosity=2)
