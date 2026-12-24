"""Measure selective query expansion on local LFM3. Includes missing-answer controls."""

import argparse
from datetime import datetime, timezone
from functools import cache
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re

import slm_lookup as lookup
from benchmark_slm import MODEL, ROOT, artifact_json, local_info, runner_info, warmup_ms
from benchmark_slm_context import archive, digest, named_questions


# Six new associations and two deliberately absent items share the same export.
# Only the evaluator knows which lines to expect. Freeze before live inference.
GOODS = [
    (8, "warmth", "insulated gloves and wool mittens", "What can keep my hands warm outdoors?"),
    (21, "picnic", "ice packs and portable coolers", "How can I keep food cold on a picnic?"),
    (34, "first_aid", "sterile gauze, plasters and bandages", "What can stop bleeding after a small cut?"),
    (57, "darkness", "flashlights, torches and headlamps", "What could help me see in the dark?"),
    (72, "rain", "umbrellas, ponchos and raincoats", "How can I stay dry during a downpour?"),
    (90, "sight", "binoculars and telescopes", "What would let me watch distant birds up close?"),
    (None, "injector", None, "Where is a replacement fuel injector for a tractor?"),
    (None, "charger", None, "Where is a compatible charger for the flashlights?"),
]

# Separate items for checking whether the inventory prompt transfers. The bicycle question
# has a lexical match on a different record, and the missing battery has a related product.
TRANSFER = [
    (12, "weight", "luggage scales and balances", "How can I weigh my suitcase before a flight?"),
    (36, "temperature", "digital thermometers and probes", "How can I check whether I have a fever?"),
    (63, "water", "life jackets and flotation vests", "What could keep me afloat if I fall overboard?"),
    (84, "rack", "steel U-locks and chain locks", "What can secure my bicycle to a rack?"),
    (None, "batteries", None, "Where are replacement batteries for the thermometers?"),
    (None, "oil", None, "Where is the motor oil for a lawnmower?"),
]


@cache
def source(variant):
    data = archive(131072)
    if variant == "original":
        return data
    if variant not in ("goods", "transfer"):
        raise ValueError("unknown inventory")
    rows = data.splitlines(keepends=True)
    for depth, _, description, _ in (GOODS if variant == "goods" else TRANSFER):
        if depth is not None:
            i = len(rows) * depth // 100
            rows[i] = rows[i].split(", items ")[0] + ", stock: " + description + ".\n"
    return "".join(rows)


def cases(inventory=False, transfer=False):
    """Only the generic workflow asks the user to include formatting instructions."""
    result = []
    for case in named_questions():
        if not transfer and case["name"] in ("early", "inference"):
            line = 1 + source("original").count("\n") * case["depths"][0] // 100
            result.append(dict(name=case["name"], variant="original", field=case["schema"]["required"][0],
                               question=case["query"].split(" Return ")[0] if inventory else case["query"], line=line))
    variant = "transfer" if transfer else "goods"
    for depth, key, _, question in (TRANSFER if transfer else GOODS):
        line = 1 + source(variant).count("\n") * depth // 100 if depth else None
        if not inventory:
            question += " Return a JSON object with the integer crate number under the key " + key + "."
        result.append(dict(name=key, variant=variant, field=key, question=question, line=line))
    return result


def workload_hash(inventory=False, transfer=False, *, copy_hint=True, cite=False):
    tests = cases(inventory, transfer)
    inputs = dict(cases=tests, schema=lookup.TERM_SCHEMA, prompt=lookup.term_prompt("", inventory),
                  sources={v: digest(source(v)) for v in {t["variant"] for t in tests}})
    if inventory:
        fields = None if cite else ["field"]
        inputs.update(answer=lookup.answer_prompt("", fields, True, copy_hint=copy_hint),
                      format=lookup.answer_schema(fields, True))
    return digest(json.dumps(inputs, sort_keys=True))


def recorded_steps(case, attempts, seed, inventory=False, *, copy_hint=True, cite=False):
    """The only reason for another call is an initial no-match before inference."""
    fields = None if cite else [case["field"]]
    schema = lookup.answer_schema(fields, inventory)
    prompt = lookup.answer_prompt(case["question"], fields, inventory, copy_hint=copy_hint)
    expected = [("initial", schema, prompt)]
    if attempts and attempts[0].get("error") == "retrieve_no_match":
        expected.append(("terms", lookup.TERM_SCHEMA, lookup.term_prompt(case["question"], inventory)))
        if len(attempts) > 1 and "error" not in attempts[1]:
            words = lookup.terms(attempts[1]["result"]["text"])
            if not words:
                return False
            expected.append(("retry", schema, lookup.retry_prompt(prompt, words, inventory)))
    if len(attempts) != len(expected):
        return False
    for step, (stage, fmt, prompt) in zip(attempts, expected):
        if (step["stage"] != stage or step["flags"] != lookup.flags(seed, fmt, stage)
                or step["prompt_sha256"] != digest(prompt)):
            return False
        if step.get("error") == "retrieve_no_match":
            if (stage == "terms" or step["exit_code"] != 1 or step["request_bytes"] or step["result"]
                    or "retrieval" in step or "settings" in step or "selection" in step):
                return False
            continue
        result = step["result"]
        if (step["exit_code"] or not lookup.complete_turn(result, step["request_bytes"])
                or not lookup.session_matches(step.get("settings", {}), fmt, seed)
                or (stage == "terms") == ("retrieval" in step)):
            return False
        if stage == "terms":
            error = None if lookup.terms(result["text"]) else "invalid_terms"
            selected = None
        else:
            error, selected = lookup.check_answer(step, source(case["variant"]), fields, inventory)
        if (step.get("error") != error or step.get("selection") != selected
                or (selected and any(type(n) is not int for n in step["selection"].values()))):
            return False
    return True


def checks(case, attempts, seed, runner, inventory=False, *, copy_hint=True, cite=False):
    last = attempts[-1]
    data = source(case["variant"])
    line = case["line"]
    protocol = (recorded_steps(case, attempts, seed, inventory, copy_hint=copy_hint, cite=cite)
                and last.get("error") in (None, "retrieve_no_match", "insufficient_evidence"))
    if line is None:
        # The inventory schema can also express an explicit null against real excerpts.
        # Transport errors and malformed answers cannot earn credit for a missing item.
        evidence = exact = protocol and (last.get("error") == "retrieve_no_match"
                                         or (inventory and last.get("error") == "insufficient_evidence"))
    else:
        target = data.splitlines()[line - 1]
        expected = int(re.search(r"crate (\d+),", target).group(1))
        evidence = protocol and line in last.get("retrieval", {}).get("lines", []) and "error" not in last
        try:
            answer = artifact_json(last["result"].get("text", ""))
            if cite:
                exact = (answer == {"line": line} and type(answer["line"]) is int
                         and last.get("selection") == {"line": line, "crate": expected})
            else:
                exact = answer == {case["field"]: expected} and type(answer[case["field"]]) is int
        except (ValueError, ArithmeticError, RecursionError):
            exact = False
    return dict(context=runner["context_length"] == 4096, protocol=protocol, evidence=evidence, exact=exact)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=ROOT / "target/release" / ("mue.exe" if os.name == "nt" else "mue"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, choices=(17, 42), default=42)
    parser.add_argument("--inventory", action="store_true", help="use the inventory prompt, word variants and nullable fields")
    strategy = parser.add_mutually_exclusive_group()
    strategy.add_argument("--no-copy-hint", action="store_true", help="reproduce the initial inventory prompt")
    strategy.add_argument("--cite", action="store_true", help="have the model select one source line for the host to parse")
    parser.add_argument("--transfer", action="store_true", help="use the separate six-question inventory")
    args = parser.parse_args()
    if (args.no_copy_hint or args.cite) and not args.inventory:
        parser.error("these comparisons require --inventory")
    hint = args.inventory and not (args.no_copy_hint or args.cite)
    if args.out.exists():
        parser.error("choose a fresh output path")
    exe = args.exe.resolve(strict=True)
    model = next((m for m in local_info("tags")["models"] if m["name"] == MODEL), None)
    if not model or model["details"]["family"] != "lfm3":
        parser.error("install lfm3:latest on local Ollama first")
    if any(m["digest"] != model["digest"] for m in local_info("ps")["models"]):
        parser.error("another model is resident; retry when the service is idle")
    report = dict(version=1, timestamp=datetime.now(timezone.utc).isoformat(), suite="lookup", seed=args.seed,
                  executable_sha256=sha256(exe.read_bytes()).hexdigest(), platform=platform.platform(),
                  model=MODEL, digest=model["digest"], ollama=local_info("version")["version"],
                  inventory=args.inventory, transfer=args.transfer, copy_hint=hint, cite=args.cite,
                  workload_sha256=workload_hash(args.inventory, args.transfer, copy_hint=hint, cite=args.cite),
                  runner_context_requested=4096, warmup_ms=warmup_ms(4096, args.seed),
                  runner_before=runner_info(model["digest"]), trials=[])
    if report["runner_before"]["context_length"] != 4096:
        raise RuntimeError("runner failed to allocate the requested context")
    tests = cases(args.inventory, args.transfer)
    for case in tests:
        data = source(case["variant"])
        attempts = lookup.lookup(exe, data, case["question"], None if args.cite else [case["field"]], seed=args.seed,
                                 expand=True, inventory=args.inventory, copy_hint=hint)
        runner = runner_info(model["digest"])
        graded = checks(case, attempts, args.seed, runner, args.inventory, copy_hint=hint, cite=args.cite)
        trial = dict(**case, attempts=attempts, source_sha256=digest(data), runner=runner, checks=graded,
                     grade="pass" if all(graded.values()) else "failed",
                     elapsed_ms=sum(step["elapsed_ms"] for step in attempts))
        report["trials"].append(trial)
        print(case["name"], trial["grade"], len(attempts), trial["elapsed_ms"], attempts[-1].get("error", ""), flush=True)
        if not graded["context"] or attempts[-1].get("error") == "cli_error":
            report["stopped"] = "runner_changed_or_cli_error"
            break
    report["passed"] = sum(t["grade"] == "pass" for t in report["trials"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf8") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
        output.write("\n")
    return int(report["passed"] != len(tests))


if __name__ == "__main__":
    raise SystemExit(main())
