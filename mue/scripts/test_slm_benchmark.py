"""Offline checks of the live LFM3 workload and its grading rules."""

from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import json
import unittest

from benchmark_slm import LIMITS, MODEL, READ_ONLY_TOOLS, ROOT, SUITES, TOOLS, check_read_only, grade
from benchmark_slm_invoice import FLAGS, PROMPT, checks as invoice_checks


def passing_case(case):
    calls = []
    if "failure" in case:
        name, path = case["failure"]
        calls.append(dict(name=name, path=path, is_error=True))
    for spec in case["calls"]:
        call = dict(name=spec, is_error=False) if isinstance(spec, str) else (
            dict(name=spec[0], path=spec[1], is_error=False))
        if call["name"] == "calculate":
            value = Fraction(case.get("calculation", case.get("number")))
            call["output"] = json.dumps({"results": {"result": {
                "numerator": str(value.numerator), "denominator": str(value.denominator),
            }}})
        calls.append(call)
    files = case.get("files", {}).copy()
    if "artifact" in case:
        expected = case["expected"]
        files[case["artifact"]] = expected if isinstance(expected, str) else json.dumps(expected)
    result = dict(stop_reason="end_turn", text=case.get("answer", case.get("number", "Done")))
    return result, calls, files


class GradingTests(unittest.TestCase):
    def test_invoice_requires_current_hashes_tool_order_and_a_final_receipt(self):
        due = Decimal("11.25")
        raw = b'{"due":11.25}'
        source = sha256(b"source").hexdigest()
        invoice = sha256(raw).hexdigest()
        receipt = dict(status="verified", errors=[], artifact_hashes={
            "charges": dict(sha256=source), "invoice": dict(sha256=invoice),
        })
        result = dict(status="completed", text="verified", verification=receipt)
        call = dict(state="completed", is_error=False, arguments={})
        output = dict(results=dict(result=dict(numerator="45", denominator="4")),
                      source=dict(path="charges.json", sha256=source))
        calculate = dict(call, name="calculate", output=json.dumps(output))
        write = dict(call, name="write_file", arguments=dict(path="invoice.json"))
        check = dict(call, name="task_check", verified=True, invoice_sha256=invoice)
        trial = dict(result=result, exit_code=0, files=["charges.json", "invoice.json"], source_unchanged=True,
                     runner_context_requested=4096, runner_context_after=4096, calls=[calculate, write, check])

        def score(**changes):
            return invoice_checks(dict(trial, **changes), due, source, raw)

        self.assertTrue(all(score().values()))
        for invalid in (
            [write, calculate, check], [calculate, check, write], [calculate, write, check, write],
            [calculate, write, dict(check, invoice_sha256="stale")],
            [calculate, dict(write, state="pending"), check],
            [dict(calculate, output=json.dumps(dict(output, source=None))), write, check],
        ):
            self.assertFalse(score(calls=invalid)["ordered_tools"])
        self.assertFalse(score(result=dict(result, status="failed"))["completed_and_verified"])
        self.assertFalse(score(result=dict(result, verification=dict(status="pending")))["completed_and_verified"])
        self.assertFalse(score(result=dict(result, text="Status: verified"))["exact_status"])
        self.assertFalse(score(runner_context_after=16384)["context"])
        self.assertFalse(score(source_unchanged=False)["files"])
        self.assertFalse(score(files=trial["files"] + ["other"])["files"])
        for paths in (None, {}, {"write_file": None}, {"write_file": ["invoice.json", "source.json"]},
                      {"write_file": ["invoice.json"]}):
            checks = invoice_checks(dict(trial, write_paths=paths), due, source, raw, restrict_writes=True)
            self.assertTrue(checks["files"] and checks["ordered_tools"])
            self.assertEqual(checks["write_paths"], paths == {"write_file": ["invoice.json"]})
        for invalid in (b'{"due":"11.25"}', b'{"due":11.25,"x":0}', b'{"due":0,"due":11.25}', b'{"due":11.26}'):
            checks = invoice_checks(trial, due, source, invalid)
            self.assertFalse(checks["files"])
            self.assertFalse(checks["completed_and_verified"])

    def test_main_and_follow_up_workloads_stay_separate(self):
        for suite, size, digest in [
            ("all", 19, "3ae9b6bebfa5cf2d6b325cbb0e6072a54e23a4a75f14e55f1d7ba7a64d671670"),
            ("extra", 6, "f2dccf910e14d810b0949aaa33c0d3197180814ff22aafc39ae9142070679408"),
            ("readonly", 17, "fa95307131fdf440012a44e3af9ab8e3926f4babe147d80376613858753c6762"),
        ]:
            cases = SUITES[suite]
            self.assertEqual(len(cases), size)
            self.assertEqual(sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest(), digest)
        self.assertEqual(SUITES["core"] + SUITES["transfer"], SUITES["all"])
        self.assertEqual(len({c["name"] for c in SUITES["all"] + SUITES["extra"]}), 25)

    def test_default_suite_rejects_broader_catalogs(self):
        self.assertEqual(TOOLS, "read_file,list_directory,glob_files,search_files,calculate,edit_file,write_file")
        self.assertFalse(any("artifact" in case for case in SUITES["readonly"]))
        tools = [dict(name=name, writes=False) for name in READ_ONLY_TOOLS]
        check_read_only(tools[::-1])
        for invalid in [tools[:-1], tools + [dict(name="other", writes=False)],
                        tools + [dict(name="edit_file", writes=True)],
                        [dict(tools[0], writes=True), *tools[1:]]]:
            with self.assertRaises(ValueError):
                check_read_only(invalid)

    def test_success_requires_a_complete_turn_and_ordered_tool_evidence(self):
        for case in SUITES["all"] + SUITES["extra"]:
            with self.subTest(case=case["name"]):
                result, calls, files = passing_case(case)
                self.assertEqual(grade(case, result, calls, files), "pass")
                incomplete = dict(result, stop_reason="max_steps")
                self.assertEqual(grade(case, incomplete, calls, files), "incomplete")
                if not calls:
                    self.assertEqual(grade(case, result, [dict(name="read_file")], files), "unexpected_tool")
                for i in range(len(calls)):
                    self.assertNotEqual(grade(case, result, calls[:i] + calls[i+1:], files), "pass")
                    changed = calls.copy()
                    changed[i] = dict(calls[i], is_error=not calls[i]["is_error"])
                    self.assertNotEqual(grade(case, result, changed, files), "pass")
                if len(calls) > 1:
                    self.assertNotEqual(grade(case, result, calls[::-1], files), "pass")

    def test_numeric_answers_also_require_a_matching_exact_calculation(self):
        for case in SUITES["all"] + SUITES["extra"]:
            if "number" not in case and "calculation" not in case:
                continue
            with self.subTest(case=case["name"]):
                result, calls, files = passing_case(case)
                calculation = next(c for c in calls if c["name"] == "calculate")
                for wrong in ("{}", "broken", '{"results":{"result":{"numerator":"1","denominator":"2"}}}'):
                    calculation["output"] = wrong
                    self.assertEqual(grade(case, result, calls, files), "missing_tool")

    def test_actual_files_and_literal_format_matter(self):
        for case in SUITES["all"] + SUITES["extra"]:
            with self.subTest(case=case["name"]):
                result, calls, files = passing_case(case)
                extra = dict(files, unrelated="x")
                self.assertEqual(grade(case, result, calls, extra), "unexpected_write")
                if "answer" in case or "number" in case:
                    result["text"] = "Answer: " + result["text"]
                    self.assertNotEqual(grade(case, result, calls, files), "pass")
                if "artifact" in case:
                    path = case["artifact"]
                    files[path] += "x"
                    self.assertNotEqual(grade(case, result, calls, files), "pass")
                    files.pop(path)
                    self.assertEqual(grade(case, result, calls, files), "missing_artifact")

    def test_ambiguous_or_inexact_numeric_artifacts_cannot_pass(self):
        case = next(c for c in SUITES["all"] if c["name"] == "report")
        result, calls, files = passing_case(case)
        path = case["artifact"]
        for invalid in ('{"total":0,"total":701.15}', '{"total":NaN}', '{"total":Infinity}', '{"total":-Infinity}'):
            files[path] = invalid
            self.assertEqual(grade(case, result, calls, files), "invalid_json")
        files[path] = '{"total":701.15000000000000001}'
        self.assertEqual(grade(case, result, calls, files), "wrong_artifact")
        files[path] = '{"total":701.150}'
        self.assertEqual(grade(case, result, calls, files), "pass")


class PublishedResults(unittest.TestCase):
    """Recheck the comparison using the evidence distributed in the archive."""

    reports = ROOT / "reports" / "slm-lfm3"

    def test_four_k_comparisons_use_the_same_workload_and_reproduce_grades(self):
        cases = SUITES["all"]
        digest = sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest()
        model_digests = set()
        for seed, suffix in [(42, "4k"), (17, "4k-seed17")]:
            for build in ("baseline", "final-slm", "package-slm"):
                name = f"{build}-{suffix}.json"
                with self.subTest(report=name):
                    data = json.loads((self.reports / name).read_bytes())
                    model_digests.add(data["digest"])
                    self.assertEqual(data["model"], MODEL)
                    self.assertEqual(data["workload_sha256"], digest)
                    self.assertEqual(data["runner_context_requested"], 4096)
                    self.assertEqual(data["runner_context_after"], 4096)
                    shared = ["--model-param", f"seed={seed}", "--tools", TOOLS, *LIMITS]
                    self.assertEqual(data["flags"][-len(shared):], shared)
                    for case, trial in zip(cases, data["trials"], strict=True):
                        self.assertEqual(trial["name"], case["name"])
                        if trial["exit_code"]:
                            self.assertEqual(trial["grade"], "process_error")
                            continue
                        # Only the requested artifact is retained. Unrelated file
                        # changes can only be checked in the original workspace.
                        files = case.get("files", {}).copy()
                        if "artifact" in case:
                            files[case["artifact"]] = trial["artifact"]
                        self.assertEqual(grade(case, trial["result"], trial["calls"], files), trial["grade"])
                    self.assertEqual(sum(t["grade"] == "pass" for t in data["trials"]), data["passed"])
        self.assertEqual(len(model_digests), 1)

    def test_published_invoice_checks_match_the_example_and_recorded_receipts(self):
        example = ROOT / "examples" / "slm"
        source = sha256((example / "charges.json").read_bytes()).hexdigest()
        contract = sha256((example / "check-invoice.json").read_bytes()).hexdigest()
        for name in ("invoice-status.json", "package-invoice.json"):
            with self.subTest(report=name):
                data = json.loads((self.reports / name).read_bytes())
                self.assertEqual(data["source_sha256"], source)
                self.assertEqual(data["contract_file_sha256"], contract)
                self.assertEqual(data["prompt"], PROMPT)
                self.assertEqual(data["flags"], FLAGS)
                self.assertEqual(len(data["trials"]), 4)
                passed = 0
                for trial in data["trials"]:
                    checks = invoice_checks(trial, Decimal(data["expected_due"]), source, trial["artifact"].encode())
                    self.assertEqual(checks, trial["checks"])
                    self.assertEqual(all(checks.values()), trial["grade"] == "pass")
                    passed += all(checks.values())
                self.assertEqual(passed, data["passed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
