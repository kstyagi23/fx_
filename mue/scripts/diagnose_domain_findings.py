"""Small post-evaluation reproducers; never included in scored resource windows."""

import argparse
import copy
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile

from benchmark_domains import ROOT, SUITE, save_json
from domain_cases import analytics_reference, approved_temp, finance_reference, route_reference


def diagnose(output):
    binary = ROOT / "target/release/mue.exe"
    if os.name != "nt":
        raise RuntimeError("The quoting reproducer is specific to the evaluated Windows host.")
    quote_cases = []
    with tempfile.TemporaryDirectory(prefix="mue-quote-repro-", dir=approved_temp()) as temporary:
        for command in ('python -c "print(42)"', 'python -c "import sys; print(42)"'):
            # A raw Windows command line avoids Python's own argv/CRT quoting.
            direct = subprocess.run(
                f'{os.environ.get("COMSPEC", "cmd.exe")} /D /S /C {command}',
                cwd=temporary, capture_output=True, text=True, encoding="utf-8", timeout=15,
            )
            native = subprocess.run(
                [str(binary), "tool", "--workspace", temporary, "--tool-timeout-seconds", "10",
                 "run_command", json.dumps({"command": command})],
                cwd=temporary, capture_output=True, text=True, encoding="utf-8", timeout=15,
            )
            try:
                native_result = json.loads(native.stdout)
                tool_execution = json.loads(native_result["content"])
            except (ValueError, KeyError, TypeError):
                native_result, tool_execution = native.stdout, None
            quote_cases.append({
                "command": command,
                "direct_cmd": {"exit_code": direct.returncode, "stdout": direct.stdout, "stderr": direct.stderr},
                "mue_tool": {"harness_exit_code": native.returncode, "result": native_result,
                             "tool_execution": tool_execution, "stderr": native.stderr},
            })
    quote = {
        "cases": quote_cases,
        "scope": "Diagnostic after scored runs; not a model call and not part of their CPU/RAM metrics",
    }
    suffix = hashlib.sha256(str(output).encode("utf-8")).hexdigest()[:8]
    work_root = ROOT / "benchmarks/work" / f"{output.name}-{suffix}"
    compactions = []
    for path in sorted(work_root.glob("*/run.sqlite")):
        with closing(sqlite3.connect(path)) as db:
            records = [json.loads(row[0]) for row in db.execute("SELECT record FROM effects")]
        for record in records:
            action = record["request"]
            if action.get("type") == "model" and action["request"].get("purpose") == "compaction":
                request = action["request"]
                receipt = record.get("result") or {}
                match = re.search(r"under (\d+) UTF-8 bytes", request["instructions"])
                limit = int(match.group(1)) if match else None
                length = len(receipt.get("text", "").encode("utf-8"))
                compactions.append({
                    "task": path.parent.name, "owner": record["owner"], "effect": record["id"],
                    "summary_byte_limit": limit, "response_text_bytes": length,
                    "exceeded_byte_limit": limit is not None and length > limit,
                    "requested_output_tokens": request["max_output_tokens"],
                    "finish_reason": receipt.get("finish_reason"),
                    "tool_calls": len(receipt.get("tool_calls", [])), "usage": receipt.get("usage"),
                })
    analytics = analytics_reference(SUITE / "analytics")
    days = analytics["daily"]
    store = next(item for item in analytics["channels"] if item["channel"] == "store")
    finance_input = json.loads((SUITE / "finance/forecast-input.json").read_text(encoding="utf-8"))
    base = finance_reference(finance_input)
    routing = json.loads((SUITE / "logistics/routing-input.json").read_text(encoding="utf-8"))
    changes = {}
    for label, capex, credit in (
        ("defer_half_feb_capex_beyond_horizon", 2400000, 2000000),
        ("increase_credit_to_3500000", 4800000, 3500000),
        ("increase_credit_to_3620000", 4800000, 3620000),
        ("increase_credit_to_3630800", 4800000, 3630800),
    ):
        changed = copy.deepcopy(finance_input)
        changed["months"][1]["capex_cents"] = capex
        changed["credit_limit_cents"] = credit
        forecast = finance_reference(changed)["stress"]
        changes[label] = {
            "assumption": "Only the named input changes; all other forecast rules and amounts remain fixed.",
            "february_draw_cents": forecast["months"][1]["draw_cents"],
            "first_reserve_breach": forecast["first_reserve_breach"],
            "first_negative_cash": forecast["first_negative_cash"],
            "max_reserve_shortfall_cents": forecast["max_reserve_shortfall_cents"],
            "peak_debt_cents": forecast["peak_debt_cents"],
        }
    memo_checks = {
        "scope": "Reviewer calculations after scored runs; scored artifacts remain untouched.",
        "analytics": {
            "channels_by_descending_net_revenue": [item["channel"] for item in
                                                   sorted(analytics["channels"], key=lambda item: -item["net_usd_cents"])],
            "day_two_to_three_net_decline_percent": (days[1]["net_usd_cents"] - days[2]["net_usd_cents"]) / days[1]["net_usd_cents"] * 100,
            "day_two_to_three_gross_decline_percent": (days[1]["gross_usd_cents"] - days[2]["gross_usd_cents"]) / days[1]["gross_usd_cents"] * 100,
            "store_refund_percent_of_gross": store["refund_usd_cents"] / store["gross_usd_cents"] * 100,
        },
        "finance": {
            "base_feb_same_month_receipts_cents": 3300000,
            "base_feb_prior_month_remainder_cents": 2000000,
            "stress_june_debt_minus_cash_cents": base["stress"]["months"][-1]["ending_debt_cents"] - base["stress"]["months"][-1]["ending_cash_cents"],
            "counterfactuals": changes,
        },
        "logistics": {
            "alternative_V1_A_B_C": route_reference(routing, routing["vehicles"][0], ["A", "B", "C"]),
            "alternative_V2_F_D_E": route_reference(routing, routing["vehicles"][1], ["F", "D", "E"]),
            "feasible_alternative_assignment_V1_C_E_D": route_reference(routing, routing["vehicles"][0], ["C", "E", "D"]),
            "feasible_alternative_assignment_V2_A_B_F": route_reference(routing, routing["vehicles"][1], ["A", "B", "F"]),
        },
    }
    result = {"windows_quoting": quote, "recorded_compaction_responses": compactions,
              "memo_fact_checks": memo_checks}
    save_json(output / "diagnostics.json", result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    diagnose(parser.parse_args().output.resolve())
