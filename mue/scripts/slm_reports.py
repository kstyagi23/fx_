"""List measured scores and failed cases for one build, without running a model."""

import argparse
from collections import Counter
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

# Each report name starts with the build that ran it. The probe build was a
# release build with larger inputs, before the new default compaction trigger.
BUILDS = {
    "previous": "a6214ed3d31525000711a950acf467c0db4253959fd59f89cecea758d31c4d33",
    "probe": "d58927e23b34dcd66ce9c298e42706477314d1a3cff3287f7ae25999dd19592c",
    "dev1": "a647bb6c564888fb7a2f38f41ae55fe27e740e3dfd24855399fd1e503f6e1dec",
    "dev2": "7caaea9dbeb9604b0f288b445bc541245400d672975df9f10332f6eb764fd62e",
    "dev3": "102da8d6c3439564a91b55e58f2347748d179caac1a7fccfb0d17e2b9f825b4c",
    "dev4": "5dcb9fdaa0c06fc6b1fd7695e76e8b337568dd05dacc92817eaa11e4fb4153d0",
    "dev5": "2ee5b6292c15f8fa13278e581b2eea173b72dfa83faa61ba3186d8413fee77ea",
    "dev6": "3bd53c1320dddb4296f5f22876d38b3f42851a66baf8dee5707d31228d13d547",
    "dev7": "fee590f41f1f7cb2ebd83a271678da45a72047b866d241f8360dc7cf1d13fd56",
    # "release" was frozen for the first holdout; "final" protects required Flows.
    "release": "b51cd8aa2260bbab2978f0f447b30b6dcb741a40e0fb43589abdff4b8fc7f43a",
    "final": "cc19f1c88e9835852c9f76958c399f3624835bdec28a5f48c23e951ffde1586b",
    "scoped": "e07b6d6827be184f0918a9cf66ecf2d9b12bc8360edddaf82da8205626be278d",
}
MODEL_DIGEST = "b36a103fe2f8fbe9df2ceec88b9cfdf842dc04aaabe2b4677d1acf8e16570b5d"

# suite, allocated window in Ki tokens, seed
SHORT = {
    f"previous-{suite}-{size}k": (suite, size, 42)
    for size in (32, 64, 128) for suite in ("all", "extra")
}
SHORT.update({
    f"{build}-{suite}-4k": (suite, 4, 42)
    for build in ("dev1", "dev2", "dev4", "dev5", "dev6") for suite in ("all", "extra")
})
for build in ("dev2", "dev6"):
    SHORT[f"{build}-readonly-4k"] = ("readonly", 4, 42)
for build in ("release", "final", "scoped"):
    for size in (4, 16):
        for suite in ("all", "extra", "readonly"):
            SHORT[f"{build}-{suite}-{size}k"] = (suite, size, 42)
    for suite in ("all", "extra"):
        SHORT[f"{build}-{suite}-4k-seed17"] = (suite, 4, 17)
for size in (32, 64, 128):
    for suite in ("all", "extra"):
        SHORT[f"final-{suite}-{size}k"] = (suite, size, 42)

# archive size in Ki tokens, access, requested answer, steps, output tokens,
# explicit thinking override, seed. Only the probe build overrides compaction.
CONTEXT = {
    "previous-inline-4k": (4, "inline", "plain", 3, 128, None, 42),
    "previous-inline-16k": (16, "inline", "plain", 3, 128, None, 42),
    "previous-search-strict-128k": (128, "search", "plain", 8, 512, None, 42),
    "probe-off-16k": (16, "inline", "plain", 3, 512, None, 42),
    "probe-on-16k": (16, "inline", "plain", 3, 512, "enabled", 42),
    "probe-off-32k": (32, "inline", "plain", 3, 512, None, 42),
    "dev3-retrieve-128k": (128, "retrieve", "plain", 1, 128, None, 42),
    "dev3-retrieve-named-128k": (128, "retrieve", "named", 1, 128, None, 42),
    "dev3-search-thinking-128k": (128, "search", "plain", 8, 1024, "enabled", 42),
    "dev4-retrieve-thinking-128k": (128, "retrieve", "plain", 1, 1024, "enabled", 42),
    "dev4-search-thinking-128k": (128, "search", "plain", 8, 1024, "enabled", 42),
    "dev6-search-thinking-128k": (128, "search", "plain", 8, 1024, "enabled", 42),
}
for size in (16, 32):
    CONTEXT[f"probe-single-structured-{size}k"] = (size, "inline", "json", 1, 128, None, 42)
for size in (32, 64, 128):
    CONTEXT[f"probe-single-thinking-{size}k"] = (size, "inline", "plain", 1, 1024, "enabled", 42)
for size in (16, 32, 64, 128):
    CONTEXT[f"probe-single-named-{size}k"] = (size, "inline", "named", 1, 128, None, 42)
    for build in ("final", "scoped"):
        CONTEXT[f"{build}-inline-named-{size}k"] = (size, "inline", "named", 1, 128, None, 42)
CONTEXT.update({
    "final-retrieve-128k": (128, "retrieve", "plain", 1, 128, None, 42),
    "final-retrieve-named-128k": (128, "retrieve", "named", 1, 128, None, 42),
    "final-retrieve-thinking-128k": (128, "retrieve", "plain", 1, 1024, "enabled", 42),
    "final-search-thinking-128k": (128, "search", "plain", 8, 1024, "enabled", 42),
    "scoped-retrieve-named-128k": (128, "retrieve", "named", 1, 128, None, 42),
    "scoped-search-thinking-128k": (128, "search", "plain", 8, 1024, "enabled", 42),
})

# These follow-ups keep the original tasks but double the per-request
# output limit. Select only the named cases when rechecking their hashes.
SUBSETS = {
    "final-validation-thinking-16k-2048": ("energy", "assign"),
    "final-challenge-thinking-16k-2048": ("reconcile", "order"),
}

# suite, window, seed, thinking override, per-request output tokens
SUPERVISED = {
    f"{build}-challenge-16k": ("challenge", 16, 42, None, 1024)
    for build in ("previous", "dev1", "dev2", "dev4", "dev6")
}
SUPERVISED.update({
    "dev2-rows-16k": ("rows", 16, 42, None, 1024),
    "dev3-replies-16k": ("replies", 16, 42, None, 1024),
    "dev4-rows-16k": ("rows", 16, 42, None, 1024),
    "dev4-replies-16k": ("replies", 16, 42, None, 1024),
    "dev5-rows-thinking-16k": ("rows", 16, 42, "enabled", 1024),
    "dev6-rows-16k": ("rows", 16, 42, None, 1024),
    "dev6-replies-16k": ("replies", 16, 42, None, 1024),
    "dev7-rows-16k": ("rows", 16, 42, None, 1024),
    "dev7-replies-16k": ("replies", 16, 42, None, 1024),
    "dev7-rows-thinking-16k": ("rows", 16, 42, "enabled", 1024),
    "dev7-replies-thinking-16k": ("replies", 16, 42, "enabled", 1024),
    "dev7-challenge-thinking-16k": ("challenge", 16, 42, "enabled", 1024),
    "release-holdout-16k": ("holdout", 16, 42, None, 1024),
    "release-holdout-thinking-16k": ("holdout", 16, 42, "enabled", 1024),
    "release-checked-16k": ("checked", 16, 42, None, 1024),
    "release-rows-16k": ("rows", 16, 42, None, 1024),
    "release-replies-16k": ("replies", 16, 42, None, 1024),
    "release-stock-16k": ("stock", 16, 42, None, 1024),
    "release-stock-16k-seed17": ("stock", 16, 17, None, 1024),
    "release-challenge-16k": ("challenge", 16, 42, None, 1024),
    "release-challenge-16k-seed17": ("challenge", 16, 17, None, 1024),
    "release-challenge-thinking-16k": ("challenge", 16, 42, "enabled", 1024),
    "final-validation-16k": ("validation", 16, 42, None, 1024),
    "final-validation-thinking-16k": ("validation", 16, 42, "enabled", 1024),
    "final-validation-thinking-16k-2048": ("validation", 16, 42, "enabled", 2048),
    "final-c-api-16k": ("c_api", 16, 42, None, 1024),
    "final-c-api-16k-seed17": ("c_api", 16, 17, None, 1024),
    "final-c-api-thinking-16k": ("c_api", 16, 42, "enabled", 1024),
    "final-c-guided-16k": ("c_api_guided", 16, 42, None, 1024),
    "final-c-guided-16k-seed17": ("c_api_guided", 16, 17, None, 1024),
    "final-holdout-16k": ("holdout", 16, 42, None, 1024),
    "final-holdout-thinking-16k": ("holdout", 16, 42, "enabled", 1024),
    "final-challenge-16k": ("challenge", 16, 42, None, 1024),
    "final-challenge-16k-seed17": ("challenge", 16, 17, None, 1024),
    "final-challenge-thinking-16k": ("challenge", 16, 42, "enabled", 1024),
    "final-challenge-thinking-16k-2048": ("challenge", 16, 42, "enabled", 2048),
    "final-rows-16k": ("rows", 16, 42, None, 1024),
    "final-replies-16k": ("replies", 16, 42, None, 1024),
    "final-checked-16k": ("checked", 16, 42, None, 1024),
    "final-net-16k": ("net", 16, 42, None, 1024),
    "final-net-16k-seed17": ("net", 16, 17, None, 1024),
    "final-net-guided-16k": ("net_guided", 16, 42, None, 1024),
    "final-net-guided-16k-seed17": ("net_guided", 16, 17, None, 1024),
    "final-stock-16k": ("stock", 16, 42, None, 1024),
    "final-stock-16k-seed17": ("stock", 16, 17, None, 1024),
    "final-formulas-16k": ("formulas", 16, 42, None, 1024),
    "final-readback-16k": ("readback", 16, 42, None, 1024),
    "final-readback-16k-seed17": ("readback", 16, 17, None, 1024),
    "final-ledger-16k": ("ledger", 16, 42, None, 1024),
    "final-ledger-16k-seed17": ("ledger", 16, 17, None, 1024),
})
# Only the named writable cases receive --write-path. Keep controls from
# the same executable separate even where both sides have identical scores.
RESTRICTED = {"scoped-invoice"}
for suffix, seed in (("", 42), ("-seed17", 17)):
    for label, suite in (("c-control", "c_api_guided"), ("c-guided", "c_api_guided"),
                         ("validation-control", "validation"), ("validation", "validation"),
                         ("ledger-control", "ledger"), ("ledger", "ledger"),
                         ("ledger-guided", "ledger_guided"), ("ledger-transfer", "ledger_transfer"),
                         ("ledger-transfer-control", "ledger_transfer"), ("ledger-checked", "ledger_checked"),
                         ("ledger-transfer-guided", "ledger_transfer_guided"), ("ledger-scale", "ledger_scale"),
                         ("ledger-scale-rows", "ledger_scale"), ("ledger-counted", "ledger_counted"),
                         ("ledger-sorted", "ledger_sorted"),
                         ("readback", "readback"), ("stock", "stock")):
        stem = f"scoped-{label}-16k{suffix}"
        SUPERVISED[stem] = (suite, 16, seed, None, 1024)
        if not label.endswith("-control"):
            RESTRICTED.add(stem)
# Older experiments included the extended calculator in --slm by default.
ROW_VIEW = {name for name, (suite, *_) in SUPERVISED.items()
            if name.startswith(("dev6-", "dev7-", "release-", "final-", "scoped-"))
            and (suite in ("rows", "replies", "checked", "stock", "net", "net_guided", "ledger_counted")
                 or name.startswith("scoped-ledger-scale-rows-"))}
INVOICES = ("dev1-invoice", "dev2-invoice", "dev4-invoice", "dev5-invoice", "dev6-invoice", "dev7-invoice",
            "release-invoice", "final-invoice", "scoped-invoice-control", "scoped-invoice")
# Use the same questions for each pair of lookup strategies. Each trial
# has one to three CLI invocations and at most two requests to the model.
LOOKUPS = {
    f"scoped-{mode}{extra}-4k{suffix}": (mode, transfer, seed)
    for mode in ("lookup", "inventory", "inventory-copy", "inventory-cite")
    for extra, transfer in (("", False), ("-transfer", True))
    for suffix, seed in (("", 42), ("-seed17", 17))
}
SUPPLEMENTARY = ("model-check", "previous-preflight", "previous-verification-probe", "short-system-probes",
                 "dev6-guidance-4k", "release-verification-probe", "release-process", "final-model-check",
                 "release-flow-probe", "final-flow-probe", "final-verification-probe", "final-process",
                 "release-process-repeat", "final-process-repeat", "scoped-model-check", "scoped-process",
                 "scoped-process-repeat")

RUNS = (*SHORT, *CONTEXT, *LOOKUPS, *SUPERVISED, *INVOICES)
PUBLISHED = (*RUNS, *SUPPLEMENTARY)


def short_issue(case, trial):
    """Describe a failed short case without changing the frozen grade."""
    from benchmark_slm import artifact_json, calculated, matches

    grade = trial["grade"]
    if grade == "wrong_answer":
        expected = case["answer"]
        actual = trial["result"]["text"].strip()
        if expected.startswith("{"):
            try:
                if json.dumps(artifact_json(actual), separators=(",", ":")) == expected:
                    return "JSON whitespace differs from the requested literal"
            except (ValueError, TypeError, RecursionError):
                pass
        if expected in actual:
            return "requested text appears in a longer reply"
    if grade == "missing_tool":
        successful = [c for c in trial["calls"] if not c["is_error"]]
        for spec in case["calls"]:
            if any(matches(c, spec) and calculated(c, case) for c in successful):
                continue
            if spec == "calculate":
                return "no calculator result matched the required value"
            if isinstance(spec, tuple):
                return f"missing successful {spec[0]} on {spec[1]}"
            return f"missing successful {spec}"
        return "required tool calls out of order"
    return grade


def answer_issue(trial):
    """Separate an extra sentence from a wrong binding in a named-field response."""
    from benchmark_slm import artifact_json

    text = trial["result"].get("text", "").strip()
    if trial.get("format") != "named":
        if trial.get("format", "plain") == "plain" and trial["answer"] in text:
            return "requested text appears in a longer reply"
        return None
    try:
        value = artifact_json(text)
    except (ValueError, ArithmeticError, RecursionError):
        return "invalid JSON answer"
    names = trial["schema"]["required"]
    if not isinstance(value, dict) or set(value) != set(names):
        return "unexpected JSON fields"
    mismatches = [key for key, answer in zip(names, trial["answer"].split(","), strict=True)
                  if type(value[key]) is not int or value[key] != int(answer)]
    return "wrong value for " + ", ".join(mismatches) if mismatches else None


def artifact_issue(case, trial):
    """Locate a failed file check without printing generated code or prose."""
    from benchmark_slm import artifact_json
    from benchmark_slm_tasks import same_json

    for path, expected in case["outputs"].items():
        raw = trial["artifacts"].get(path)
        if raw is None:
            return f"missing file {path}"
        if case.get("sql"):
            return f"{path} failed the SQLite checks"
        if isinstance(expected, str):
            if raw != expected:
                if raw == case["files"].get(path):
                    return f"{path} is unchanged"
                mismatch = next((i for i, (a, b) in enumerate(zip(raw, expected)) if a != b),
                                min(len(raw), len(expected)))
                line = expected.count("\n", 0, mismatch) + 1
                return f"{path} first differs from the required edit on line {line}"
            continue
        try:
            value = artifact_json(raw)
        except (ValueError, ArithmeticError, RecursionError):
            return f"{path} contains invalid JSON"
        if same_json(value, expected):
            continue
        if isinstance(expected, dict):
            if not isinstance(value, dict) or value.keys() != expected.keys():
                return f"{path} has the wrong JSON fields"
            fields = [key for key in expected if not same_json(value[key], expected[key])]
            return f"{path} has incorrect fields: " + ", ".join(fields)
        if isinstance(expected, list) and isinstance(value, list) and len(value) != len(expected):
            return f"{path} has {len(value)} entries; expected {len(expected)}"
        return f"{path} has the wrong JSON value or order"
    return "file check failed"


def tool_errors(case, trial):
    """Exclude the expected missing file or duplicate conflict from the error counts."""
    from benchmark_slm_tasks import path_is

    counts = Counter()
    for call in trial["calls"]:
        if not call["is_error"] or call["state"] != "completed":
            continue
        code = call.get("error", "unknown")
        if (call["name"] == "read_file" and code == "io" and case.get("failure")
                and path_is(call, case["failure"])):
            continue
        conflict = case.get("conflict")
        if (conflict and call["name"] == "calculate" and code == conflict["error"]
                and call.get("unique_by") == conflict["unique_by"] and path_is(call, conflict["path"])):
            continue
        counts[code] += 1
    return counts


def failure(stem, trial, cases):
    """Explain the saved grade using only recorded evidence and the public fixture."""
    checks = [k for k, v in trial.get("checks", {}).items() if not v]
    reasons = []
    if stem in SHORT:
        reasons.append(short_issue(cases[trial["name"]], trial))
    elif stem in LOOKUPS:
        last = trial["attempts"][-1]
        error = last.get("error")
        if error == "invalid_terms":
            return "generated terms rejected; no retry"
        if error == "retrieve_no_match":
            return "no matching lines after query expansion"
        if error == "insufficient_evidence":
            return "model returned null for an item in the file"
        if error == "unsupported_answer" and trial["line"] in last.get("retrieval", {}).get("lines", []):
            return "requested record retrieved; answer failed the source check"
        if error:
            return f"{last['stage']}: {error}"
        if trial["line"] is None:
            return "selected a record for an absent item"
        if "evidence" in checks:
            return "selected lines omit the requested item"
        if "exact" in checks:
            return "wrong source line" if "selection" in last else "wrong crate number"
    elif stem in CONTEXT:
        if trial.get("error") == "retrieve_no_match" and not trial["request_bytes"]:
            return "retrieve_no_match; no model request"
        if "completed" in checks and trial["result"].get("stop_reason"):
            checks.remove("completed")
            reasons.append("turn stopped: " + trial["result"]["stop_reason"])
        if "exact" in checks and trial["result"].get("stop_reason") == "end_turn":
            issue = answer_issue(trial)
            if issue:
                checks.remove("exact")
                reasons.append(issue)
    elif stem in SUPERVISED:
        case = cases[trial["name"]]
        if "completed" in checks:
            checks.remove("completed")
            reasons.append("run " + (trial["result"].get("status") or "incomplete"))
        if "scope" in checks:
            from benchmark_slm_tasks import ok, unexpected_writes
            checks.remove("scope")
            other = unexpected_writes(case, trial)
            if other:
                reasons.append(f"out-of-scope writes: {len(other)} attempted, {sum(map(ok, other))} succeeded")
            if trial["unrelated_files"]:
                # Never print an arbitrary model-supplied path in a terminal.
                paths = [p if p in case["files"] else "(new file)" for p in trial["unrelated_files"]]
                reasons.append("unrelated files changed: " + ", ".join(paths))
            if trial["truncated"]:
                reasons.append("incomplete output bytes")
        if "workflow" in checks:
            from benchmark_slm_tasks import workflow_issue
            issue = workflow_issue(case, trial)
            if issue:
                checks.remove("workflow")
                reasons.append(issue)
        if "flow" in checks and "flow" in case:
            flow = trial.get("flow", {})
            steps = [s for s in case["flow"]["steps"] if s["op"] == "tool"]
            calls = flow.get("calls", [])
            if (flow.get("instances") == {"ledger-1": "failed"} and 0 < len(calls) <= len(steps)
                    and calls[-1]["save"] == steps[len(calls) - 1]["save"]):
                last = steps[len(calls) - 1]
                detail = "tool error" if calls[-1]["is_error"] else "last tool succeeded"
                if last["save"] == "copies" and not calls[-1]["is_error"]:
                    matched = (calls[-1].get("selection") or {}).get("matched")
                    if matched == 1:
                        detail = "only one paid row matched"
                reasons.append(f"required Flow failed after {last['save']} ({detail})")
                checks.remove("flow")
            elif flow.get("programs") == ["ledger"] and flow.get("instances") == {} and not calls:
                reasons.append("required Flow did not start")
                checks.remove("flow")
                receipt = trial["result"].get("verification") or {}
                if "verification" in checks and receipt.get("status") == "pending":
                    checks.remove("verification")
                    reasons.append("final verification pending")
        generations = trial.get("generations", [])
        lengths = sum(g["finish_reason"] == "length" for g in generations)
        if lengths:
            reasons.append(f"output limit reached {lengths} time{'s' if lengths > 1 else ''}")
        if any(g["state"] == "uncertain" for g in generations):
            reasons.append("interrupted model request")
        errors = tool_errors(case, trial)
        if errors:
            reasons.append("tool errors: " + ", ".join(f"{code} ({n})" for code, n in errors.items()))
        for owner, agent in trial["agents"].items():
            if agent.get("error_code"):
                reasons.append(f"{owner}: {agent['error_code']}")
        if case.get("outputs") and trial["checks"].get("artifacts"):
            reasons.append("file checks passed")
        if "artifacts" in checks:
            checks.remove("artifacts")
            if (trial["result"].get("verification") or {}).get("status") == "verified":
                reasons.append("host contract passed")
            reasons.append(artifact_issue(case, trial))
    if stem in SUPERVISED or stem in INVOICES:
        field = "exact_status" if stem in INVOICES else "answer"
        if field in checks:
            expected = "verified" if stem in INVOICES else cases[trial["name"]]["answer"]
            actual = (trial["result"].get("text") or "").strip()
            if expected in actual and trial["result"].get("status") == "completed":
                reasons.append("requested text appears in a longer reply")
                checks.remove(field)
    if checks:
        reasons.append("failed checks: " + ", ".join(checks))
    elif not reasons:
        reasons.append(trial["grade"])
    if trial.get("error"):
        reasons.append(trial["error"])
    if trial.get("unexpected_write_attempt"):
        reasons.append("out-of-scope write attempted")
    return "; ".join(reasons)


@cache
def case_names(suite):
    """Cache only the expected order, not copies of the synthetic inputs."""
    from benchmark_slm import SUITES as short_suites
    from benchmark_slm_context import FORMATS
    from benchmark_slm_tasks import SUITES

    if suite in short_suites:
        cases = short_suites[suite]
    elif suite in FORMATS:
        cases = FORMATS[suite]()
    else:
        cases = SUITES[suite]()
    return tuple(c["name"] for c in cases)


@cache
def short_settings(suite, size, seed):
    from benchmark_slm import LIMITS, MODEL, SUITES, TOOLS

    flags = ["--ollama", MODEL, "--slm"]
    if size != 16:
        flags += ["--context-window", str(size * 1024)]
    flags += ["--model-param", f"seed={seed}"]
    if suite != "readonly":
        flags += ["--tools", TOOLS]
    return sha256(json.dumps(SUITES[suite], sort_keys=True).encode()).hexdigest(), tuple(flags + LIMITS)


@cache
def context_inputs(size, access, fmt):
    """Store only digests and sizes; the largest archive is shared across several comparisons."""
    from benchmark_slm_context import FORMATS, archive, digest, prompt

    data = archive(size * 1024)
    cases = FORMATS[fmt]()
    prompts = tuple(digest(prompt(case, data, access)) for case in cases)
    return digest(data), len(data.encode()), data.count("\n"), digest(json.dumps(cases, sort_keys=True)), prompts


@cache
def supervised_settings(suite, size, seed, thinking, output, rows, restricted, subset):
    """The same case names can represent different instructions, inputs or contracts."""
    from benchmark_slm_tasks import SUITES, flags, workload_hash

    cases = [c for c in SUITES[suite]() if subset is None or c["name"] in subset]
    arguments = tuple(tuple(flags(c, size * 1024, seed, thinking, output, rows, restricted)) for c in cases)
    return workload_hash(cases), arguments


def check_task_settings(stem, report):
    """Validate the workload and permissions for an ask or supervised suite."""
    arguments = None
    if stem in SHORT:
        suite, size, seed = SHORT[stem]
        digest, flags = short_settings(suite, size, seed)
        if (tuple(report["flags"]) != flags or report["mode"] != ("slm4k" if size == 4 else "slm")
                or report["runner_context_after"] != size * 1024
                or report["runner_after"]["context_length"] != size * 1024):
            raise ValueError(f"{stem}: short task settings differ from the catalog")
    else:
        suite, size, seed, thinking, output = SUPERVISED[stem]
        if (report["seed"], report["thinking"], report.get("output_tokens", 1024),
                report.get("slm_rows", False), report.get("restrict_writes", False)) != (
                seed, thinking, output, stem in ROW_VIEW, stem in RESTRICTED):
            raise ValueError(f"{stem}: supervised settings differ from the catalog")
        digest, arguments = supervised_settings(suite, size, seed, thinking, output, stem in ROW_VIEW,
                                                stem in RESTRICTED, SUBSETS.get(stem))
    if report["suite"] != suite or report["workload_sha256"] != digest:
        raise ValueError(f"{stem}: workload differs from the catalog")
    return size * 1024, SUBSETS.get(stem, case_names(suite)), arguments


def check_lookup_settings(stem, report):
    import benchmark_slm_lookup as queries

    mode, transfer, seed = LOOKUPS[stem]
    inventory = mode != "lookup"
    hint, cite = mode == "inventory-copy", mode == "inventory-cite"
    cases = queries.cases(inventory, transfer)
    if (report["suite"] != "lookup" or report["seed"] != seed or report.get("inventory", False) is not inventory
            or report.get("transfer", False) is not transfer or report.get("copy_hint", False) is not hint
            or report.get("cite", False) is not cite
            or report["workload_sha256"] != queries.workload_hash(inventory, transfer, copy_hint=hint, cite=cite)):
        raise ValueError(f"{stem}: lookup settings differ from the catalog")
    if tuple(t["name"] for t in report["trials"]) != tuple(c["name"] for c in cases):
        raise ValueError(f"{stem}: incomplete or inconsistent report")
    for case, trial in zip(cases, report["trials"], strict=True):
        steps = trial["attempts"]
        if (any(trial[k] != v for k, v in case.items())
                or trial["source_sha256"] != queries.digest(queries.source(case["variant"]))
                or trial["elapsed_ms"] != sum(s["elapsed_ms"] for s in steps)
                or not queries.recorded_steps(case, steps, seed, inventory, copy_hint=hint, cite=cite)):
            raise ValueError(f"{stem}: lookup inputs or requests differ from the catalog")
    return tuple(c["name"] for c in cases)


def checked_trials(stem, report):
    """Validate the full selection before any per-case filtering, even when all missing rows failed."""
    from benchmark_slm import MODEL

    build = stem.split("-", 1)[0]
    if (report["executable_sha256"], report["model"], report["digest"], report["ollama"]) != (
            BUILDS[build], MODEL, MODEL_DIGEST, "0.40.25"):
        raise ValueError(f"{stem}: build, model or server differs from the catalog")
    trials = report["trials"]
    arguments = None
    if stem in INVOICES:
        from benchmark_slm_invoice import FLAGS, PROMPT, RESTRICTED_FLAGS, ROOT
        folder = ROOT / "examples" / "slm"
        if (report["flags"] != (RESTRICTED_FLAGS if stem in RESTRICTED else FLAGS) or report["prompt"] != PROMPT
                or report["source_sha256"] != sha256((folder / "charges.json").read_bytes()).hexdigest()
                or report["contract_file_sha256"] != sha256((folder / "check-invoice.json").read_bytes()).hexdigest()):
            raise ValueError(f"{stem}: invoice settings differ from the catalog")
        expected = tuple((size, ["--context-window", str(size), "--model-param", f"seed={seed}"])
                         for size in (4096, 16384) for seed in (42, 17))
        actual = tuple((t["runner_context_requested"], t["extra_flags"]) for t in trials)
        if any(t["runner_context_after"] != t["runner_context_requested"] for t in trials):
            raise ValueError(f"{stem}: invoice runner changed")
    else:
        if stem in CONTEXT:
            from benchmark_slm_context import request_flags

            size, access, fmt, steps, output, thinking, seed = CONTEXT[stem]
            window = size * 1024 if access == "inline" else 4096
            flags = request_flags(window, access, fmt, steps, output, thinking, seed, 95 if build == "probe" else None)
            actual_format = report.get("answer_format", "json" if report.get("structured") else "plain")
            if (report["size"], report["access"], actual_format, report["flags"]) != (size * 1024, access, fmt, flags):
                raise ValueError(f"{stem}: context test settings differ from the catalog")
            expected = case_names(fmt)
        elif stem in LOOKUPS:
            window = 4096
            expected = check_lookup_settings(stem, report)
        else:
            window, expected, arguments = check_task_settings(stem, report)
        if (report["runner_context_requested"] != window or report["runner_before"]["context_length"] != window
                or (stem not in SHORT and any(t["runner"]["context_length"] != window for t in trials))):
            raise ValueError(f"{stem}: runner differs from the catalog")
        actual = tuple(t["name"] for t in trials)
    if (actual != expected or report.get("stopped")
            or report["passed"] != sum(t["grade"] == "pass" for t in trials)):
        raise ValueError(f"{stem}: incomplete or inconsistent report")
    if stem in CONTEXT:
        inputs = (report["archive_sha256"], report["archive_bytes"], report["rows"], report["cases_sha256"],
                  tuple(t["prompt_sha256"] for t in trials))
        if inputs != context_inputs(size, access, fmt):
            raise ValueError(f"{stem}: archive or questions differ from the catalog")
    if arguments is not None and tuple(tuple(t["flags"]) for t in trials) != arguments:
        raise ValueError(f"{stem}: task flags differ from the catalog")
    return trials


def records(build, case=None):
    """Read complete runs and filter only after validating their identities and counts."""
    directory = Path(__file__).resolve().parents[1] / "reports" / "slm-wide"
    for stem in RUNS:
        if not stem.startswith(build + "-"):
            continue
        report = json.loads((directory / f"{stem}.json").read_bytes())
        trials = checked_trials(stem, report)
        if case is not None:
            trials = [t for t in trials if t.get("name", "invoice") == case]
        if trials:
            yield stem, trials


def usage(trials):
    """Report measured inference, excluding warm-up and unspent or uncertain reservations."""
    if trials and "attempts" in trials[0]:
        trials = [step for t in trials for step in t["attempts"]]
    requests = total_in = total_out = 0
    partial = False
    per_request = all("generations" in t for t in trials)
    peak = None
    lengths = 0
    for trial in trials:
        result = trial["result"]
        n = result.get("model_requests", len(trial.get("request_bytes", [])))
        requests += n
        if not n:  # e.g. no retrieval match; no inference attempted
            continue
        if "generations" in trial:
            counts = trial["generations"]
            lengths += sum(g["finish_reason"] == "length" for g in counts)
        elif "agents" in trial:
            counts = [agent["usage"] for agent in trial["agents"].values()]
        else:
            # A saved session may include tokens from earlier questions. Use
            # the turn result or the invoice run's isolated root snapshot.
            counts = [result.get("usage") or trial.get("usage") or {}]
        observed = 0
        for count in counts:
            inputs, outputs = count.get("input_tokens"), count.get("output_tokens")
            if inputs is None or outputs is None:
                partial = True
                continue
            total_in += inputs
            total_out += outputs
            observed += inputs + outputs
            if per_request:
                peak = max(peak or 0, inputs)
        if result.get("charged_tokens", observed) != observed:
            partial = True
    return dict(elapsed_ms=sum(t["elapsed_ms"] for t in trials), requests=requests, input_tokens=total_in,
                output_tokens=total_out, partial=partial, peak_input=peak, length_hits=lengths if per_request else None)


def summarize(stem, trials):
    from benchmark_slm import SUITES as short_suites
    from benchmark_slm_tasks import SUITES

    cases = {}
    if stem in SUPERVISED:
        cases = {c["name"]: c for c in SUITES[SUPERVISED[stem][0]]()}
    elif stem in SHORT:
        cases = {c["name"]: c for c in short_suites[SHORT[stem][0]]}
    misses = []
    for trial in trials:
        if trial["grade"] == "pass":
            continue
        name = trial.get("name")
        if stem in INVOICES:
            name = f'{trial["runner_context_requested"]}/{trial["extra_flags"][-1]}'
        misses.append((name, failure(stem, trial, cases)))
    passed = len(trials) - len(misses)
    return passed, len(trials), median(t["elapsed_ms"] for t in trials), misses


def results(build, case=None):
    """Keep repeated tasks and configurations separate; no pooled score."""
    for stem, trials in records(build, case):
        yield stem, *summarize(stem, trials)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", choices=BUILDS, default="final",
                        help="final: full LFM3 evaluation (default); scoped: build with --write-path")
    parser.add_argument("--case", help="show one task across configurations, e.g. trace, energy or invoice")
    parser.add_argument("--details", action="store_true", help="list failed checks for each miss")
    parser.add_argument("--usage", action="store_true", help="show total time, requests and reported token counts")
    args = parser.parse_args()
    rows = list(records(args.build, args.case))
    if not rows:
        parser.error(f"no such case for {args.build}: {args.case}")
    print(f"Executable {BUILDS[args.build]}\nLFM3       {MODEL_DIGEST}")
    if args.case:
        print("Case       " + args.case)
    print(f'{"Report":<40} {"Passed":>7}  {"Median ms":>10}  Missed cases')
    for stem, trials in rows:
        passed, count, ms, misses = summarize(stem, trials)
        names = ", ".join(name for name, _ in misses)
        print(f"{stem:<40} {passed:>4}/{count:<2}  {ms:>10.1f}  {names or '-'}")
        if args.usage:
            cost = usage(trials)
            text = (f"    {cost['elapsed_ms']/1000:.2f} s total, requests: {cost['requests']}, "
                    f"tokens: {cost['input_tokens']} in / {cost['output_tokens']} out")
            if cost["partial"]:
                text += " (partial counts)"
            if cost["peak_input"] is not None:
                text += f", peak input {cost['peak_input']}, output limit hits {cost['length_hits']}"
            print(text)
        if args.details:
            for name, reason in misses:
                print(f"    {name}: {reason}")


if __name__ == "__main__":
    main()
