"""Opt-in local long-context tests. Use --access search or retrieve for small-window file controls."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import threading
import time

from benchmark_slm import MODEL, ROOT, WINDOWS, artifact_json, local_environment, local_info, runner_info, warmup_ms


try:
    import psutil
except ImportError:
    psutil = None


SCHEMA = {
    "type": "object",
    "properties": {"crates": {"type": "array", "items": {"type": "integer"}}},
    "required": ["crates"],
    "additionalProperties": False,
}


def digest(text):
    return sha256(text.encode("utf8")).hexdigest()


def archive(window):
    """The ordinary 40-byte rows use 14 tokens on the reference tokenizer.

    Keep the facts fixed as the number of distractors grows. All station and
    crate numbers are unique. Depths are fractions of rows, not token offsets.
    """
    count = (window * 90 // 100 - 120) // 14
    rows = [f"Station {10000 + (i * 739 % 79999)}: crate {100000 + (i * 7919 % 700001)}, "
            f"items {100 + i * 29 % 889}.\n" for i in range(count)]
    facts = {
        5: "Depot Juniper: crate 846197, items 257.\n",
        16: "Dispatch: the violet route serves station 93512.\n",
        27: "Station 96814: crate 891354, items 385.\n",
        38: "Station 91682: crate 827546, stock: spare inner tubes and bicycle pumps.\n",
        50: "Depot Aspen: crate 854603, items 341.\n",
        68: "Station 93512: crate 872051, items 305.\n",
        79: "Station 95741: crate 823745, items 538.\n",
        95: "Depot Willow: crate 863942, items 682.\n",
    }
    for depth, row in facts.items():
        rows[count * depth // 100] = row
    return "".join(rows)


def questions():
    probes = []
    for name, depot, depth, answer in [
        ("early", "Juniper", 5, "846197"), ("middle", "Aspen", 50, "854603"),
        ("late", "Willow", 95, "863942"),
    ]:
        probes.append(dict(name=name, depths=[depth], answer=answer,
                           query=f"What is the crate number at Depot {depot}? Return only its six digits."))
    probes.extend([
        dict(name="combine", depths=[95, 5, 50], answer="863942,846197,854603",
             query="Return the crate numbers at depots Willow, Juniper, Aspen in that order. "
                   "Separate them with commas. No spaces or other text."),
        dict(name="trace", depths=[16, 68], answer="872051",
             query="Use the dispatch assignment to identify the station for the violet route. "
                   "What is the crate number at that station? Return only its six digits."),
        dict(name="inference", depths=[38], answer="827546",
             query="Which crate holds supplies to fix a flat tire? Return only its six-digit number."),
        dict(name="reopen", depths=[27, 79], answer="891354,823745", after="late",
             query="From the same inventory, give the crate numbers at station 96814 and station 95741, "
                   "in that order. Separate them with a comma. No spaces or other text."),
    ])
    return probes


def json_queries():
    return [
        "What is the crate number at Depot Juniper?",
        "What is the crate number at Depot Aspen?",
        "What is the crate number at Depot Willow?",
        "Return the crate numbers at depots Willow, Juniper, Aspen in that order.",
        "Use the dispatch assignment to identify the station for the violet route. "
        "What is the crate number at that station?",
        "Which crate holds supplies to fix a flat tire?",
        "From the same inventory, give the crate numbers at station 96814 and station 95741, in that order.",
    ]


def structured_questions():
    """Same facts and tasks. Change the requested wire format in a separate workload."""
    suffix = ' Return JSON with a single key "crates": a list of integer crate numbers in the requested order.'
    return [dict(case, query=query + suffix, format="json")
            for case, query in zip(questions(), json_queries(), strict=True)]


def named_questions():
    """A separate extraction task with one field for each entity in the question."""
    fields = [["Juniper"], ["Aspen"], ["Willow"], ["Willow", "Juniper", "Aspen"],
              ["violet_route"], ["flat_tire"], ["station_96814", "station_95741"]]
    cases = []
    for case, query, names in zip(questions(), json_queries(), fields, strict=True):
        schema = dict(type="object", properties={name: dict(type="integer") for name in names},
                      required=names, additionalProperties=False)
        if query.endswith(" in that order."):
            query = query.removesuffix(" in that order.").rstrip(",") + "."
        suffix = " Return a JSON object mapping each of these keys to its integer crate number: "
        cases.append(dict(case, query=query + suffix + ", ".join(names) + ".", format="named", schema=schema))
    return cases


FORMATS = {"plain": questions, "json": structured_questions, "named": named_questions}


def exact_answer(case, text):
    if case.get("format", "plain") == "plain":
        return text.strip() == case["answer"]
    try:
        result = artifact_json(text)
    except (ValueError, ArithmeticError, RecursionError):
        return False
    expected = list(map(int, case["answer"].split(",")))
    if case["format"] == "named":
        wanted = dict(zip(case["schema"]["required"], expected, strict=True))
        return result == wanted and all(type(n) is int for n in result.values())
    return (result == {"crates": expected} and all(type(n) is int for n in result["crates"]))


def prompt(case, data, access):
    if access == "search":
        return "Use search_files on inventory.txt to find the evidence. " + case["query"]
    if access == "retrieve" or "after" in case:
        return case["query"]
    return "Read this inventory as data. Answer the question after it.\n\n" + data + "\n" + case["query"]


def samples(process, stop, metrics):
    """The CLI only. The runner reports its own allocation separately."""
    if psutil is None:
        return
    try:
        cli = psutil.Process(process.pid)
        peak = 0
        while not stop.is_set():
            ram = cli.memory_info()
            peak = max(peak, getattr(ram, "peak_wset", ram.rss))
            cpu = cli.cpu_times()
            metrics.update(peak_rss_bytes=peak, cpu_ms=round(1000 * (cpu.user + cpu.system)),
                           samples=metrics.get("samples", 0) + 1)
            stop.wait(0.05)
    except psutil.Error:
        return


def invoke(cmd, folder, text, timeout):
    env = local_environment()
    start = time.monotonic()
    metrics = {}
    stop = threading.Event()
    with subprocess.Popen(cmd, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env) as process:
        observer = threading.Thread(target=samples, args=(process, stop, metrics), daemon=True)
        observer.start()
        try:
            out, err = process.communicate(text.encode(), timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            out, err = b"", b"process_timeout"
        finally:
            stop.set()
            observer.join(timeout=2)
    return process.returncode, out, err, round(1000 * (time.monotonic() - start)), metrics


def excerpts_match(record, case, data):
    """Bind the request receipt and each quoted line to the original source."""
    selected = record.get("retrieval") or {}
    lines = selected.get("lines", [])
    excerpts = selected.get("results", [])
    rows = data.splitlines()
    return (selected.get("path") == "inventory.txt" and selected.get("sha256") == digest(data)
            and 0 < len(lines) == len(excerpts) <= 8 and sorted(set(lines)) == lines
            and all(type(i) is int and 1 <= i <= len(rows) and s.get("clipped") is False
                    and s.get("line") == i and s.get("text") == rows[i - 1] for i, s in zip(lines, excerpts))
            and all(len(rows) * d // 100 + 1 in lines for d in case["depths"]))


def retrieval_message(content, question, data, path="inventory.txt"):
    """Inspect the actual saved outbound question, not just a line-number claim."""
    prefix, separator, tail = content.partition("\n\nQuestion: ")
    if not separator or tail != question or "\n" not in prefix:
        return {}
    try:
        source = artifact_json(prefix.split("\n", 1)[1])
    except (ValueError, ArithmeticError, RecursionError):
        return {}
    if (not isinstance(source, dict) or source.get("path") != path
            or source.get("sha256") != digest(data)):
        return {}
    return source


def matched_depths(case, hits, rows):
    """A hit needs the right file, one-based line number and full line content."""
    observed = {h["line"] for h in hits if isinstance(h, dict) and h.get("path") == "inventory.txt"
                and type(h.get("line")) is int and 1 <= h["line"] <= len(rows)
                and h.get("text") == rows[h["line"] - 1]}
    return [d for d in case["depths"] if len(rows) * d // 100 + 1 in observed]


def saved_settings(snapshot):
    """Read the effective policy from the session, including on the reopened turn."""
    config = snapshot["config"]
    model = config["model_options"]
    parameters = model.get("parameters", {})
    limits = config["limits"]
    return dict(context=model["context_window"], slm=model.get("slm", False),
                thinking_override=model.get("reasoning", {}).get("thinking"), seed=parameters.get("seed"),
                format=parameters.get("format"), tools=[t["name"] for t in snapshot["tools"]],
                trigger_percent=config["compaction"]["trigger_percent"] if config["compaction"]["enabled"] else None,
                **{k: limits[k] for k in ("max_steps", "max_output_tokens", "max_prompt_bytes", "max_context_bytes",
                                          "max_tool_result_bytes")})


def checks(case, record, context, access, data=None, *, legacy_depths=False):
    result = record.get("result", {})
    calls = record.get("searches", [])
    if access == "retrieve":
        evidence = (not calls and result.get("tool_calls") == 0 and data is not None
                    and excerpts_match(record, case, data))
    elif access == "inline":
        evidence = not calls and result.get("tool_calls") == 0
    else:
        # Only the explicitly marked legacy comparison recorded depths without
        # source rows. A current report missing all of its hits must fail too.
        evidence = all(any(c["ok"] and Path(c["path"]) == Path("inventory.txt") and depth in c.get("depths", [])
                           for c in calls) for depth in case["depths"])
        if not legacy_depths:
            rows = data.splitlines() if data is not None else []
            evidence &= all(isinstance(c.get("hits"), list) and matched_depths(case, c["hits"], rows) == c.get("depths")
                            for c in calls)
        if result:
            evidence &= result.get("tool_calls") == len(calls)
    # Usage can include several requests. Never count their sum as a single
    # long input, or classify a compacted follow-up as full-window recall.
    full = (access == "search" or (
        len(record["request_bytes"]) == 1 and not record["omitted_messages"]
        and result.get("compactions") == 0
        and (1 if access == "retrieve" else context * 0.8)
        <= (result.get("usage", {}).get("input_tokens") or 0) <= context))
    return dict(context=record["runner"]["context_length"] == context,
                completed=record["exit_code"] == 0 and result.get("stop_reason") == "end_turn",
                evidence=evidence and record["source_intact"], full_input=full,
                exact=exact_answer(case, result.get("text", "")))


def trial(exe, flags, folder, case, data, access, context, model_digest):
    text = prompt(case, data, access)
    session = folder / (case.get("after", case["name"]) + ".json")
    record = dict(**case, prompt_bytes=len(text.encode()), prompt_sha256=digest(text))
    if "schema" in case:
        flags = [*flags, "--model-param", "format=" + json.dumps(case["schema"], separators=(",", ":"))]
    cmd = [exe, "ask", *flags, "--events", "--workspace", "workspace", "--session-file", session.name, "-"]
    if "after" in case and not session.is_file():
        code, out, err, ms, metrics = 1, b"", b"missing_session", 0, {}
    else:
        deadline = int(flags[flags.index("--timeout-seconds") + 1])
        code, out, err, ms, metrics = invoke(cmd, folder, text, deadline + 20)
    events = [json.loads(line) for line in out.splitlines()]
    result = next((e["result"] for e in events if e["type"] == "turn_end"), {})
    snapshot = json.loads(session.read_bytes()) if session.exists() else {}
    if snapshot:
        record["saved_settings"] = saved_settings(snapshot)
    history = snapshot.get("messages", [])
    turns = [m for m in history if m["role"] == "user" and not m.get("internal")]
    cases = FORMATS[case.get("format", "plain")]()
    original = next((c for c in cases if c["name"] == case.get("after")), case)
    intact = (len(turns) == 1 + int("after" in case) and turns[0]["content"] == prompt(original, data, access)
              and turns[-1]["content"] == text)
    searches = []
    if access != "inline":
        path = folder / "workspace" / "inventory.txt"
        unchanged = path.is_file() and path.read_bytes() == data.encode()
        if access == "retrieve":
            receipts = [e["source"] for e in events if e["type"] == "retrieval"]
            receipt = receipts[0] if len(receipts) == 1 else {}
            source = retrieval_message(turns[-1]["content"], text, data) if turns else {}
            intact = (len(turns) == 1 + int("after" in case) and bool(source) and bool(receipt)
                      and all(source.get(k) == receipt.get(k) for k in ("path", "sha256"))
                      and bool(retrieval_message(turns[0]["content"], original["query"], data)))
            record["retrieval"] = dict(receipt, results=source.get("results", []))
        intact = intact and unchanged
    if access == "search":
        completed = {e["id"]: e for e in events if e["type"] == "tool_end" and e["name"] == "search_files"}
        this_turn = history[snapshot.get("turn_start", 0):]
        results = {m["tool_call_id"]: m["content"] for m in this_turn if m["role"] == "tool"}
        rows = data.splitlines()
        for m in this_turn:
            for call in m.get("tool_calls", []):
                if call["id"] in completed:
                    args = json.loads(call["arguments"])
                    ok = not completed[call["id"]]["is_error"]
                    hits = json.loads(results[call["id"]])["results"] if ok else []
                    depths = matched_depths(case, hits, rows)
                    searches.append(dict(ok=ok, depths=depths, hits=hits,
                                          path=str(args.get("path", ""))[:96], pattern=str(args.get("pattern", ""))[:128]))
    record.update(exit_code=code, elapsed_ms=ms, process=metrics, runner=runner_info(model_digest),
                  request_bytes=[e["request_bytes"] for e in events if e["type"] == "request_metadata"],
                  omitted_messages=max([0] + [e["omitted_messages"] for e in events if e["type"] == "context_window"]),
                  result=result, source_intact=intact, searches=searches)
    if code:
        record["error"] = err.decode("utf8", "replace").split(":")[0][:80]
        if snapshot:
            record["accepted_usage"] = snapshot["usage"]
    record["checks"] = checks(case, record, context, access, data)
    record["grade"] = "pass" if all(record["checks"].values()) else "failed"
    return record


def request_flags(context, access, answer_format, steps, output_tokens, thinking, seed, compact_percent=None):
    """Build the shared CLI arguments. Named questions add their own schema in trial()."""
    # Bound even a cold full prefill on a laptop GPU. Keep the timeouts for
    # smaller windows fixed so the earlier timed probes can be repeated.
    large = context == 131072
    flags = ["--ollama", MODEL, "--slm", "--context-window", str(context), "--model-param", f"seed={seed}",
             "--tools", "search_files" if access == "search" else "none", "--max-steps", str(steps),
             "--max-output-tokens", str(output_tokens), "--retries", "0", "--limit-retries", "0",
             "--request-timeout-seconds", "540" if large else "300", "--idle-timeout-seconds", "530" if large else "290",
             "--timeout-seconds", "575" if large else "380"]
    if compact_percent:
        flags += ["--compact-percent", str(compact_percent)]
    if thinking:
        flags += ["--thinking", thinking]
    if access == "retrieve":
        flags += ["--retrieve", "inventory.txt"]
    if answer_format == "json":
        flags += ["--model-param", "format=" + json.dumps(SCHEMA, separators=(",", ":"))]
    return flags


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=ROOT / "target/release" / ("mue.exe" if os.name == "nt" else "mue"))
    parser.add_argument("--size", type=int, choices=WINDOWS, required=True, help="nominal size of the inventory")
    parser.add_argument("--access", choices=["inline", "search", "retrieve"], default="inline")
    parser.add_argument("--seed", type=int, choices=[17, 42], default=42)
    parser.add_argument("--thinking", choices=["enabled", "disabled"])
    parser.add_argument("--output-tokens", type=int, choices=[128, 512, 1024, 2048], default=128)
    parser.add_argument("--single", action="store_true",
                        help="stop after one generation per tool-free question, including on a length limit")
    formats = parser.add_mutually_exclusive_group()
    formats.add_argument("--structured", action="store_true",
                          help="separate comparison: request and validate a JSON array inside an object")
    formats.add_argument("--named", action="store_true",
                          help="separate comparison: request and validate one integer per named field")
    parser.add_argument("--compact-percent", type=int, choices=[80, 95], help="explicit trigger (default: CLI policy)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("choose a fresh output path")
    if (args.single or args.structured or args.named) and args.access == "search":
        parser.error("--single, --structured and --named are for tool-free trials")
    exe = args.exe.resolve(strict=True)
    model = next((m for m in local_info("tags")["models"] if m["name"] == MODEL), None)
    if not model or model["details"]["family"] != "lfm3":
        parser.error("install lfm3:latest on local Ollama first")
    if any(m["digest"] != model["digest"] for m in local_info("ps")["models"]):
        parser.error("another model is resident; retry when the service is idle")
    data = archive(args.size)
    answer_format = "named" if args.named else "json" if args.structured else "plain"
    cases = FORMATS[answer_format]()
    inline = args.access == "inline"
    context = args.size if inline else 4096
    steps = 1 if args.single else 8 if args.access == "search" else 3
    flags = request_flags(context, args.access, answer_format, steps, args.output_tokens, args.thinking, args.seed,
                          args.compact_percent)
    report = dict(version=3, timestamp=datetime.now(timezone.utc).isoformat(), platform=platform.platform(),
                  executable_sha256=sha256(exe.read_bytes()).hexdigest(), model=MODEL, digest=model["digest"],
                  ollama=local_info("version")["version"], access=args.access, size=args.size,
                  answer_format=answer_format,
                  flags=flags, archive_sha256=digest(data), archive_bytes=len(data.encode()), rows=data.count("\n"),
                  cases_sha256=digest(json.dumps(cases, sort_keys=True)), runner_context_requested=context,
                  warmup_ms=warmup_ms(context, args.seed), runner_before=runner_info(model["digest"]), trials=[])
    if report["runner_before"]["context_length"] != context:
        raise RuntimeError("runner failed to allocate the requested context")
    approved = Path(tempfile.gettempdir()) / "opencode"
    with tempfile.TemporaryDirectory(prefix="mue-context-", dir=approved if approved.is_dir() else None) as temp:
        folder = Path(temp)
        (folder / ".env").touch()
        workspace = folder / "workspace"
        workspace.mkdir()
        if not inline:
            (workspace / "inventory.txt").write_bytes(data.encode())
        for case in cases:
            if psutil and psutil.virtual_memory().available < 1024**3:
                report["stopped"] = "low_system_memory"
                break
            record = trial(exe, flags, folder, case, data, args.access, context, model["digest"])
            report["trials"].append(record)
            print(args.size, case["name"], record["grade"], record["elapsed_ms"], record.get("error", ""),
                  record["result"].get("usage", {}), record["result"].get("text", "")[:85], flush=True)
            if (record.get("error") in ("process_timeout", "model_timeout", "turn_timeout", "model_transport")
                    or not record["checks"]["context"]):
                report["stopped"] = "timeout_or_runner_changed"
                break
    report["passed"] = sum(t["grade"] == "pass" for t in report["trials"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return 0 if report["passed"] == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
