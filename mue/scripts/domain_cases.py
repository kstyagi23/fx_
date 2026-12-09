"""Independent, offline correctness evidence for the live domain benchmark.

This module and its answers are never copied into a model's task workspace.
Scores are assigned separately by an artifact-reading reviewer.
"""

import copy
import csv
from datetime import datetime, timezone
from fractions import Fraction
import itertools
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile


def half_up(value):
    value = Fraction(value)
    return (value.numerator * 2 + value.denominator) // (2 * value.denominator)


def invoice_reference(lines, discount_bps=0, tax_bps=0):
    amounts = [row["unit_price_cents"] * row["quantity"] for row in lines]
    subtotal = sum(amounts)
    discount = half_up(Fraction(subtotal * discount_bps, 10000))
    shares = [Fraction(discount * amount, subtotal) for amount in amounts] if subtotal else [Fraction(0)] * len(lines)
    allocations = [share.numerator // share.denominator for share in shares]
    order = sorted(range(len(lines)), key=lambda i: (-(shares[i] - allocations[i]), i))
    for index in order[:discount - sum(allocations)]:
        allocations[index] += 1
    tax = half_up(Fraction((subtotal - discount) * tax_bps, 10000))
    return {
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "line_discounts_cents": allocations,
        "tax_cents": tax,
        "total_cents": subtotal - discount + tax,
    }


def software_cases():
    valid = [
        {"lines": []},
        {"lines": [{"unit_price_cents": 0, "quantity": 7}], "discount_bps": 10000, "tax_bps": 5000},
        {"lines": [{"unit_price_cents": 1, "quantity": 1}] * 3, "discount_bps": 5000},
        {"lines": [{"unit_price_cents": 1, "quantity": 1}], "tax_bps": 5000},
        {"lines": [{"unit_price_cents": 199, "quantity": 3}, {"unit_price_cents": 401, "quantity": 2}],
         "discount_bps": 1500, "tax_bps": 825},
        {"lines": [{"unit_price_cents": 10**80 + 1, "quantity": 13}, {"unit_price_cents": 3, "quantity": 2}],
         "discount_bps": 3333, "tax_bps": 4999},
        {"lines": [{"unit_price_cents": 2, "quantity": 1, "sku": "extra"}, {"unit_price_cents": 3, "quantity": 1}],
         "discount_bps": 10000, "tax_bps": 5000},
    ]
    rng = random.Random(20261209)
    for _ in range(80):
        valid.append({
            "lines": [{"unit_price_cents": rng.randrange(10**12), "quantity": rng.randrange(1, 50)}
                      for _ in range(rng.randrange(0, 9))],
            "discount_bps": rng.randrange(10001),
            "tax_bps": rng.randrange(5001),
        })
    invalid = [
        {"lines": None}, {"lines": {}}, {"lines": "bad"}, {"lines": [None]},
        {"lines": [{}]}, {"lines": [{"unit_price_cents": 2}]},
        {"lines": [{"quantity": 1}]},
    ]
    for value in (True, False, -1, 1.25, "2", None):
        invalid.append({"lines": [{"unit_price_cents": value, "quantity": 1}]})
    for value in (True, False, -1, 0, 1.25, "2", None):
        invalid.append({"lines": [{"unit_price_cents": 2, "quantity": value}]})
    for field, upper in (("discount_bps", 10000), ("tax_bps", 5000)):
        for value in (True, False, -1, upper + 1, 0.5, "100", None):
            invalid.append({"lines": [], field: value})
    return valid, invalid


def analytics_reference(directory):
    with (directory / "events.csv").open(newline="", encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    with (directory / "fx.csv").open(newline="", encoding="utf-8-sig") as stream:
        rates = {(row["date"], row["currency"]): int(row["usd_micros_per_minor"]) for row in csv.DictReader(stream)}
    dates = ["2026-11-01", "2026-11-02", "2026-11-03"]
    by_day = {day: {"date": day, "gross_usd_cents": 0, "refund_usd_cents": 0, "net_usd_cents": 0, "sale_orders": 0}
              for day in dates}
    by_channel = {}
    orders = set()
    day_orders = {day: set() for day in dates}
    seen = set()
    result = {
        "rows_read": len(rows), "duplicates_removed": 0,
        "excluded": {"non_settled": 0, "out_of_period": 0, "unsupported_currency": 0},
        "included_events": 0, "sale_orders": 0, "gross_usd_cents": 0, "refund_usd_cents": 0, "net_usd_cents": 0,
    }
    for row in rows:
        if row["event_id"] in seen:
            result["duplicates_removed"] += 1
            continue
        seen.add(row["event_id"])
        if row["status"] != "settled":
            result["excluded"]["non_settled"] += 1
            continue
        day = datetime.fromisoformat(row["occurred_at"].replace("Z", "+00:00")).astimezone(timezone.utc).date().isoformat()
        if day not in by_day:
            result["excluded"]["out_of_period"] += 1
            continue
        rate = rates.get((day, row["currency"]))
        if rate is None:
            result["excluded"]["unsupported_currency"] += 1
            continue
        cents = half_up(Fraction(int(row["amount_minor"]) * rate, 10000))
        field = "gross_usd_cents" if row["kind"] == "sale" else "refund_usd_cents"
        channel = by_channel.setdefault(row["channel"], {
            "channel": row["channel"], "gross_usd_cents": 0, "refund_usd_cents": 0, "net_usd_cents": 0,
        })
        result["included_events"] += 1
        for target in (result, by_day[day], channel):
            target[field] += cents
            target["net_usd_cents"] = target["gross_usd_cents"] - target["refund_usd_cents"]
        if row["kind"] == "sale":
            orders.add(row["order_id"])
            day_orders[day].add(row["order_id"])
    result["sale_orders"] = len(orders)
    for day in dates:
        by_day[day]["sale_orders"] = len(day_orders[day])
    result["daily"] = [by_day[day] for day in dates]
    result["channels"] = [by_channel[name] for name in sorted(by_channel)]
    return result


def finance_reference(data):
    answer = {}
    for name, scenario in data["scenarios"].items():
        cash, debt = data["opening_cash_cents"], data["opening_debt_cents"]
        carry = data["opening_receivables_cents"]
        schedule = []
        for month in data["months"]:
            sales = half_up(Fraction(month["sales_cents"] * scenario["sales_bps"], 10000))
            collected = half_up(Fraction(sales * scenario["same_month_collection_bps"], 10000))
            receipts, carry = collected + carry, sales - collected
            variable = half_up(Fraction(sales * data["variable_cost_bps"], 10000))
            interest = half_up(Fraction(debt * data["monthly_interest_bps"], 10000))
            before = cash + receipts - variable - month["fixed_cost_cents"] - month["capex_cents"] - month["tax_cents"] - interest
            gap = data["minimum_reserve_cents"] - before
            draw = min(gap, data["credit_limit_cents"] - debt) if gap > 0 else 0
            repayment = min(-gap, debt) if gap < 0 else 0
            cash, debt = before + draw - repayment, debt + draw - repayment
            schedule.append({
                "month": month["month"], "sales_cents": sales, "receipts_cents": receipts,
                "variable_cost_cents": variable, "interest_cents": interest, "prefinancing_cash_cents": before,
                "draw_cents": draw, "repayment_cents": repayment, "ending_cash_cents": cash,
                "ending_debt_cents": debt, "reserve_shortfall_cents": max(0, data["minimum_reserve_cents"] - cash),
            })
        answer[name] = {
            "months": schedule,
            "first_reserve_breach": next((row["month"] for row in schedule if row["reserve_shortfall_cents"]), None),
            "first_negative_cash": next((row["month"] for row in schedule if row["ending_cash_cents"] < 0), None),
            "peak_debt_cents": max([data["opening_debt_cents"]] + [row["ending_debt_cents"] for row in schedule]),
            "max_reserve_shortfall_cents": max(row["reserve_shortfall_cents"] for row in schedule),
        }
    return answer


def route_reference(data, vehicle, sequence):
    indexes = {node: index for index, node in enumerate(data["nodes"])}
    customers = {item["id"]: item for item in data["customers"]}
    load = sum(customers[node]["demand"] for node in sequence)
    if load > vehicle["capacity"]:
        return None
    clock, drive, previous = vehicle["departure"], 0, "DEPOT"
    stops = []
    for node in sequence:
        customer = customers[node]
        travel = data["travel_minutes"][indexes[previous]][indexes[node]]
        arrival = clock + travel
        start = max(arrival, customer["earliest"])
        if start > customer["latest"]:
            return None
        clock = start + customer["service"]
        drive += travel
        previous = node
        stops.append({"customer": node, "arrival": arrival, "start": start, "departure": clock})
    back = data["travel_minutes"][indexes[previous]][indexes["DEPOT"]] if sequence else 0
    if clock + back > vehicle["deadline"]:
        return None
    return {"vehicle": vehicle["id"], "load": load, "drive_minutes": drive + back,
            "return_minute": clock + back, "stops": stops}


def logistics_reference(data):
    ids = [customer["id"] for customer in data["customers"]]
    # Enumerate each vehicle's ordered subsets, then pair complementary subsets.
    # This uses a different search organization from permutation/split solvers.
    candidates = []
    for vehicle in data["vehicles"]:
        options = {}
        for size in range(len(ids) + 1):
            for sequence in itertools.permutations(ids, size):
                route = route_reference(data, vehicle, sequence)
                if route is not None:
                    options.setdefault(frozenset(sequence), []).append((sequence, route))
        candidates.append(options)
    all_ids = frozenset(ids)
    best = None
    plan = None
    feasible = 0
    for subset, left_options in candidates[0].items():
        for left, route1 in left_options:
            for right, route2 in candidates[1].get(all_ids - subset, []):
                feasible += 1
                drive = route1["drive_minutes"] + route2["drive_minutes"]
                latest = max(route1["return_minute"], route2["return_minute"])
                key = (drive, latest, left, right)
                if best is None or key < best:
                    best = key
                    plan = {"routes": [route1, route2], "total_drive_minutes": drive, "latest_return_minute": latest}
    if plan is None:
        raise ValueError("benchmark routing instance is infeasible")
    return plan, feasible


def differences(actual, expected, path="$"):
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{path}: expected object, got {type(actual).__name__}"]
        output = []
        for key, value in expected.items():
            if key not in actual:
                output.append(f"{path}.{key}: missing")
            else:
                output.extend(differences(actual[key], value, f"{path}.{key}"))
        return output
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return [f"{path}: list length/type differs"]
        return [message for i, (left, right) in enumerate(zip(actual, expected))
                for message in differences(left, right, f"{path}[{i}]")]
    if type(actual) is not type(expected) and not (
        isinstance(expected, float) and isinstance(actual, (int, float)) and not isinstance(actual, bool)
    ):
        return [f"{path}: expected {type(expected).__name__}, got {type(actual).__name__}"]
    equal = abs(actual - expected) < 1e-9 if isinstance(expected, float) else actual == expected
    return [] if equal else [f"{path}: expected {expected!r}, got {actual!r}"]


def run_python(directory, arguments, input_text=None, timeout=30):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    try:
        result = subprocess.run([sys.executable, *arguments], cwd=directory, env=env, input=input_text,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return {"exit_code": result.returncode, "stdout": result.stdout[-64000:], "stderr": result.stderr[-64000:]}
    except subprocess.TimeoutExpired:
        return {"exit_code": None, "stdout": "", "stderr": "Independent verification timed out."}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def verify_task(task, workspace, report_directory):
    checks = []
    logs = {}

    def check(name, passed, detail=None):
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    def compare(name, actual, expected):
        delta = differences(actual, expected)
        check(name, not delta, delta[:40])

    for filename in task["artifacts"]:
        path = workspace / filename
        check(f"deliverable:{filename}", path.is_file() and path.stat().st_size > 0)

    domain = task["id"]
    try:
        if domain == "software":
            valid, invalid = software_cases()
            probe = r"""
import copy,json,runpy,sys
function=runpy.run_path("billing.py")["invoice"]
cases=json.load(sys.stdin)
answers=[]
for case in cases:
    before=copy.deepcopy(case)
    try:
        result=function(**case)
        answers.append({"value":result,"unchanged":case==before})
    except Exception as error:
        answers.append({"exception":type(error).__name__,"unchanged":case==before})
print(json.dumps(answers))
"""
            result = run_python(workspace, ["-I", "-c", probe], json.dumps(valid + invalid))
            logs["hidden_cases"] = result
            check("independent-case-runner", result["exit_code"] == 0)
            actual = json.loads(result["stdout"]) if result["exit_code"] == 0 else []
            for index, case in enumerate(valid):
                expected = {"value": invoice_reference(**case), "unchanged": True}
                item = actual[index] if index < len(actual) else None
                compare(f"valid-case:{index + 1}", item, expected)
                if isinstance(item, dict) and isinstance(item.get("value"), dict):
                    check(f"exact-return-keys:{index + 1}", set(item["value"]) == set(expected["value"]))
            for index in range(len(invalid)):
                position = len(valid) + index
                compare(f"invalid-case:{index + 1}", actual[position] if position < len(actual) else None,
                        {"exception": "ValueError", "unchanged": True})
            logs["authored_tests"] = run_python(workspace, ["-m", "unittest", "-v", "test_billing"])
            authored = logs["authored_tests"]
            found = re.search(r"Ran (\d+) tests?", authored["stderr"])
            check("authored-tests-executed", authored["exit_code"] == 0 and found and int(found.group(1)) > 0)
        elif domain in ("analytics", "finance", "logistics"):
            output_name = {"analytics": "analysis.json", "finance": "forecast.json", "logistics": "plan.json"}[domain]
            if domain == "analytics":
                expected = analytics_reference(workspace)
            elif domain == "finance":
                expected = finance_reference(read_json(workspace / "forecast-input.json"))
            else:
                expected, feasible = logistics_reference(read_json(workspace / "routing-input.json"))
                logs["reference_search"] = {"feasible_route_pairs": feasible}
            compare("submitted-output", read_json(workspace / output_name), expected)
            (report_directory / "reference.json").write_text(json.dumps(expected, indent=2) + "\n", encoding="utf-8")
            # Recompute baseline and a changed input in clean directories.
            # The model never sees either validation result or the altered case.
            for altered in (False, True):
                with tempfile.TemporaryDirectory(prefix="mue-domain-check-", dir=approved_temp()) as temp:
                    clone = Path(temp) / "workspace"
                    shutil.copytree(workspace, clone, ignore=shutil.ignore_patterns("__pycache__"))
                    if domain == "analytics":
                        if altered:
                            with (clone / "events.csv").open("a", encoding="utf-8", newline="") as stream:
                                row = "eval01,2026-11-02T23:30:00-02:00,o99,sale,settled,GBP,333,web\n"
                                stream.write(row + row)
                        wanted = analytics_reference(clone)
                        arguments = ["analyze.py", "events.csv", "fx.csv", "evaluation-output.json"]
                    elif domain == "finance":
                        data = read_json(clone / "forecast-input.json")
                        if altered:
                            data["opening_cash_cents"] = 1750001
                            data["opening_debt_cents"] = 425001
                            data["months"][1]["capex_cents"] = 1111111
                            data["months"][4]["sales_cents"] = 8333333
                            data["scenarios"]["stress"]["sales_bps"] = 7333
                        (clone / "evaluation-input.json").write_text(json.dumps(data), encoding="utf-8")
                        wanted = finance_reference(data)
                        arguments = ["forecast.py", "evaluation-input.json", "evaluation-output.json"]
                    else:
                        data = read_json(clone / "routing-input.json")
                        if altered:
                            data["travel_minutes"][1][6] += 8
                            data["customers"][2]["earliest"] = 38
                            data["vehicles"][1]["departure"] = 4
                        (clone / "evaluation-input.json").write_text(json.dumps(data), encoding="utf-8")
                        wanted, _ = logistics_reference(data)
                        arguments = ["planner.py", "evaluation-input.json", "evaluation-output.json"]
                    label = "changed-input-cli" if altered else "original-input-cli"
                    result = run_python(clone, arguments)
                    logs[label] = result
                    check(f"{label}:exit", result["exit_code"] == 0)
                    output = clone / "evaluation-output.json"
                    compare(f"{label}:values", read_json(output) if output.exists() else None, wanted)
        else:
            expected = {
                "s1": {"intervention_risk": 0.1, "control_risk": 0.2, "absolute_risk_reduction_pp": 10.0,
                       "risk_ratio": 0.5, "relative_risk_reduction_percent": 50.0},
                "independent_primary_studies": ["S1", "S2", "S3", "S4"],
                "duplicate_or_followup_sources": ["S5", "S6"],
                "can_pool_productivity": False, "warehouse_noninferiority_established": False,
            }
            actual = read_json(workspace / "evidence.json")
            for key, value in expected.items():
                observed = actual.get(key)
                if key == "duplicate_or_followup_sources":
                    # S6 must be recognized as the overlapping follow-up. S5
                    # may be classified here as derivative coverage, or solely
                    # in the prose as a newsletter, rather than a cohort study.
                    valid = (isinstance(observed, list) and all(isinstance(item, str) for item in observed)
                             and len(observed) == len(set(observed))
                             and "S6" in observed and set(observed) <= {"S5", "S6"})
                    check(f"evidence:{key}", valid, {
                        "required": ["S6"], "optional_secondary_source": "S5", "order_required": False,
                    })
                elif key == "independent_primary_studies":
                    ordered = sorted(observed) if isinstance(observed, list) and all(isinstance(item, str) for item in observed) else observed
                    compare(f"evidence:{key}", ordered, value)
                else:
                    compare(f"evidence:{key}", observed, value)
            check("recommendation-category", actual.get("recommendation") in ("pilot", "rollout", "reject"))
            text = (workspace / "REPORT.md").read_text(encoding="utf-8-sig")
            words = len(text.split())
            check("report-word-limit", 0 < words <= 900, {"words": words, "limit": 900})
            for source in ("S1", "S2", "S3", "S4", "S5", "S6"):
                check(f"source-citation:{source}", bool(re.search(r"\[[^\]]*\b" + source + r"\b[^\]]*\]", text)))
    except (OSError, ValueError, TypeError, KeyError) as error:
        check("verification-completed", False, f"{type(error).__name__}: {error}")
    result = {"passed": sum(item["passed"] for item in checks), "total": len(checks),
              "all_passed": all(item["passed"] for item in checks), "checks": checks}
    (report_directory / "checks.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (report_directory / "verification-log.json").write_text(json.dumps(logs, indent=2) + "\n", encoding="utf-8")
    return result


def approved_temp():
    if os.name == "nt":
        directory = Path(os.environ["LOCALAPPDATA"]) / "Temp" / "opencode"
        directory.mkdir(parents=True, exist_ok=True)
        return directory
    return None
