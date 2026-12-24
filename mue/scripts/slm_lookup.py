"""Find one source line or extract integer codes from a file with local LFM3."""

import argparse
import json
import os
from pathlib import Path
import re
import tempfile

from benchmark_slm import MODEL, ROOT, artifact_json
from benchmark_slm_context import digest, invoke, retrieval_message, saved_settings


SOURCE = "source.txt"
MAX_BYTES = 4 * 1024 * 1024
TERM_SCHEMA = dict(type="object", additionalProperties=False, required=["terms"], properties={
    "terms": dict(type="array", minItems=1, maxItems=8, items=dict(type="string", maxLength=40))})
CRATE = re.compile(r"(?i)\bcrate\s+([0-9]+)(?!\w|[.,]\d)")


def answer_schema(fields, inventory=False):
    if fields is None:  # Ask for a citation, without enumerating candidate answers.
        return answer_schema(["line"], True)
    if (not 1 <= len(fields) <= 8 or len(set(fields)) != len(fields)
            or not all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,47}", key) for key in fields)):
        raise ValueError("give 1–8 distinct field names using letters, digits and underscores, starting with a letter")
    value = {"anyOf": [{"type": "integer"}, {"type": "null"}]} if inventory else {"type": "integer"}
    return dict(type="object", properties={k: value for k in fields},
                required=fields, additionalProperties=False)


def answer_prompt(question, fields, inventory, *, copy_hint=True):
    if fields is None:
        return (question + ' Select the excerpt that directly answers the question. Return JSON with one '
                'key, "line". Copy the integer "line" from that excerpt. If nothing answers the question, '
                'use null. A related item alone is insufficient.')
    if not inventory:
        return question
    prompt = (question + " Return a JSON object with the following keys: " + ", ".join(fields) + ". "
              "Give the integer crate number for each requested item. If it is missing or only a related "
              "item is listed, use null. Never guess.")
    if copy_hint:
        prompt += ' For a match, copy the digits immediately after "crate" in the text. Ignore line and station numbers.'
    return prompt


def term_prompt(question, inventory=False):
    if inventory:
        return ("You stock a warehouse. What physical products, tools or spare parts would solve this "
                "customer's problem? Include alternatives for different kinds of equipment. "
                "Return JSON with one key, terms: a list of eight specific product names, "
                "one or two English words each. Use only letters and spaces. No codes.\nCustomer: " + question)
    return ("Suggest alternative search terms for finding a document that answers the question below. "
            "Return JSON with one key, terms: a list of six short synonyms, specific items or components "
            "a relevant line might mention. Use only letters and spaces. Omit numbers and identifiers. "
            "Do not answer the question.\nQuestion: " + question)


def terms(text):
    """Only short words or phrases can enter a retry. Never pass generated text as CLI arguments."""
    try:
        value = artifact_json(text)
    except (ValueError, TypeError, ArithmeticError, RecursionError):
        return []
    if not isinstance(value, dict) or set(value) != {"terms"} or not isinstance(value["terms"], list):
        return []
    items = value["terms"]
    if not 1 <= len(items) <= 8 or not all(isinstance(t, str) and 2 <= len(t) <= 40
                                          and re.fullmatch(r"[A-Za-z]+(?:[ -][A-Za-z]+)*", t) for t in items):
        return []
    return list(dict.fromkeys(items))


def number_variant(word):
    """A few regular English plurals for generated search terms only. Never change IDs or file text."""
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("ches", "shes", "xes", "zes", "sses")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    if re.search("[^aeiou]y$", word):
        return word[:-1] + "ies"
    return word + ("es" if word.endswith(("ch", "sh", "s", "x", "z")) else "s")


def retry_prompt(prompt, words, inventory):
    # No fixed boilerplate here: it would become part of the search query.
    hints = list(words)
    if inventory:
        found = dict.fromkeys(re.findall("[a-z]{3,}", " ".join(words).lower()))
        variants = dict.fromkeys(number_variant(w) for w in found)
        hints.extend([v for v in variants if v not in found and len(v) >= 3][:16])
    return "[" + ", ".join(hints) + "]\n" + prompt


def flags(seed, schema, stage):
    args = ["ask", "--ollama", MODEL, "--slm", "--context-window", "4096", "--model-param", f"seed={seed}",
            "--tools", "none", "--max-steps", "1", "--max-output-tokens", "128", "--limit-retries", "0",
            "--retries", "0", "--request-timeout-seconds", "45", "--timeout-seconds", "60", "--events",
            "--workspace", "work", "--session-file", stage + ".json",
            "--model-param", "format=" + json.dumps(schema, separators=(",", ":"))]
    if stage != "terms":
        args += ["--retrieve", SOURCE]
    return [*args, "-"]


def complete_turn(result, requests):
    return (len(requests) == 1 and type(requests[0]) is int and requests[0] > 0
            and result.get("stop_reason") == "end_turn" and result.get("model_steps") == 1
            and result.get("tool_calls") == 0 and result.get("compactions") == 0
            and isinstance(result.get("text"), str))


def session_matches(settings, schema, seed):
    return (settings.get("tools") == [] and settings.get("format") == schema and settings.get("slm") is True
            and settings.get("context") == 4096 and settings.get("seed") == seed
            and settings.get("thinking_override") is None and settings.get("max_steps") == 1
            and settings.get("max_output_tokens") == 128)


def attempt(exe, folder, seed, stage, schema, prompt, data, inventory=False, cite=False):
    args = flags(seed, schema, stage)
    code, out, err, ms, _ = invoke([exe, *args], folder, prompt, 70)
    events = [json.loads(line) for line in out.splitlines()]
    requests = [e["request_bytes"] for e in events if e["type"] == "request_metadata"]
    result = next((e["result"] for e in events if e["type"] == "turn_end"), {})
    row = dict(stage=stage, flags=args, prompt_sha256=digest(prompt), elapsed_ms=ms, exit_code=code,
               request_bytes=requests, result=result)
    if code:
        reason = "retrieve_no_match" if code == 1 and not requests and err.startswith(b"retrieve_no_match:") else "cli_error"
        return dict(row, error=reason)
    if not complete_turn(result, requests):
        return dict(row, error="incomplete_turn")
    snapshot = json.loads((folder / (stage + ".json")).read_bytes())
    settings = saved_settings(snapshot)
    row["settings"] = settings
    prompts = [m["content"] for m in snapshot["messages"] if m["role"] == "user" and not m.get("internal")]
    if len(prompts) != 1 or not session_matches(settings, schema, seed):
        return dict(row, error="unexpected_session")
    receipts = [e["source"] for e in events if e["type"] == "retrieval"]
    if stage == "terms":
        if receipts or prompts != [prompt] or not terms(result["text"]):
            return dict(row, error="invalid_terms")
        return row
    source = retrieval_message(prompts[0], prompt, data, SOURCE)
    if not source or len(receipts) != 1 or any(source[k] != receipts[0].get(k) for k in ("path", "sha256")):
        return dict(row, error="missing_evidence")
    row["retrieval"] = dict(receipts[0], results=source.get("results", []))
    error, selected = check_answer(row, data, None if cite else schema["required"], inventory)
    if selected:
        row["selection"] = selected
    return dict(row, error=error) if error else row


def check_answer(row, data, fields, inventory):
    """Check exact excerpts before interpreting the answer. Keep a host extraction separate from model text."""
    source = row.get("retrieval") or {}
    if not isinstance(source, dict):
        return "missing_evidence", None
    lines, excerpts = source.get("lines", []), source.get("results", [])
    # Match Rust str::lines: CRLF and LF delimit records, a lone CR is data.
    rows = data.replace("\r\n", "\n").split("\n")
    if not rows[-1]:
        rows.pop()
    if (source.get("path") != SOURCE or source.get("sha256") != digest(data)
            or not isinstance(lines, list) or not isinstance(excerpts, list)
            or not 1 <= len(lines) == len(excerpts) <= 8
            or not all(type(n) is int and 1 <= n <= len(rows) for n in lines) or lines != sorted(set(lines))
            or any(not isinstance(e, dict) or type(e.get("line")) is not int or e.get("clipped") is not False
                   or e != dict(line=n, clipped=False, text=rows[n-1]) or len(e["text"].encode()) > 512
                   for n, e in zip(lines, excerpts))):
        return "missing_evidence", None
    try:
        answer = artifact_json(row["result"]["text"])
    except (KeyError, ValueError, TypeError, ArithmeticError, RecursionError):
        return "unsupported_answer", None
    if not isinstance(answer, dict) or set(answer) != ({"line"} if fields is None else set(fields)):
        return "unsupported_answer", None
    if fields is None:
        line = answer["line"]
        if line is None:
            return "insufficient_evidence", None
        if type(line) is not int or line not in lines:
            return "invalid_citation", None
        selected = {"line": line}
        if inventory:
            matches = CRATE.findall(rows[line - 1])
            if len(matches) != 1 or not re.fullmatch(r"0|[1-9][0-9]{0,17}", matches[0]):
                return "invalid_crate", None
            selected["crate"] = int(matches[0])
        return None, selected
    # The inventory example has station IDs and quantities on the same line as each crate.
    pattern = CRATE if inventory else r"(?<![\w.+-])(?<!\d,)[0-9]+(?!\w|[.,]\d)"
    numbers = {n for e in excerpts for n in re.findall(pattern, e["text"])}
    for value in answer.values():
        if value is None and inventory:
            continue
        if type(value) is not int or str(value) not in numbers:
            return "unsupported_answer", None
    return ("insufficient_evidence" if None in answer.values() else None), None


def lookup(exe, data, question, fields, *, seed=42, expand=False, inventory=False, copy_hint=True):
    """Use a private copy and a fresh session per step. Pass fields=None for one verified line reference."""
    if not question.strip() or len(question.encode()) > 3072:
        raise ValueError("provide a question of 1–3072 UTF-8 bytes")
    if "\0" in data or len(data.encode()) > MAX_BYTES or data.count("\n") + int(not data.endswith("\n")) > 100000:
        raise ValueError("expected a text file of at most 4 MiB and 100,000 lines without NULs")
    schema = answer_schema(fields, inventory)
    prompt = answer_prompt(question, fields, inventory, copy_hint=copy_hint)
    if len(prompt.encode()) > 3072:
        raise ValueError("shorten the question or field names to leave space for search terms")
    approved = Path(tempfile.gettempdir()) / "opencode"
    with tempfile.TemporaryDirectory(prefix="mue-lookup-", dir=approved if approved.is_dir() else None) as tmp:
        folder = Path(tmp)
        work = folder / "work"
        work.mkdir()
        (work / SOURCE).write_bytes(data.encode())
        first = attempt(exe, folder, seed, "initial", schema, prompt, data, inventory, fields is None)
        if not expand or first.get("error") != "retrieve_no_match":
            return [first]
        extra = attempt(exe, folder, seed, "terms", TERM_SCHEMA, term_prompt(question, inventory), data)
        if "error" in extra:
            return [first, extra]
        retry = retry_prompt(prompt, terms(extra["result"]["text"]), inventory)
        return [first, extra, attempt(exe, folder, seed, "retry", schema, retry, data, inventory, fields is None)]


def lookup_report(data, attempts):
    """Keep the model's exact reply separate from the host's selection and the line a reader can check."""
    final = attempts[-1]
    report = dict(sha256=digest(data), requests=sum(len(r["request_bytes"]) for r in attempts))
    if len(attempts) > 1 and "error" not in attempts[1]:
        report["terms"] = terms(attempts[1]["result"]["text"])
    if "error" in final:
        report["error"] = final["error"]
        return report
    source = final["retrieval"]
    report.update(text=final["result"]["text"], lines=source["lines"])
    if "selection" in final:
        report["selection"] = final["selection"]
        line = final["selection"]["line"]
        report["excerpt"] = next(hit["text"] for hit in source["results"] if hit["line"] == line)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=ROOT / "target/release" / ("mue.exe" if os.name == "nt" else "mue"))
    parser.add_argument("--file", type=Path, required=True, help="one UTF-8 input file, up to 4 MiB")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--field", action="append", help="integer field to extract; repeatable")
    mode.add_argument("--cite", action="store_true", help="ask the model to select one line or return null; print the selected excerpt")
    parser.add_argument("--expand", action="store_true", help="on no match only, generate alternate terms and retry once")
    parser.add_argument("--inventory", action="store_true",
                        help="look up crate numbers; with --cite, extract a single 'crate N' from the selected line")
    parser.add_argument("--seed", type=int, choices=(17, 42), default=42)
    parser.add_argument("question")
    args = parser.parse_args()
    try:
        if not args.file.is_file():
            parser.error("choose a regular input file")
        with args.file.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            parser.error("choose a file of at most 4 MiB")
        data = raw.decode()
        attempts = lookup(args.exe.resolve(strict=True), data, args.question, args.field,
                          seed=args.seed, expand=args.expand, inventory=args.inventory)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    report = lookup_report(data, attempts)
    print(json.dumps(report))
    return int("error" in report)


if __name__ == "__main__":
    raise SystemExit(main())
