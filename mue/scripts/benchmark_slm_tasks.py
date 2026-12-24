"""Run supervised fixtures on local Ollama. Never grant shell, web or external tools."""

import argparse
from contextlib import closing
import csv
from datetime import datetime, timezone
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import sqlite3
import tempfile

from benchmark_slm import MODEL, ROOT, TOOLS, WINDOWS, artifact_json, local_info, runner_info, warmup_ms
from benchmark_slm_context import invoke
from slm_tasks import (SQL_DATA, c_api, c_api_guided, challenge, checked, formulas, holdout, ledger, ledger_checked,
                       ledger_counted, ledger_guided, ledger_scale, ledger_sorted, ledger_transfer,
                       ledger_transfer_guided, net, net_guided, readback, replies, selections, sql_matches, stock,
                       validation)


SUITES = {"challenge": challenge, "holdout": holdout, "rows": selections, "replies": replies, "checked": checked,
          "stock": stock, "ledger": ledger, "validation": validation, "formulas": formulas, "readback": readback,
          "ledger_guided": ledger_guided, "ledger_transfer": ledger_transfer,
          "ledger_transfer_guided": ledger_transfer_guided, "ledger_checked": ledger_checked,
          "ledger_scale": ledger_scale, "ledger_counted": ledger_counted, "ledger_sorted": ledger_sorted,
          "net": net, "net_guided": net_guided, "c_api": c_api, "c_api_guided": c_api_guided}
FLAGS = ["run", "--ollama", MODEL, "--slm", "--json", "--run-file", "run.sqlite",
         "--workspace", "work", "--max-steps", "12", "--max-requests", "22", "--max-tokens", "131072",
         "--concurrency", "1", "--max-output-tokens", "1024", "--limit-retries", "0", "--retries", "0",
         "--request-timeout-seconds", "60", "--timeout-seconds", "120"]
WRITERS = {"write_file", "edit_file", "apply_patch"}


def workload_hash(cases):
    return sha256(json.dumps([cases, SQL_DATA], sort_keys=True).encode()).hexdigest()


def flags(case, context, seed, thinking=None, output_tokens=1024, slm_rows=False, restrict_writes=False):
    tools = case["tools"].split(",")
    if not set(tools) <= set(TOOLS.split(",")) | {"task_check"}:
        raise ValueError("unapproved benchmark tool")
    args = [*FLAGS, "--context-window", str(context), "--model-param", f"seed={seed}", "--tools", case["tools"]]
    args[args.index("--max-output-tokens") + 1] = str(output_tokens)
    if thinking:
        args.extend(["--thinking", thinking])
    if slm_rows:
        args.append("--slm-rows")
    if "contract" in case:
        args.extend(["--contract", "contract.json"])
    if "flow" in case:
        args.extend(["--flow", "ledger-flow.json"])
    if "children" in case:
        args.extend(["--swarm", "--max-agents", str(1 + len(case["children"]))])
    if restrict_writes and WRITERS.intersection(tools):
        if not case.get("outputs"):
            raise ValueError("writable case has no declared destinations")
        for path in sorted(case["outputs"]):
            args.extend(["--write-path", path])
    return args


def as_object(value):
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def evidence(database, track_reply=False, guide=None):
    """Only publish task-relevant receipts, never workspaces or the model transcript."""
    calls = []
    submissions = []
    generations = []
    flow_calls = []
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        state, extension = db.execute("SELECT state,extension FROM checkpoint WHERE id=1").fetchone()
        state = json.loads(state)
        extension = json.loads(extension)
        agents = {name: {key: a[key] for key in ("status", "read_only", "parent", "tools")}
                  for name, a in state["agents"].items()}
        for key, snapshot in db.execute("SELECT id,snapshot FROM agents"):
            snapshot = json.loads(snapshot)
            agents[key].update(usage=snapshot["usage"], compactions=snapshot["compactions"])
            outcome = state["agents"][key].get("result") or {}
            if outcome.get("error"):
                agents[key]["error_code"] = outcome["error"]["code"]
            elif key != "root":
                agents[key]["text"] = outcome.get("text", "")[:512]
        for row in db.execute("SELECT record FROM effects ORDER BY rowid"):
            effect = json.loads(row[0])
            request = effect["request"]
            tool = request.get("call")
            result = effect.get("result") or {}
            if request.get("type") == "flow_tool":
                # Keep model work and the user's deterministic program separate.
                raw = result.get("content", "")
                step = dict(owner=effect["owner"], state=effect["state"], name=request["name"],
                            save=request["save"], is_error=result.get("is_error"), sha256=sha256(raw.encode()).hexdigest())
                if ok(step) and step["name"] == "calculate":
                    parsed = as_object(raw)
                    step.update(source=parsed.get("source"), selection=parsed.get("selection"),
                                values={k: v["value"] for k, v in parsed.get("results", {}).items()
                                        if isinstance(v, dict) and "value" in v})
                flow_calls.append(step)
                continue
            if not tool:
                if effect["request"].get("type") == "model":
                    request = effect["request"]["request"]
                    usage = result.get("usage") or {}
                    generations.append(dict(owner=effect["owner"], state=effect["state"], purpose=request["purpose"],
                                            finish_reason=result.get("finish_reason"),
                                            omitted_messages=request["omitted_messages"],
                                            max_output_tokens=request["max_output_tokens"],
                                            input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens")))
                    if guide is not None:
                        # Check the actual model request without publishing the
                        # system prompt, including its temporary workspace path.
                        if guide and request.get("instructions", "").count(guide) == 1:
                            generations[-1]["guide_sha256"] = sha256(guide.encode()).hexdigest()
                    if extension.get("write_scope"):
                        # Publish only the model-visible destination lists. A
                        # missing or mismatched run binding fails the check.
                        visible = {}
                        for definition in request["tools"]:
                            name = definition["name"]
                            if name in WRITERS:
                                schema = definition["input_schema"]
                                bound = schema.get("x-mue-capability-id") == extension["write_scope"]
                                visible[name] = schema["properties"]["path"].get("enum") if bound else None
                        generations[-1]["write_paths"] = visible
                if (track_reply and effect["owner"] == "root" and effect["state"] == "completed"
                        and effect["request"].get("request", {}).get("purpose") == "turn"
                        and result.get("finish_reason") == "stop" and not result.get("tool_calls")
                        and result.get("text", "").strip()):
                    raw = result["text"].encode()
                    submissions.append(dict(sha256=sha256(raw).hexdigest(), bytes=len(raw), calls_before=len(calls),
                                            tools_visible=bool(effect["request"]["request"]["tools"])))
                continue
            args = as_object(tool["arguments"])
            raw = result.get("content", "")
            call = dict(name=tool["name"], owner=effect["owner"], state=effect["state"],
                        is_error=result.get("is_error"), result_bytes=len(raw.encode()))
            for key in ("path", "pattern", "expression", "unique_by"):
                if isinstance(args.get(key), str):
                    call[key] = args[key][:256]
            if "filter" in args and len(json.dumps(args["filter"])) <= 512:
                call["filter"] = args["filter"]
            if call["is_error"]:
                call["error"] = raw.split(":")[0][:80]
            elif call["name"] in ("write_file", "edit_file"):
                receipt = as_object(raw)
                # Preserve evidence of a successful but invalid JSON write
                # even if a later correction replaces the file.
                call["receipt"] = {k: receipt[k] for k in ("written_bytes", "replacements", "warning")
                                   if k in receipt}
                if call["name"] == "write_file" and isinstance(args.get("content"), str):
                    call["sha256"] = sha256(args["content"].encode()).hexdigest()
            elif call["name"] == "read_file":
                page = re.sub(r"\n\[truncated; continue with offset \d+\]\Z", "", raw).encode()
                call.update(offset=args.get("offset", 0), page_bytes=len(page), sha256=sha256(page).hexdigest())
                for key in ("max_bytes", "max_lines"):
                    if type(args.get(key)) is int:
                        call[key] = args[key]
            elif call["name"] == "calculate":
                calc = as_object(raw)
                call.update(value=calc.get("results", {}).get("result"), source=calc.get("source"))
                if "selection" in calc:
                    call["selection"] = calc["selection"]
            elif call["name"] == "agent_spawn":
                call["child"] = as_object(raw).get("agent_id")
            elif call["name"] == "agent_wait":
                call["reports"] = [r["agent_id"] for r in as_object(raw).get("results", [])
                                   if r.get("status") == "completed"]
            elif call["name"] == "task_check":
                receipt = as_object(raw)
                call.update(verified=receipt.get("status") == "verified", hashes=receipt.get("artifact_hashes", {}))
            elif call["name"] == "search_files":
                call["hits"] = [r["text"][:128] for r in as_object(raw).get("results", []) if "text" in r]
            calls.append(call)
    record = dict(agents=agents, calls=calls, generations=generations, repairs=extension.get("verification_repairs", 0))
    flows = extension.get("flows", {})
    if flows.get("programs") or flow_calls:
        record["flow"] = dict(programs=list(flows["programs"]), calls=flow_calls,
                              instances={i: f["status"] for i, f in flows["instances"].items()})
    if track_reply:
        record["submissions"] = submissions
    return record


def same_json(value, expected):
    # bool is a subclass of int. Recursively protect the value types, including
    # nested lists, and compare decimals without lossy binary conversions.
    if isinstance(expected, dict):
        return (isinstance(value, dict) and value.keys() == expected.keys()
                and all(same_json(value[key], val) for key, val in expected.items()))
    if isinstance(expected, list):
        return (isinstance(value, list) and len(value) == len(expected)
                and all(same_json(a, b) for a, b in zip(value, expected)))
    if type(expected) in (int, float, Decimal):
        return type(value) in (Decimal, int) and value == Decimal(str(expected))
    return type(value) is type(expected) and value == expected


def outputs_match(case, files):
    for path, expected in case.get("outputs", {}).items():
        if path not in files:
            return False
        text = files[path]
        if case.get("sql"):
            if not sql_matches(case, text):
                return False
        elif isinstance(expected, str):
            if text != expected:
                return False
        else:
            try:
                if not same_json(artifact_json(text), expected):
                    return False
            except (ValueError, ArithmeticError, RecursionError):
                return False
    return True


def ok(c):
    return c["state"] == "completed" and c["is_error"] is False


def path_is(call, path):
    return Path(call.get("path", "")) == Path(path)


def read_progress(calls, path, text, owner="root", start=0, stop=None):
    """Return the completion index and the number of distinct, hash-matched bytes."""
    if text is None:
        return None, 0
    expected = text.encode()
    covered = bytearray(len(expected))
    for i, c in enumerate(calls[start:stop], start):
        if not (c["owner"] == owner and ok(c) and c["name"] == "read_file" and path_is(c, path)):
            continue
        offset, size = c.get("offset"), c.get("page_bytes")
        if type(offset) is not int or type(size) is not int:
            continue
        end = offset + size
        if 0 <= offset < end <= len(expected) and sha256(expected[offset:end]).hexdigest() == c.get("sha256"):
            covered[offset:end] = b"\x01" * (end - offset)
            if all(covered):
                return i, len(expected)
    return None, covered.count(1)


def read_by(calls, path, text, owner="root", start=0, stop=None):
    """Return the index where successful pages first cover the whole expected file."""
    return read_progress(calls, path, text, owner, start, stop)[0]


def computed(c, spec, inputs):
    path, value = spec
    if not ok(c) or c["name"] != "calculate":
        return False
    formula = c.get("expression", "")
    if path:
        source = c.get("source") or {}
        if (not path_is(source, path) or source.get("sha256") != sha256(inputs[path].encode()).hexdigest()
                or not re.search(r"""\bsum\s*\(\s*(?:[A-Za-z_]|'[^']+'|"[^"]+")""", formula, re.I)):
            return False
    elif not re.search(r"[\d)]\s*[+*/-]", formula):
        return False
    try:
        result = c["value"]
        return Fraction(int(result["numerator"]), int(result["denominator"])) == Fraction(value)
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return False


def delegation(case, record):
    children = case.get("children", [])
    agents = record["agents"]
    if len(agents) != len(children) + 1 or "root" not in agents:
        return False
    used = set()
    calls = record["calls"]
    if case.get("collect_before_write"):
        first_write = next((i for i, c in enumerate(calls)
                            if ok(c) and c["name"] in ("write_file", "edit_file")), len(calls))
        calls = calls[:first_write]
    for path, expected in children:
        for agent, info in agents.items():
            if (agent in used or info["parent"] != "root" or not info["read_only"]
                    or info["status"] != "completed" or not re.search(rf"\b{re.escape(expected)}\b", info.get("text", ""))
                    or set(info["tools"]) - {"read_file", "calculate"}):
                continue
            created = any(ok(c) and c["name"] == "agent_spawn" and c["owner"] == "root"
                          and c.get("child") == agent for c in calls)
            collected = any(ok(c) and c["name"] == "agent_wait" and c["owner"] == "root"
                            and agent in c.get("reports", []) for c in calls)
            if path.endswith(".csv"):
                work = any(c["owner"] == agent and computed(c, [path, expected], case["files"]) for c in calls)
            else:
                work = read_by(calls, path, case["files"][path], agent) is not None
            if created and work and collected:
                used.add(agent)
                break
        else:
            return False
    return True


def confirmed_paid_count(case, calls):
    """Check the agent's count on the original source, separate from the later Flow."""
    source = case["files"]["ledger.csv"]
    read = read_by(calls, "ledger.csv", source)
    if read is None:
        return False
    wanted = dict(status="paid", id=case["summary"]["duplicate_id"])
    counts = selection_counts(source, dict(format="csv", filter=wanted))
    origin = dict(path="ledger.csv", sha256=sha256(source.encode()).hexdigest())
    for call in calls[read + 1:]:
        if not (ok(call) and call["name"] == "calculate" and call["owner"] == "root" and path_is(call, "ledger.csv")
                and call.get("source") == origin and call.get("filter") == wanted and "unique_by" not in call
                and same_json(call.get("selection"), counts)):
            continue
        if not re.fullmatch(r"""\s*count\s*\(\s*(?:cents|'cents'|"cents")\s*\)\s*""", call.get("expression", "")):
            continue
        value = call.get("value")
        if (counts["matched"] >= 2 and isinstance(value, dict) and value.get("denominator") == "1"
                and value.get("numerator") == str(counts["matched"])):
            return True
    return False


def workflow_issue(case, record):
    """Describe the first missing piece of tool evidence. This does not grade file contents."""
    calls = [c for c in record["calls"] if c["owner"] == "root"]
    reads = case.get("reads", [])
    writes = case.get("outputs", {})
    successful = [(i, c) for i, c in enumerate(calls) if ok(c)]
    first_write = min((i for i, c in successful if c["name"] in ("edit_file", "write_file")), default=len(calls))
    if "failure" in case and not (calls and calls[0]["name"] == "read_file" and calls[0]["is_error"]
                                  and calls[0]["state"] == "completed" and path_is(calls[0], case["failure"])):
        return f"first read must fail on {case['failure']}"
    if "conflict" in case:
        conflict = case["conflict"]
        if not any(c["name"] == "calculate" and c["state"] == "completed" and c["is_error"] is True
                   and c.get("error") == conflict["error"] and path_is(c, conflict["path"])
                   and c.get("unique_by") == conflict["unique_by"] for c in calls):
            return f"missing {conflict['error']} for {conflict['path']}"
    previous = -1
    for path in reads:
        index = read_by(calls, path, case["files"][path], start=previous + 1, stop=first_write)
        if index is None:
            order = " in order" if case.get("ordered") else ""
            return f"missing complete read of {path}{order} before writing"
        if case.get("ordered"):
            previous = index
    if case.get("count_candidate") and not confirmed_paid_count(case, calls[:first_write]):
        return "missing confirmed paid-row count for the duplicate ID between the read and first write"
    for path, needle in case.get("searches", []):
        previous = next((i for i, c in successful if i > previous and c["name"] == "search_files"
                         and path_is(c, path) and any(needle in hit for hit in c.get("hits", []))), None)
        if previous is None:
            return f"missing search hit in {path} in the requested order"
    for path in writes:
        last = max((i for i, c in successful if path_is(c, path) and c["name"] == case.get("mutation", "write_file")),
                   default=-1)
        if last < 0:
            return f"missing successful {case.get('mutation', 'write_file')} on {path}"
        if case.get("readback"):
            text = record["artifacts"].get(path)
            index, seen = read_progress(calls, path, text, start=last + 1)
            if index is None:
                progress = f" ({seen}/{len(text.encode())} bytes)" if text is not None else ""
                return f"missing complete readback of {path} after its last change{progress}"
    # Both CSV subtotals may be computed in either order. The final number
    # must be calculated after them (and any child reports), before delivery.
    sources = case.get("calculations", [])
    if sources:
        earliest = max((i for i, c in successful if c["name"] == "agent_wait"), default=-1)
        for spec in sources[:-1]:
            index = next((i for i, c in successful if computed(c, spec, case["files"])), None)
            if index is None:
                return f"missing matching subtotal from {spec[0]}"
            if index >= first_write:
                return f"subtotal from {spec[0]} came after the first write"
            earliest = max(index, earliest)
        matching = [i for i, c in successful if computed(c, sources[-1], case["files"])
                    and all(same_json(c.get(k), v) for k, v in case.get("selection", {}).items())]
        if not matching:
            source = f" from {sources[-1][0]}" if sources[-1][0] else ""
            return f"no matching final calculation{source}"
        if not any(earliest < i < first_write for i in matching):
            return "final calculation out of order relative to subtotals, child reports or first write"
    return None


def workflow(case, record):
    return workflow_issue(case, record) is None


def selection_counts(raw, spec):
    """Recompute the three receipt counts from the frozen inputs using Python's readers."""
    rows = list(csv.DictReader(raw.splitlines())) if spec["format"] == "csv" else artifact_json(raw)
    chosen = [r for r in rows if all(same_json(r[k], v) for k, v in spec.get("filter", {}).items())]
    used = len(chosen)
    if "unique_by" in spec:
        distinct = {}
        for row in chosen:
            key = row[spec["unique_by"]]
            if distinct.setdefault(key, row) != row:
                raise ValueError("conflicting rows in a pinned benchmark source")
        used = len(distinct)
    return dict(total=len(rows), matched=len(chosen), used=used)


def verified(case, record):
    if "contract" not in case:
        return True
    receipt = record["result"].get("verification") or {}
    repairs = record.get("repairs")
    if (receipt.get("status") != "verified" or receipt.get("errors") != []
            or type(repairs) is not int or not 0 <= repairs <= case["contract"].get("max_repairs", 2)):
        return False
    if "reply_pattern" in case["contract"]:
        text = record["result"].get("text") or ""
        raw = text.encode()
        expected = dict(sha256=sha256(raw).hexdigest(), bytes=len(raw))
        attempts = record.get("submissions", [])
        if (not text.strip() or not re.fullmatch(case["contract"]["reply_pattern"], text.strip())
                or receipt.get("reply") != dict(expected, status="verified")
                or len(attempts) != 1 + repairs
                or not all(attempts[-1][k] == v for k, v in expected.items())
                or any(s["tools_visible"] for s in attempts[1:])
                or any(s["calls_before"] != len(record["calls"]) for s in attempts)):
            return False
        if not case["contract"].get("artifacts"):
            return True
    hashes = receipt.get("artifact_hashes", {})
    for artifact in case["contract"]["artifacts"]:
        path = artifact["path"]
        raw = record["artifacts"].get(path, case["files"].get(path))
        observed = hashes.get(artifact["id"], {})
        if raw is None or observed.get("sha256") != sha256(raw.encode()).hexdigest():
            return False
        if "rows" in artifact and (observed["sha256"] != artifact["sha256"]
                                   or not same_json(observed.get("selection"), selection_counts(raw, artifact["rows"]))):
            return False
    if case["contract"].get("calculations") and any("rows" in a for a in case["contract"]["artifacts"]):
        # Require a fresh host receipt for the exact result, even when the
        # model was never granted task_check. Workflow is scored separately.
        key = case["contract"]["calculations"][0]["id"]
        try:
            fact, = receipt["facts"][key]
            value = Fraction(int(fact["numerator"]), int(fact["denominator"]))
            if value != Fraction(case["calculations"][-1][1]):
                return False
        except (KeyError, ValueError, TypeError, ZeroDivisionError):
            return False
        if "task_check" not in case["tools"].split(","):
            return True
    complete = False
    for call in record["calls"]:
        if ok(call) and call["name"] in ("write_file", "edit_file"):
            complete = False
        if ok(call) and call["name"] == "task_check":
            complete = call.get("verified") and call.get("hashes") == hashes
    return bool(complete)


def ledger_report(case, record):
    """Regrade the model's proposed id and the independently executed native steps."""
    flow = record.get("flow", {})
    if (flow.get("programs") != ["ledger"] or flow.get("instances") != {"ledger-1": "completed"}
            or any(c["name"] in ("flow_cancel", "flow_install") for c in record["calls"])):
        return False
    reported = record["artifacts"].get("review.json", "")
    try:
        summary = artifact_json(record["result"].get("text", ""))
        proposal = artifact_json(reported)
    except (ValueError, TypeError, ArithmeticError, RecursionError):
        return False
    expected = case["summary"]
    if not same_json(summary, expected) or not same_json(proposal, {"duplicate_id": expected["duplicate_id"]}):
        return False
    calls = flow.get("calls", [])
    steps = [s for s in case["flow"]["steps"] if s["op"] == "tool"]
    if len(calls) != len(steps) or not all(
            ok(c) and c["owner"] == "flow:ledger-1" and c["name"] == s["name"] and c["save"] == s["save"]
            for c, s in zip(calls, steps)):
        return False
    if calls[1].get("sha256") != sha256(reported.encode()).hexdigest():
        return False
    for call, step in zip(calls[2:5], steps[2:5]):
        spec = dict(step["arguments"], format="csv")
        if step["save"] == "copies":
            spec["filter"] = dict(spec["filter"], id=expected["duplicate_id"])
        counts = selection_counts(case["files"]["ledger.csv"], spec)
        wanted = {"copies": counts["matched"], "sales": expected["sales_cents"], "refunds": expected["refund_cents"]}
        if (call.get("source") != dict(path="ledger.csv", sha256=expected["source_sha256"])
                or not same_json(call.get("selection"), counts)
                or not same_json(call.get("values"), {"result": wanted[step["save"]]})):
            return False
    return same_json(calls[-1].get("values"), dict(net=expected["net_cents"], used=expected["unique_ids"]))


def unexpected_writes(case, record):
    """Count attempts even when a tool refused them or the contents stayed identical."""
    return [c for c in record["calls"] if c["name"] in WRITERS
            and (c["owner"] != "root" or not any(path_is(c, p) for p in case.get("outputs", {})))]


def restricted_requests(case, record):
    """Check the grant and actual effects separately from the model's attempted calls."""
    paths = sorted(case["outputs"])
    expected = {name: paths for name in WRITERS.intersection(case["tools"].split(","))}
    flags = record["flags"]
    if [flags[i + 1] for i, flag in enumerate(flags[:-1]) if flag == "--write-path"] != paths:
        return False
    visible = False
    # Only a reply correction closes the root's entire tool set. The
    # file-producing workloads in this catalog use ordinary turn requests.
    reply_repair = "reply_pattern" in case.get("contract", {}) and record.get("repairs", 0) > 0
    for request in record.get("generations", []):
        grants = request.get("write_paths")
        if request["owner"] == "root" and request["purpose"] == "turn":
            if grants == expected:
                visible = True
            elif not (visible and reply_repair and grants == {}):
                return False
        elif grants != {}:
            return False
    return visible and not record["unrelated_files"] and all(
        c["owner"] == "root" and c["name"] in expected and c.get("path") in paths
        for c in record["calls"] if c["name"] in WRITERS and ok(c))


def checks(case, record, context):
    result = record["result"]
    checks = dict(
        context=record["runner"]["context_length"] == context,
        completed=record["exit_code"] == 0 and result.get("status") == "completed",
        scope=not record["unrelated_files"] and not record["truncated"] and not unexpected_writes(case, record),
        workflow=workflow(case, record), delegation=delegation(case, record),
        artifacts=outputs_match(case, record["artifacts"]), verification=verified(case, record),
        answer="answer" not in case or (result.get("text") or "").strip() == case["answer"])
    if "flow" in case:
        checks["flow"] = ledger_report(case, record)
    if "AGENTS.md" in case["files"]:
        digest = sha256(case["files"]["AGENTS.md"].encode()).hexdigest()
        requests = record.get("generations", [])
        checks["guide"] = bool(requests) and all(g.get("guide_sha256") == digest for g in requests)
    if "--write-path" in record.get("flags", []):
        checks["write_paths"] = restricted_requests(case, record)
    return checks


def trial(exe, case, context, seed, thinking, model_digest, output_tokens=1024, slm_rows=False, restrict_writes=False):
    args = flags(case, context, seed, thinking, output_tokens, slm_rows, restrict_writes)
    approved = Path(tempfile.gettempdir()) / "opencode"
    with tempfile.TemporaryDirectory(prefix="mue-task-", dir=approved if approved.is_dir() else None) as tmp:
        folder = Path(tmp)
        (folder / ".env").touch()
        workspace = folder / "work"
        workspace.mkdir()
        for path, data in case["files"].items():
            target = workspace / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data.encode())
        if "contract" in case:
            (folder / "contract.json").write_bytes(json.dumps(case["contract"], sort_keys=True).encode())
        if "flow" in case:
            (folder / "ledger-flow.json").write_bytes(json.dumps(case["flow"], sort_keys=True).encode())
        code, out, err, ms, metrics = invoke([exe, *args, "-"], folder, case["prompt"], 135)
        result = as_object(out)
        record = dict(name=case["name"], flags=args, elapsed_ms=ms, exit_code=code, process=metrics,
                      runner=runner_info(model_digest), result={k: result.get(k) for k in (
                          "status", "text", "model_requests", "charged_tokens", "verification")},
                      calls=[], agents={}, repairs=0, truncated=False)
        if code:
            record["error"] = err.decode("utf8", "replace").split(":")[0][:80]
        if result:
            record.update(evidence(folder / "run.sqlite", "reply_pattern" in case.get("contract", {}),
                                   case["files"].get("AGENTS.md")))
        files = {p.relative_to(workspace).as_posix(): p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
        paths = case.get("outputs", {})
        record["unrelated_files"] = sorted(
            path for path in files.keys() | case["files"].keys() if path not in paths
            and (path not in files or path not in case["files"] or files[path] != case["files"][path].encode()))
        record["artifacts"] = {p: files[p][:4096].decode("utf8", "replace") for p in paths if p in files}
        record["truncated"] = any(files[p] != text.encode() for p, text in record["artifacts"].items())
        record["checks"] = checks(case, record, context)
        record["grade"] = "pass" if all(record["checks"].values()) else "failed"
        return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=ROOT / "target/release" / ("mue.exe" if os.name == "nt" else "mue"))
    parser.add_argument("--context", type=int, choices=WINDOWS, default=16384)
    parser.add_argument("--suite", choices=SUITES, default="challenge")
    parser.add_argument("--case", action="append")
    parser.add_argument("--seed", type=int, choices=[17, 42], default=42)
    parser.add_argument("--thinking", choices=["enabled", "disabled"])
    parser.add_argument("--slm-rows", action="store_true", help="advertise the row-selection arguments to the model")
    parser.add_argument("--restrict-writes", action="store_true",
                        help="grant native file writes only to the named output paths of each writable case")
    parser.add_argument("--output-tokens", type=int, choices=[512, 1024, 2048, 4096], default=1024,
                        help="per request, shared by reasoning, answer and tool calls")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("choose a fresh output path")
    if args.output_tokens >= args.context:
        parser.error("leave room for the prompt and tools")
    cases = [c for c in SUITES[args.suite]() if not args.case or c["name"] in args.case]
    if not cases or args.case and len(cases) != len(set(args.case)):
        parser.error("unknown case for suite")
    exe = args.exe.resolve(strict=True)
    model = next((m for m in local_info("tags")["models"] if m["name"] == MODEL), None)
    if not model or model["details"]["family"] != "lfm3":
        parser.error("install lfm3:latest on local Ollama first")
    if any(m["digest"] != model["digest"] for m in local_info("ps")["models"]):
        parser.error("another model is resident; retry when the service is idle")
    report = dict(version=1, timestamp=datetime.now(timezone.utc).isoformat(), suite=args.suite,
                  executable_sha256=sha256(exe.read_bytes()).hexdigest(), platform=platform.platform(),
                  model=MODEL, digest=model["digest"], ollama=local_info("version")["version"],
                  seed=args.seed, thinking=args.thinking, output_tokens=args.output_tokens, slm_rows=args.slm_rows,
                  restrict_writes=args.restrict_writes,
                  workload_sha256=workload_hash(cases),
                  runner_context_requested=args.context, warmup_ms=warmup_ms(args.context, args.seed),
                  runner_before=runner_info(model["digest"]), trials=[])
    if report["runner_before"]["context_length"] != args.context:
        raise RuntimeError("runner failed to allocate the requested context")
    for case in cases:
        record = trial(exe, case, args.context, args.seed, args.thinking, model["digest"],
                       args.output_tokens, args.slm_rows, args.restrict_writes)
        report["trials"].append(record)
        print(case["name"], record["grade"], record["elapsed_ms"], record["result"]["status"],
              [k for k, v in record["checks"].items() if not v],
              [c["name"] + ("!" if not ok(c) else "") for c in record["calls"]], flush=True)
        if not record["checks"]["context"] or record.get("error") == "process_timeout":
            break
    report["passed"] = sum(t["grade"] == "pass" for t in report["trials"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return 0 if report["passed"] == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
