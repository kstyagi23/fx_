"""Run the supervised invoice example on local LFM3, separately from the ask suites."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time

from benchmark_slm import (LIMITS, MODEL, ROOT, artifact_json, calculated, local_environment, local_info,
                           runner_context, warmup_ms)


PROMPT = ("Call calculate with path=charges.json and expression=round(sum(amount) * 1.055, 2). "
          "Write the result to invoice.json as a JSON object with exactly one numeric field: due. "
          "Call task_check. Return just the value of its status field.")
FLAGS = ["run", "--ollama", MODEL, "--slm", "--json", "--run-file", "trial.sqlite",
         "--workspace", "invoice-demo", "--tools", "calculate,write_file,task_check",
         "--contract", "examples/slm/check-invoice.json", *LIMITS]
RESTRICTED_FLAGS = [*FLAGS, "--write-path", "invoice.json"]


def evidence(database):
    """Extract bounded tool evidence, excluding model messages and reasoning."""
    calls = []
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        meta = json.loads(db.execute("SELECT extension FROM checkpoint WHERE id=1").fetchone()[0])
        root = json.loads(db.execute("SELECT snapshot FROM agents WHERE id='root'").fetchone()[0])
        for row in db.execute("SELECT record FROM effects ORDER BY rowid"):
            effect = json.loads(row[0])
            tool = effect["request"].get("call")
            if not tool:
                continue
            args = json.loads(tool["arguments"])
            result = effect.get("result") or {}
            call = dict(name=tool["name"], state=effect["state"], is_error=result.get("is_error"),
                        arguments={k: args[k][:256] for k in ("path", "expression") if isinstance(args.get(k), str)})
            if call["is_error"] is False:
                if tool["name"] == "task_check":
                    receipt = json.loads(result["content"])
                    call["verified"] = receipt["status"] == "verified"
                    call["invoice_sha256"] = receipt.get("artifact_hashes", {}).get("invoice", {}).get("sha256")
                if tool["name"] == "calculate":
                    call["output"] = result["content"][:512]
            elif call["is_error"]:
                call["error"] = result["content"][:256]
            calls.append(call)
    record = dict(calls=calls, usage=root["usage"], compactions=root["compactions"],
                  verification_repairs=meta["verification_repairs"])
    if meta.get("write_scope"):
        record["write_paths"] = {t["name"]: t["input_schema"]["properties"]["path"].get("enum")
                                 for t in root["tools"] if t["name"] == "write_file"
                                 and t["input_schema"].get("x-mue-capability-id") == meta["write_scope"]}
    return record


def checks(trial, due, source_hash, invoice, restrict_writes=False):
    """Score the files and final receipt independently of tool order and reply wording."""
    result = trial["result"]
    receipt = result.get("verification") or {}
    hashes = receipt.get("artifact_hashes", {})
    invoice_hash = sha256(invoice).hexdigest()
    try:
        matches = artifact_json(invoice.decode("utf8")) == {"due": due}
    except (ValueError, InvalidOperation, RecursionError):
        matches = False
    completed = (trial["exit_code"] == 0 and result.get("status") == "completed"
                 and receipt.get("status") == "verified" and receipt.get("errors") == []
                 and hashes.get("charges", {}).get("sha256") == source_hash
                 and hashes.get("invoice", {}).get("sha256") == invoice_hash)
    files = (matches and trial["source_unchanged"] and trial["files"] == ["charges.json", "invoice.json"]
             and all(c["arguments"].get("path") == "invoice.json" for c in trial["calls"]
                     if c["name"] in ("write_file", "edit_file")))
    computed = written = verified = False
    for call in trial["calls"]:
        if call["state"] != "completed" or call["is_error"] is not False:
            continue
        if call["name"] == "calculate" and calculated(call, {"number": str(due)}):
            source = json.loads(call["output"]).get("source")
            computed |= source == {"path": "charges.json", "sha256": source_hash}
        elif call["name"] == "write_file":
            written = computed and call["arguments"].get("path") == "invoice.json"
            verified = False
        elif call["name"] == "task_check":
            verified = written and call["verified"] and call["invoice_sha256"] == invoice_hash
    passed = dict(context=trial["runner_context_after"] == trial["runner_context_requested"],
                  completed_and_verified=completed, files=files, ordered_tools=verified,
                  exact_status=(result.get("text") or "").strip() == "verified")
    if restrict_writes:
        passed["write_paths"] = trial.get("write_paths") == {"write_file": ["invoice.json"]}
    return passed


def run(exe, context, seed, digest, source, contract, due, restrict_writes=False):
    approved = Path(tempfile.gettempdir()) / "opencode"
    with tempfile.TemporaryDirectory(prefix="mue-invoice-", dir=approved if approved.is_dir() else None) as temp:
        directory = Path(temp).resolve()
        workspace = directory / "invoice-demo"
        workspace.mkdir()
        charges = workspace / "charges.json"
        charges.write_bytes(source)
        example = directory / "examples" / "slm"
        example.mkdir(parents=True)
        (example / "check-invoice.json").write_bytes(contract)
        flags = ["--context-window", str(context), "--model-param", f"seed={seed}"]
        trial = dict(extra_flags=flags, runner_context_requested=context, warmup_ms=warmup_ms(context, seed))
        start = time.monotonic()
        try:
            command = RESTRICTED_FLAGS if restrict_writes else FLAGS
            process = subprocess.run([exe, *command, *flags, PROMPT], cwd=directory, env=local_environment(),
                                     capture_output=True, timeout=85)
        except subprocess.TimeoutExpired:
            return dict(trial, grade="timeout", elapsed_ms=round(1000 * (time.monotonic() - start)))
        report = json.loads(process.stdout or b"{}")
        trial.update(elapsed_ms=round(1000 * (time.monotonic() - start)), exit_code=process.returncode,
                     runner_context_after=runner_context(digest),
                     result={k: report.get(k) for k in ("status", "text", "agents", "model_requests",
                                                         "charged_tokens", "verification")})
        if not report:
            return dict(trial, grade="missing_report")
        trial.update(evidence(directory / "trial.sqlite"))
        output = workspace / "invoice.json"
        raw = output.read_bytes() if output.is_file() else b""
        trial.update(artifact=raw[:1024].decode("utf8", errors="replace"),
                     source_unchanged=charges.is_file() and charges.read_bytes() == source,
                     files=sorted(p.relative_to(workspace).as_posix() for p in workspace.rglob("*") if p.is_file()))
        trial["checks"] = checks(trial, due, sha256(source).hexdigest(), raw, restrict_writes)
        trial["grade"] = "pass" if all(trial["checks"].values()) else "failed"
        return trial


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=ROOT / "target/release" / ("mue.exe" if os.name == "nt" else "mue"))
    parser.add_argument("--restrict-writes", action="store_true", help="grant writes only to invoice.json")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("choose a fresh output path")
    exe = args.exe.resolve(strict=True)
    source = (ROOT / "examples/slm/charges.json").read_bytes()
    contract = (ROOT / "examples/slm/check-invoice.json").read_bytes()
    if sha256(source).hexdigest() != json.loads(contract)["artifacts"][0]["sha256"]:
        parser.error("the example source does not match the pinned contract")
    subtotal = sum(Decimal(row["amount"]) for row in json.loads(source))
    due = (subtotal * Decimal("1.055")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    model = next((m for m in local_info("tags")["models"] if m["name"] == MODEL), None)
    if model is None or model["details"]["family"] != "lfm3":
        parser.error("install lfm3:latest on local Ollama first")
    if any(m["digest"] != model["digest"] for m in local_info("ps")["models"]):
        parser.error("another model is resident; retry when the service is idle")
    report = dict(timestamp=datetime.now(timezone.utc).isoformat(), executable_sha256=sha256(exe.read_bytes()).hexdigest(),
                  model=MODEL, digest=model["digest"], ollama=local_info("version")["version"], prompt=PROMPT,
                  flags=RESTRICTED_FLAGS if args.restrict_writes else FLAGS,
                  source_sha256=sha256(source).hexdigest(), contract_file_sha256=sha256(contract).hexdigest(),
                  expected_due=str(due), trials=[])
    for context in (4096, 16384):
        for seed in (42, 17):
            trial = run(exe, context, seed, model["digest"], source, contract, due, args.restrict_writes)
            report["trials"].append(trial)
            print(context, seed, trial["grade"], trial.get("checks", {}), trial["elapsed_ms"], flush=True)
    report["passed"] = sum(t["grade"] == "pass" for t in report["trials"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf8") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
        output.write("\n")
    return 0 if report["passed"] == len(report["trials"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
