"""Deterministic checks of the local context, collaboration and artifact graders."""

from collections import Counter
from copy import deepcopy
import csv
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from hashlib import sha256
from itertools import permutations
import json
import re
from statistics import median
import unittest
from unittest.mock import patch

import benchmark_slm as short
import benchmark_slm_context as long
import benchmark_slm_invoice as invoice
import benchmark_slm_lookup as queries
import benchmark_slm_tasks as tasks
import slm_lookup as lookup
import slm_reports as reports
from slm_tasks import (COUNT_HINT, LEDGER_HINT, NET_HINT, READBACK_HINT, c_api, c_api_guided, challenge, checked,
                       formulas, holdout, ledger, ledger_checked, ledger_counted, ledger_guided, ledger_scale,
                       ledger_sorted, ledger_transfer, ledger_transfer_guided, net, net_guided, readback, replies,
                       selections, sql_matches, stock, validation)


def call(name, owner="root", **fields):
    return dict(name=name, owner=owner, is_error=False, state="completed", **fields)


def page(path, text, offset=0, owner="root"):
    return call("read_file", owner, path=path, offset=offset, page_bytes=len(text.encode()),
                sha256=sha256(text.encode()).hexdigest())


def calculation(spec, files, owner="root"):
    path, value = spec
    number = Fraction(value)
    source = {"path": path, "sha256": sha256(files[path].encode()).hexdigest()} if path else None
    return call("calculate", owner, expression="sum(units)" if path else "1+2", source=source,
                 value=dict(numerator=str(number.numerator), denominator=str(number.denominator)))


def sql_variations(table):
    """Exercise saved queries on 128 extra inputs per schema, outside the live grades."""
    sales = [("β", 600, "paid"), ("A", 1000, "paid"), ("β", 400, "paid"), ("a", 1201, "void"),
             ("a", 999, "paid"), ("β", -1, "paid"), ("Z", 1200, "paid")]
    shifts = [("β", "A", 1), ("β", "A", 0), ("a", "A", 1), ("A", "a", 1),
              ("β", "a", 1), ("a", "D", 0), ("a", "a", 1)]
    zones = ["a", "β", "A"]
    parcels = [("β", 8, "delivered"), ("A", 9, "lost"), ("β", 1, "delivered"), ("a", 5, "delivered")]

    def select(items, mask):
        return [item for i, item in enumerate(items) if mask & (1 << i)]

    for mask in range(128):
        if table == "parcels":
            yield select(zones, mask), select(parcels, mask >> len(zones))
        elif table == "shifts":
            rows = select(shifts, mask)
            yield rows + rows[:1]  # Same person can appear twice in one zone.
        else:
            assert table == "sales"
            yield select(sales, mask)


def example(case):
    files = case["files"]
    record = dict(exit_code=0, result=dict(status="completed", text=case.get("answer", "")),
                  runner=dict(context_length=16384), artifacts={}, unrelated_files=[], truncated=False,
                  calls=[], agents={"root": dict(parent=None)}, repairs=0)
    calls = record["calls"]
    if "AGENTS.md" in files:
        record["generations"] = [{"guide_sha256": sha256(files["AGENTS.md"].encode()).hexdigest()}]
    if "failure" in case:
        calls.append(dict(call("read_file", path=case["failure"]), is_error=True))
    if "conflict" in case:
        calls.append(dict(call("calculate", **case["conflict"]), is_error=True))
    for path in case.get("reads", []):
        calls.append(page(path, files[path]))
    if case.get("count_candidate"):
        chosen = dict(status="paid", id=case["summary"]["duplicate_id"])
        counts = tasks.selection_counts(files["ledger.csv"], dict(format="csv", filter=chosen))
        calls.append(dict(calculation(("ledger.csv", counts["matched"]), files), path="ledger.csv",
                          expression="count(cents)", filter=chosen, selection=counts))
    for path, needle in case.get("searches", []):
        calls.append(call("search_files", path=path, hits=[needle]))
    for i, (path, expected) in enumerate(case.get("children", [])):
        child = f"child-{i}"
        record["agents"][child] = dict(parent="root", read_only=True, tools=["calculate", "read_file"],
                                        status="completed", text=expected)
        calls.append(call("agent_spawn", child=child))
        calls.append(calculation((path, expected), files, child) if path.endswith(".csv")
                     else page(path, files[path], owner=child))
        calls.append(call("agent_wait", reports=[child]))
    for spec in case.get("calculations", []):
        calls.append(dict(calculation(spec, files), **deepcopy(case.get("selection", {}))))
    for path, value in case.get("outputs", {}).items():
        if "sql" in case:
            value = {
                "sales": "SELECT customer,SUM(cents) FROM sales WHERE status='paid' GROUP BY customer "
                         "HAVING SUM(cents)>=1000 ORDER BY 2 DESC,1",
                "shifts": "SELECT zone,COUNT(DISTINCT driver) FROM shifts WHERE active=1 GROUP BY zone ORDER BY zone",
                "parcels": "SELECT z.zone,COALESCE(SUM(p.units),0) FROM zones z LEFT JOIN parcels p "
                           "ON p.zone=z.zone AND p.status='delivered' GROUP BY z.zone ORDER BY z.zone",
            }[case["sql"]]
        content = value if isinstance(value, str) else json.dumps(value)
        record["artifacts"][path] = content
        calls.append(call(case.get("mutation", "write_file"), path=path))
        if case.get("readback"):
            calls.append(page(path, content))
    if "reply_pattern" in case.get("contract", {}):
        raw = case["answer"].encode()
        info = dict(sha256=sha256(raw).hexdigest(), bytes=len(raw))
        record["result"]["verification"] = dict(status="verified", errors=[], reply=dict(info, status="verified"))
        record.update(submissions=[dict(info, tools_visible=True, calls_before=len(calls))])
    elif "contract" in case:
        raw = {**files, **record["artifacts"]}
        hashes = {a["id"]: {"sha256": sha256(raw[a["path"]].encode()).hexdigest()}
                  for a in case["contract"]["artifacts"]}
        record["result"]["verification"] = dict(status="verified", errors=[], artifact_hashes=hashes)
        if any("rows" in a for a in case["contract"]["artifacts"]):
            for source in case["contract"]["artifacts"]:
                if "rows" in source:
                    hashes[source["id"]]["selection"] = tasks.selection_counts(raw[source["path"]], source["rows"])
            if "calculations" in case:
                fact = calculation(case["calculations"][-1], files)["value"]
                record["result"]["verification"]["facts"] = {case["contract"]["calculations"][0]["id"]: [fact]}
        if "task_check" in case["tools"].split(","):
            calls.append(call("task_check", verified=True, hashes=deepcopy(hashes)))
    if "flow" in case:
        summary = case["summary"]
        steps = [call(s["name"], owner="flow:ledger-1", save=s["save"]) for s in case["flow"]["steps"]
                 if s["op"] == "tool"]
        steps[1]["sha256"] = sha256(record["artifacts"]["review.json"].encode()).hexdigest()
        selections = [
            dict(filter=dict(status="paid", id=summary["duplicate_id"])),
            dict(filter=dict(status="paid", kind="sale"), unique_by="id"),
            dict(filter=dict(status="paid", kind="refund"), unique_by="id"),
        ]
        for step, key, spec in zip(steps[2:5], [None, "sales_cents", "refund_cents"], selections, strict=True):
            counts = tasks.selection_counts(files["ledger.csv"], dict(format="csv", **spec))
            value = summary[key] if key else counts["matched"]
            step.update(source=dict(path="ledger.csv", sha256=summary["source_sha256"]), values={"result": value},
                        selection=counts)
        steps[-1]["values"] = dict(net=summary["net_cents"], used=summary["unique_ids"])
        record["flow"] = dict(programs=["ledger"], calls=steps, instances={"ledger-1": "completed"})
        record["result"]["text"] = json.dumps(summary)
    return record


class LongContext(unittest.TestCase):
    def test_retrieval_requires_every_exact_excerpt_and_its_source_and_turn(self):
        data = long.archive(131072)
        case = next(c for c in long.questions() if c["name"] == "trace")
        rows = data.splitlines()
        lines = [len(rows) * d // 100 + 1 for d in case["depths"]]
        source = dict(path="inventory.txt", sha256=long.digest(data),
                      results=[dict(line=i, clipped=False, text=rows[i-1]) for i in lines])
        text = "Excerpts\n" + json.dumps(source) + "\n\nQuestion: " + case["query"]
        self.assertEqual(long.retrieval_message(text, case["query"], data), source)
        self.assertFalse(long.retrieval_message(text, case["query"] + "?", data))
        self.assertFalse(long.retrieval_message(text, case["query"], data + " "))
        record = dict(result=dict(stop_reason="end_turn", tool_calls=0, text=case["answer"], compactions=0,
                                  usage=dict(input_tokens=240)), request_bytes=[550], omitted_messages=0,
                      exit_code=0, runner=dict(context_length=4096), source_intact=True, searches=[])

        def passes(**changes):
            copy = dict(record, retrieval=dict(dict(source, lines=lines), **changes))
            return all(long.checks(case, copy, 4096, "retrieve", data).values())

        self.assertTrue(passes())
        self.assertFalse(passes(sha256="stale"))
        self.assertFalse(passes(path="other.txt"))
        self.assertFalse(passes(lines=lines[:1], results=source["results"][:1]))
        self.assertFalse(passes(lines=lines[::-1]))
        for change in [dict(clipped=True), dict(text="unrelated"), dict(line=lines[0])]:
            self.assertFalse(passes(results=[source["results"][0], dict(source["results"][1], **change)]))

    def test_named_fields_bind_each_integer_to_the_requested_entity(self):
        cases = long.named_questions()
        self.assertEqual(long.digest(json.dumps(cases, sort_keys=True)),
                         "b255d1cec2affc96e71e0ce21e98f18e2badf9a54f85b78ce8fb25435baf7da4")
        for case in cases:
            keys = case["schema"]["required"]
            values = list(map(int, case["answer"].split(",")))
            for value in values:
                self.assertNotIn(str(value), case["query"] + json.dumps(case["schema"]))
            obj = dict(zip(keys, values, strict=True))
            self.assertTrue(long.exact_answer(case, json.dumps(obj, sort_keys=True)))
            for wrong in [{}, dict(obj, label=1), dict.fromkeys(keys, True), dict.fromkeys(keys, float(values[0]))]:
                self.assertFalse(long.exact_answer(case, json.dumps(wrong)))
            if len(keys) > 1:
                self.assertFalse(long.exact_answer(case, json.dumps(dict(zip(keys, values[::-1])))))

    def test_structured_is_a_separate_workload_with_identical_facts_and_no_schema_answers(self):
        cases = long.structured_questions()
        self.assertEqual(long.digest(json.dumps(cases, sort_keys=True)),
                         "3bd5c627ae054ae4f11c73f9dcfd96adffacc96859b0e7dd8b36acfcf756c33d")
        self.assertEqual(long.digest(json.dumps(long.SCHEMA, sort_keys=True)),
                         "a08e572eddb8b2b905be5afed68c4f67fd0cdd9fbeb3728d32d16a954b54fe9b")
        for plain, case in zip(long.questions(), cases, strict=True):
            self.assertEqual({k: v for k, v in plain.items() if k != "query"},
                             {k: v for k, v in case.items() if k not in {"format", "query"}})
            values = list(map(int, case["answer"].split(",")))
            for value in values:
                self.assertNotIn(str(value), case["query"] + json.dumps(long.SCHEMA))
            text = json.dumps({"crates": values}, indent=2)
            self.assertTrue(long.exact_answer(case, text))
            self.assertFalse(long.exact_answer(plain, text))
            for wrong in ["{}", case["answer"], f"```json\n{text}\n```",
                          json.dumps({"crates": values, "extra": 1}),
                          json.dumps({"crates": list(map(float, values))}),
                          json.dumps({"crates": list(map(str, values))}),
                          json.dumps({"crates": values + values}),
                          '{"crates": [], "crates":' + json.dumps(values) + '}']:
                self.assertFalse(long.exact_answer(case, wrong), wrong)
            if len(values) > 1:
                self.assertFalse(long.exact_answer(case, json.dumps({"crates": values[::-1]})))

    def test_frozen_inputs_positions_and_no_answer_in_the_followup_prompt(self):
        self.assertEqual(long.digest(json.dumps(long.questions(), sort_keys=True)),
                         "4f56b094b9bf599fad829dba11e695c055fcb1e7aa94fb110b8c93fa40d8d929")
        for window, expected in [
            (4096, "9074594cfac2f3101b15e8b4541e83526673154b7755d87a2123a0716f1e9f72"),
            (16384, "0cc345150d6d06575af2a59a45ebf8d3c9361a90254d0c2d02a624d7e3a27815"),
            (32768, "754d83e9524536f5fd94027abf48ee92e2e5f42ee706ffa6d970e4a7ec7e4122"),
            (65536, "d57ec8490006c54c7d949c3186873b126176dcc25a6d9ea98ff5bd1a39b2b600"),
            (131072, "9f48982172c74271d79852e616cfe41526d525d10d7b4c6975f132b02a16d523"),
        ]:
            data = long.archive(window)
            self.assertEqual(long.digest(data), expected)
            rows = data.splitlines()
            for case in long.questions():
                for answer, position in zip(case["answer"].split(","), case["depths"][-len(case["answer"].split(",")):],
                                            strict=True):
                    self.assertEqual(data.count(answer), 1)
                    self.assertIn(answer, rows[len(rows) * position // 100])
                    self.assertNotIn(answer, case["query"])
                if "after" in case:
                    self.assertNotIn(data, long.prompt(case, data, "inline"))
                self.assertNotIn(data, long.prompt(case, data, "search"))

    def test_compaction_omissions_retries_and_small_requests_cannot_claim_full_recall(self):
        case = long.questions()[-1]
        result = dict(stop_reason="end_turn", compactions=0, tool_calls=0, text=case["answer"],
                      usage=dict(input_tokens=117900, cache_read_tokens=113000))
        record = dict(result=result, exit_code=0, runner=dict(context_length=131072), request_bytes=[349000],
                      omitted_messages=0, source_intact=True, searches=[])

        def passed(**changes):
            return all(long.checks(case, dict(record, **changes), 131072, "inline").values())

        self.assertTrue(passed())
        self.assertFalse(passed(runner=dict(context_length=4096)))
        self.assertFalse(passed(source_intact=False))
        self.assertFalse(passed(omitted_messages=2))
        self.assertFalse(passed(request_bytes=[105000, 245000]))
        for change in [dict(compactions=1), dict(tool_calls=1), dict(usage=dict(input_tokens=5500)),
                       dict(text="Answer: " + case["answer"]), dict(stop_reason="max_output_tokens")]:
            self.assertFalse(passed(result=dict(result, **change)))
        searches = [dict(path="inventory.txt", ok=True, depths=[d]) for d in case["depths"]]
        for rows in [[], searches[:1], [dict(row, ok=False) for row in searches], searches]:
            trial = dict(record, searches=rows, result=dict(result, tool_calls=len(rows)))
            checked = long.checks(case, trial, 131072, "search", legacy_depths=True)
            self.assertEqual(checked["evidence"], rows == searches)
            self.assertFalse(long.checks(case, trial, 131072, "search")["evidence"])

    def test_search_hits_need_the_correct_source_line_and_contents(self):
        case = long.questions()[0]
        data = long.archive(131072)
        rows = data.splitlines()
        line = len(rows) * case["depths"][0] // 100 + 1
        hit = dict(line=line, text=rows[line - 1], path="inventory.txt")
        search = dict(ok=True, path="inventory.txt", pattern="Juniper", depths=case["depths"])
        record = dict(result=dict(text=case["answer"], stop_reason="end_turn", tool_calls=1), exit_code=0,
                      runner=dict(context_length=4096), source_intact=True)

        def passed(call):
            trial = dict(record, searches=[call])
            return all(long.checks(case, trial, 4096, "search", data).values())

        self.assertTrue(passed(dict(search, hits=[hit])))
        self.assertFalse(passed(search))
        self.assertFalse(passed(dict(ok=True, path="inventory.txt", pattern="Juniper")))
        for wrong in [[], None, [dict(hit, path="other")], [dict(hit, line=line + 1)], [dict(hit, text="Juniper")],
                      [dict(hit, line=float(line))]]:
            self.assertFalse(passed(dict(search, hits=wrong)))
        record["result"]["tool_calls"] = 2
        self.assertFalse(passed(dict(search, hits=[hit])))


class Lookup(unittest.TestCase):
    def test_questions_and_sources_are_frozen_before_expansion(self):
        self.assertEqual(queries.workload_hash(True, False),
                         "120d760488ee5f88b370b6b040bf4b43628459c436ac099911bfcfd12fe6a6db")
        self.assertEqual(queries.workload_hash(True, True),
                         "0e8858409cd65807a02b61a6eeb9fea1e0c5fff05430e13439e8f19b85e5c894")
        self.assertEqual(queries.workload_hash(True, False, cite=True),
                         "02df78821d645971c4d49905d163aa5f922b8cd7460520d475a7b014e5656513")
        self.assertEqual(queries.workload_hash(True, True, cite=True),
                         "59bdfaa0d4396ca2562ca3e23287e54140b58a3564cf502f8539e7336dae6da9")
        for inventory, transfer, expected in (
            (False, False, "ac647f727bbd34ae811379030d9e17b19a3adaa67774528cef4471112e290b43"),
            (True, False, "6343dca2cfc470180cab311d0c4b225fdb298b4c8b1d5bd2421d1e8326b0b163"),
            (False, True, "368049963e2a0affe05b9996194ad55380b688328b6eaafcab066522baf7904d"),
            (True, True, "bf55d69f410b29621d09472ee8e7c22350f807ba2bcf14fd4244160b32c865a1"),
        ):
            self.assertEqual(queries.workload_hash(inventory, transfer, copy_hint=False), expected)
            fixtures = queries.cases(inventory, transfer)
            self.assertEqual(len(fixtures), 6 if transfer else 10)
            self.assertEqual(sum(c["line"] is None for c in fixtures), 2)
            for c in fixtures:
                text = queries.source(c["variant"])
                fields = [c["field"]]
                request = (lookup.term_prompt(c["question"], inventory) + lookup.answer_prompt(c["question"], fields, inventory)
                           + json.dumps(lookup.answer_schema(fields, inventory)))
                self.assertNotRegex(request, r"\d{5,}")
                cite = lookup.answer_prompt(c["question"], None, inventory) + json.dumps(lookup.answer_schema(None))
                self.assertNotRegex(cite, r"\d")
                if c["line"]:
                    row = text.splitlines()[c["line"] - 1]
                    code = re.search(r"crate (\d+),", row).group(1)
                    self.assertNotIn(code, request)
                    self.assertEqual(text.count("crate " + code + ","), 1)
                else:
                    self.assertNotRegex(text, r"\b" + re.escape(c["name"]) + r"\b")
        original = long.archive(131072)
        self.assertEqual(queries.source("original"), original)
        for variant, changes in (("goods", 6), ("transfer", 4)):
            lines = queries.source(variant).splitlines()
            self.assertEqual(len(lines), 8417)
            self.assertEqual(sum(a != b for a, b in zip(original.splitlines(), lines, strict=True)), changes)
        for generic, inv in zip(queries.cases(), queries.cases(True), strict=True):
            self.assertEqual(generic["question"].split(" Return ")[0], inv["question"])
            self.assertEqual(dict(generic, question=inv["question"]), inv)

    def test_terms_cannot_supply_identifiers_paths_or_unbounded_prompts(self):
        self.assertEqual(lookup.terms('{"terms":["spare parts","wall-mount","spare parts"]}'),
                         ["spare parts", "wall-mount"])
        for items in (["12"], ["item_1"], ["tool/path"], ["look\nhere"], ["--tools"], ["-"], ["x" * 41],
                      [[]], [True], [None], ["ok", 42], [], ["label"] * 9, "item", {}):
            self.assertEqual(lookup.terms(json.dumps({"terms": items})), [])
        for text in ('{"terms":["one"],"terms":["two"]}', '{"terms":["ok"],"id":0}', "{", "[]", "NaN"):
            self.assertEqual(lookup.terms(text), [])
        for fields in ([], ["--flag"], ["a"] * 2, ["_code"], ["a" * 49], list("abcdefghi")):
            with self.assertRaises(ValueError):
                lookup.answer_schema(fields)
        for a, b in [("pack", "packs"), ("battery", "batteries"), ("box", "boxes"), ("brush", "brushes")]:
            self.assertEqual(lookup.number_variant(a), b)
            self.assertEqual(lookup.number_variant(b), a)
        words = ["x" * 19 + " " + "a" * 19 + letter for letter in "abcdefgh"]
        self.assertLessEqual(len(lookup.retry_prompt("β" * 1536, words, True).encode()), 4096)

    def test_exact_excerpts_and_integer_occurrence_are_required_even_on_null_answers(self):
        data = "Station 37: crate 910, items 21.\r\nStation 54: crate 483, items 7.\n"
        excerpt = dict(line=1, text=data.splitlines()[0], clipped=False)
        source = dict(path=lookup.SOURCE, sha256=long.digest(data), lines=[1], results=[excerpt])

        def error(value, inventory=True, **changes):
            record = dict(retrieval=dict(source, **changes), result=dict(text='{"code":' + value + '}'))
            return lookup.check_answer(record, data, ["code"], inventory)[0]

        self.assertIsNone(error("910"))
        self.assertIsNone(error("21", False))
        for value in ("37", "21", "91", "483", "9.1e2", "true", '"910"', '910,"code":910', '910,"bad":0', "NaN"):
            self.assertEqual(error(value), "unsupported_answer")
        self.assertEqual(error("null"), "insufficient_evidence")
        self.assertEqual(error("null", False), "unsupported_answer")
        for changes in (dict(lines=[True]), dict(lines=[0]), dict(lines=[1, 1]), dict(sha256="stale"),
                        dict(path="other"), dict(results=[]), dict(results=[dict(excerpt, text="crate 910")]),
                        dict(results=[dict(excerpt, line=True)]), dict(results=[dict(excerpt, clipped=True)])):
            for value in ("910", "null"):
                self.assertEqual(error(value, **changes), "missing_evidence")

    def test_citation_must_identify_a_returned_line_with_one_unambiguous_crate(self):
        def select(line, content="Station 638: crate 570, items 47.", inventory=True):
            raw = "other crate 100\n" + content
            source = dict(path="source.txt", sha256=long.digest(raw), lines=[2],
                          results=[dict(line=2, text=content, clipped=False)])
            text = json.dumps({"line": line})
            record = dict(retrieval=source, result=dict(text=text))
            result = lookup.check_answer(record, raw, None, inventory)
            self.assertEqual(record["result"]["text"], text)
            return result

        self.assertEqual(select(2), (None, {"line": 2, "crate": 570}))
        self.assertEqual(select(2, "Ticket status changed", False), (None, {"line": 2}))
        self.assertEqual(select(2, "end\r", False), (None, {"line": 2}))
        self.assertEqual(select(2, "β" * 257, False), ("missing_evidence", None))
        self.assertEqual(select(None), ("insufficient_evidence", None))
        for invalid in [1, 3, 570, True, 2.0, "2"]:
            self.assertEqual(select(invalid), ("invalid_citation", None))
        for content in ["no code", "crate 45 and crate 67", "crate 5.6", "crate 0042", "crate 586B",
                        "boxcrate 551", "crate 1234567890123456789"]:
            self.assertEqual(select(2, content), ("invalid_crate", None))

    def test_lookup_retries_only_a_clean_miss_in_one_private_copy(self):
        data = "Depot Δ: crate 14.\n"
        miss = dict(error="retrieve_no_match")
        terms = dict(result=dict(text='{"terms":["label"]}'))
        for expand, steps in [(False, [miss]), (True, [{}]), (True, [dict(error="cli_error")]),
                              (True, [dict(error="unsupported_answer")]), (True, [dict(error="insufficient_evidence")]),
                              (True, [miss, dict(error="invalid_terms")]), (True, [miss, terms, miss])]:
            with patch.object(lookup, "attempt", side_effect=steps) as staged:
                self.assertEqual(lookup.lookup("mue", data, "Where?", ["code"], expand=expand), steps)
                calls = [c.args for c in staged.call_args_list]
                self.assertEqual([c[3] for c in calls], ["initial", "terms", "retry"][:len(steps)])
                self.assertEqual(len({c[1] for c in calls}), 1)
                self.assertFalse(calls[0][1].exists())
                for args in calls:
                    self.assertEqual(args[6], data)
                    flags = lookup.flags(args[2], args[4], args[3])
                    self.assertEqual(flags[flags.index("--tools") + 1], "none")
                    self.assertEqual("--retrieve" in flags, args[3] != "terms")
                    self.assertNotIn(data, args[5])
                if len(steps) == 3:
                    self.assertEqual(calls[-1][5], "[label]\nWhere?")
        with patch.object(lookup, "attempt") as staged:
            for text, question in [("a\0b", "Where?"), ("x\n" * 100001, "Where?"), ("x" * (2**22 + 1), "Where?"),
                                   (data, "  "), (data, "β" * 1537)]:
                with self.assertRaises(ValueError):
                    lookup.lookup("mue", text, question, ["code"], expand=True)
            staged.assert_not_called()


class Supervised(unittest.TestCase):
    def test_output_budget_repeats_keep_the_original_inputs(self):
        for suite, digest in [
            ("validation", "db9cb1cdace13bd99a0d57273d60b6fb6cc92b143bec94edf529799dcda83337"),
            ("challenge", "d60e1135667ee494737bb544daa07ead69b916d82912ce5907ca56bd6eaa524b"),
        ]:
            names = reports.SUBSETS[f"final-{suite}-thinking-16k-2048"]
            cases = [c for c in tasks.SUITES[suite]() if c["name"] in names]
            self.assertEqual(tuple(c["name"] for c in cases), names)
            self.assertEqual(tasks.workload_hash(cases), digest)
            for case in cases:
                default = tasks.flags(case, 16384, 42, "enabled")
                longer = tasks.flags(case, 16384, 42, "enabled", 2048)
                default[default.index("--max-output-tokens") + 1] = "2048"
                self.assertEqual(default, longer)

    def test_separate_frozen_workloads_and_scope(self):
        for suite, count, digest in [
            (challenge(), 13, "c3c489c9550f7de2dc2573ffb0982a220d1600ca7f181242f0808682603e83c6"),
            (holdout(), 6, "7f178b3b4143f6ac54674f074e89c92d5dee17428cb8d202bd945a97f8583f97"),
            (selections(), 3, "c2fcf81c963009fbb15b0906b2caae999d412f8d3ab9f0984f27a062c04c2abf"),
            (replies(), 5, "5cda32fa48d83b0a0da71cdcc21e623b64c3a35c0e633ed8c647d18a780fb10c"),
            (checked(), 3, "0152e8e49f94982959da35c674fd5f983a2c421e7b2f4dd7ee32301c7cf43104"),
            (stock(), 1, "4c255b36a25e3a1f800342d619e53230993e87600f3e8325fcac3624137d6dff"),
            (ledger(), 2, "8bda01fc6db1717c572c491c83d538d27aba71c7b2593f01a79f65267c7d7a43"),
            (ledger_guided(), 2, "51a00aaf9a1359d843bfde554edbec690935fa2456432e51457cce6ce2d5b805"),
            (ledger_transfer(), 2, "70a64a271d2dfcf167c1e399ac596430cd0a27b6b9881546a83853b2767c93a8"),
            (ledger_transfer_guided(), 2, "3523d8baf65c5dc7ecd4d12e6ef4fb831bc508ad1903ed41636418e7212f276f"),
            (ledger_checked(), 4, "67338cd64602585fc662068ecedbca7866af607825931f54158e166494234f0d"),
            (ledger_scale(), 4, "70573d57e09134ea70ff6d76bffba894934564d5e85df0dc626bfd718ce1acb5"),
            (ledger_counted(), 4, "96632e946df479075de5c030d3ad32cba99dfa92c9085bb7fe6ca42adad6d8f5"),
            (ledger_sorted(), 4, "831ac447d8c1c29d6fc4b085cb32881fcde2ae093342dfd6f41f5a3619c69d45"),
            (validation(), 6, "aa904082ff0aa4ea78f9adbacfdf4a3f4efa9e04641c72095823886fcfafab5c"),
            (formulas(), 4, "1d46d43ac467785b391f7bbf479c4aec2fa2fe1dbb2beab843fba9f0e01bdecc"),
            (readback(), 3, "b712c0017a5b855334f2a5ae52af8310f26e87c03fac30956f5b35ade9a11c38"),
            (net(), 1, "8160f8d02f57f6fae4576bae1d5cee891c5de88537825f38de2af17771fe7704"),
            (net_guided(), 1, "44e0b5f0f08b18dcaa5ca759c4f2257d2870d9b10431c6e5434071410bebd28c"),
            (c_api(), 3, "338b7721a70cb29fdd1fe7d7203996523499f87beed69134d6d925f21e42a39b"),
            (c_api_guided(), 3, "ea44972fc1f4eb34b7c9a72ce4f50a203835291c33e8241856e4268bc446aae9"),
        ]:
            self.assertEqual(len(suite), count)
            self.assertEqual(tasks.workload_hash(suite), digest)
            for case in suite:
                args = tasks.flags(case, 16384, 42)
                self.assertEqual("--swarm" in args, "children" in case)
                self.assertEqual("--flow" in args, "flow" in case)
                self.assertNotIn("--slm-rows", args)
                extended = tasks.flags(case, 16384, 42, slm_rows=True)
                extended.remove("--slm-rows")
                self.assertEqual(args, extended)
                self.assertNotIn("run_command", case["tools"])
                self.assertNotIn("http_request", case["tools"])
        with self.assertRaises(ValueError):
            tasks.flags(dict(tools="read_file,run_command"), 16384, 42)

    def test_full_evidence_required_for_every_case(self):
        for case in (case for suite in tasks.SUITES.values() for case in suite()):
            with self.subTest(case=case["name"]):
                record = example(case)
                checks = tasks.checks(case, record, 16384)
                self.assertTrue(all(checks.values()), checks)
                for i in range(len(record["calls"])):
                    changed = deepcopy(record)
                    changed["calls"][i]["state"] = "pending"
                    self.assertFalse(all(tasks.checks(case, changed, 16384).values()), (i, changed["calls"][i]))
                for change in [dict(exit_code=3), dict(result=dict(status="failed")), dict(truncated=True),
                               dict(unrelated_files=["other"]), dict(runner=dict(context_length=32768)),
                               dict(calls=record["calls"] + [call("edit_file", path="other")])]:
                    self.assertFalse(all(tasks.checks(case, dict(record, **change), 16384).values()))
                for path in record["artifacts"]:
                    files = dict(record["artifacts"], **{path: "null"})
                    self.assertFalse(tasks.outputs_match(case, files))

    def test_restricted_trials_keep_the_task_and_check_grants_independently_of_attempts(self):
        for case in c_api_guided() + readback() + validation() + ledger() + ledger_transfer_guided() + ledger_scale():
            with self.subTest(case=case["name"]):
                baseline = tasks.flags(case, 16384, 42)
                flags = tasks.flags(case, 16384, 42, restrict_writes=True)
                paths = sorted(case.get("outputs", {}))
                self.assertEqual(flags, baseline + [item for path in paths for item in ("--write-path", path)])
                if not paths:
                    continue
                record = example(case)
                record["flags"] = flags
                writers = tasks.WRITERS.intersection(case["tools"].split(","))
                self.assertTrue(writers)
                grants = {name: paths for name in writers}
                first = dict(owner="root", purpose="turn", write_paths=grants)
                if "AGENTS.md" in case["files"]:
                    first.update(record["generations"][0])
                record["generations"] = [first]
                self.assertTrue(all(tasks.checks(case, record, 16384).values()))
                for bad in [[], [dict(first, write_paths={})], [dict(first, write_paths=None)],
                            [first, dict(first, write_paths={})], [dict(first, write_paths={}), first],
                            [first, dict(first, owner="child")], [first, dict(first, purpose="compaction")],
                            [dict(first, write_paths={name: paths + ["other"] for name in writers})]]:
                    self.assertFalse(tasks.restricted_requests(case, dict(record, generations=bad)))
                denied = dict(call("write_file", path="other"), is_error=True, error="write_denied")
                record["calls"].append(denied)
                checks = tasks.checks(case, record, 16384)
                self.assertTrue(checks["write_paths"])
                self.assertFalse(checks["scope"])
                self.assertTrue(checks["artifacts"])
                denied["is_error"] = False
                self.assertFalse(tasks.restricted_requests(case, record))
        with self.assertRaises(ValueError):
            tasks.flags(dict(tools="write_file"), 16384, 42, restrict_writes=True)

    def test_formula_hints_change_only_the_prompt_and_supply_no_totals(self):
        originals = {c["name"]: c for c in challenge() + holdout() + validation()}
        for case in formulas():
            original = originals[case["name"]]
            self.assertEqual(dict(case, prompt=original["prompt"]), original)
            self.assertTrue(case["prompt"].startswith(original["prompt"] + "\nCalculator hint: "))
            for _, total in case["calculations"]:
                self.assertNotIn(total, case["prompt"])
            # A correct file without the calculated result still fails.
            trial = example(case)
            trial["calls"] = [c for c in trial["calls"] if c["name"] != "calculate"]
            self.assertFalse(tasks.workflow(case, trial))
            self.assertTrue(tasks.outputs_match(case, trial["artifacts"]))

    def test_readback_hint_keeps_every_requirement_and_counts_only_distinct_matching_bytes(self):
        original = [c for c in formulas() if c.get("readback")]
        for before, case in zip(original, readback(), strict=True):
            self.assertEqual(case, dict(before, prompt=before["prompt"] + "\n" + READBACK_HINT))
            self.assertEqual(tasks.flags(before, 16384, 42), tasks.flags(case, 16384, 42))
            trial = example(case)
            path, = case["outputs"]
            text = trial["artifacts"][path]
            trial["calls"].pop()
            # Overlapping pages, a stale digest and a receipt from before
            # the write cannot make the final readback look complete.
            trial["calls"].insert(0, page(path, text))
            trial["calls"].extend([page(path, text[:3]), page(path, text[1:4], 1),
                                   page(path, text[1:4], 1), dict(page(path, text), sha256="stale")])
            self.assertIn(f"4/{len(text.encode())} bytes", tasks.workflow_issue(case, trial))
            trial["calls"].append(page(path, text[4:], 4))
            self.assertTrue(tasks.workflow(case, trial))

    def test_read_progress_rejects_invalid_ranges_wrong_owners_and_missing_tail_bytes(self):
        text = "a界b"
        last = page("result", "b", 4)
        first = page("result", "a界")
        for invalid in [dict(last, offset=o) for o in (-1, 5, 4.0, "4", None)] + [
                dict(last, page_bytes=n) for n in (-1, 0, True, 1.0, 2, 10**20)] + [
                dict(last, owner="child"), dict(last, state="pending"), dict(last, is_error=True),
                dict(last, path="another"), dict(last, sha256="stale")]:
            with self.subTest(invalid=invalid):
                self.assertEqual(tasks.read_progress([first, invalid], "result", text), (None, 4))
        self.assertEqual(tasks.read_progress([last, first], "result", text), (1, 5))
        self.assertEqual(tasks.read_progress([last, first], "result", text, start=1), (None, 4))
        self.assertEqual(tasks.read_progress([last, first], "result", text, stop=1), (None, 1))
        self.assertEqual(tasks.read_progress([last, first], "result", None), (None, 0))

    def test_net_contract_extends_the_original_without_listing_the_answers(self):
        original = next(c for c in checked() if c["name"] == "reconcile")
        case, = net()
        self.assertEqual(dict(case, contract=original["contract"]), original)
        contract = case["contract"]
        self.assertEqual(dict(contract, artifacts=contract["artifacts"][:3], assertions=contract["assertions"][:2]),
                         original["contract"])
        output = case["outputs"]["net.json"]
        self.assertNotIn(str(output["net_cents"]), json.dumps(contract))
        for key in output["ids"]:
            self.assertNotIn(json.dumps(key), json.dumps(contract))
        self.assertFalse(tasks.verified(case, example(original)))
        for ids in [output["ids"][:-1], output["ids"][::-1], output["ids"] + ["A"], ["A", "B", "F"]]:
            self.assertFalse(tasks.outputs_match(case, {"net.json": json.dumps(dict(output, ids=ids))}))

    def test_ledger_hints_supply_only_the_procedure_and_keep_the_strict_checks(self):
        before, = net()
        case, = net_guided()
        self.assertEqual(case, dict(before, prompt="\n".join([before["prompt"], NET_HINT, READBACK_HINT])))
        self.assertEqual(tasks.flags(before, 16384, 42, slm_rows=True), tasks.flags(case, 16384, 42, slm_rows=True))
        self.assertFalse(any(c.isdigit() for c in case["prompt"]))
        for key in case["outputs"]["net.json"]["ids"]:
            self.assertNotIn(json.dumps(key), case["prompt"])
        record = example(case)
        for tool in ("read_file", "calculate", "write_file"):
            remaining = [c for c in record["calls"] if c["name"] != tool]
            grades = tasks.checks(case, dict(record, calls=remaining), 16384)
            self.assertTrue(grades["artifacts"] and grades["verification"])
            self.assertFalse(grades["workflow"])
        for key in ("paid", "sale", "refund"):
            bad = deepcopy(record)
            bad["result"]["verification"]["artifact_hashes"][key]["selection"]["used"] += 1
            self.assertFalse(tasks.verified(case, bad))

    def test_c_api_requires_the_actual_types_correct_handle_and_both_files(self):
        bindings, bridge, port = c_api()
        for case in (bindings, bridge, port):
            for name in ("mue", "ce"):
                path = "include/" + name + ".h"
                self.assertEqual(case["files"][path], (short.ROOT / path).read_text(encoding="utf8"))
            self.assertFalse(tasks.outputs_match(case, case["files"]))
            # A byte-identical output does not excuse writing a public header.
            trial = example(case)
            trial["calls"].append(call("write_file", path="include/mue.h"))
            self.assertFalse(tasks.checks(case, trial, 16384)["scope"])
        names = bindings["outputs"]["bindings.json"]
        public = bindings["files"]["include/mue.h"]
        legacy = bindings["files"]["include/ce.h"]
        self.assertIn(f"void {names['engine_free']}(MueHandle *handle);", public)
        self.assertIn(f"void {names['control_free']}(MueControlHandle *handle);", public)
        self.assertIn("typedef CeBytes MueBytes;", public)
        self.assertIn(f"{names['length_type']} {names['buffer_length']};\n}} CeBytes;", legacy)
        self.assertIn(f"uint32_t {names['legacy_version']}(void);", legacy)
        wrong = dict(names, engine_free=names["control_free"])
        self.assertFalse(tasks.outputs_match(bindings, {"bindings.json": json.dumps(wrong)}))
        fixed = bridge["outputs"]["src/bridge.c"]
        self.assertEqual(fixed.count("return mue_control_"), 2)
        for old in ("mue_status", "mue_output"):
            new = old.replace("mue_", "mue_control_")
            self.assertIn(new + "(const MueControlHandle *handle);", public)
            for bad in (fixed.replace(new, old), fixed.replace(old, new)):
                self.assertFalse(tasks.outputs_match(bridge, {"src/bridge.c": bad}))
        for path in port["outputs"]:
            old = port["files"][path]
            self.assertFalse(tasks.outputs_match(port, {**port["outputs"], path: old}))
        files = port["outputs"].copy()
        files["src/adapter.c"] = files["src/adapter.c"].replace("// Legacy names: ce_status", "// Legacy names: mue_status")
        self.assertFalse(tasks.outputs_match(port, files))

    def test_c_guide_changes_only_workspace_instructions_and_requires_receipts_on_every_request(self):
        cases = c_api_guided()
        guide = cases[0]["files"]["AGENTS.md"]
        self.assertEqual(len(guide.encode()), 709)
        for answer in cases[0]["outputs"]["bindings.json"].values():
            self.assertNotRegex(guide, rf"\b{answer}\b")
        for name in ("mue_control_status", "mue_control_output", "mue_status", "mue_output", "MueBytes", "MueHandle"):
            self.assertNotIn(name, guide)
        for before, case in zip(c_api(), cases, strict=True):
            self.assertEqual(case, dict(before, files={**before["files"], "AGENTS.md": guide}))
            self.assertEqual(tasks.flags(before, 16384, 42), tasks.flags(case, 16384, 42))
            record = example(case)
            good, = record["generations"]
            for generations in ([], [{}], [good, {}], [{"guide_sha256": "stale"}, good]):
                self.assertFalse(tasks.checks(case, dict(record, generations=generations), 16384)["guide"])
            self.assertTrue(tasks.checks(case, dict(record, generations=[good, good]), 16384)["guide"])

    def test_diagnostics_distinguish_missing_out_of_order_and_incomplete_evidence(self):
        case = next(c for c in challenge() if c["name"] == "two_sources")
        trial = example(case)
        self.assertIsNone(tasks.workflow_issue(case, trial))
        first, second, total, write, check = trial["calls"]
        for calls, reason in [
                ([second, total, write, check], "subtotal from charges.csv"),
                ([write, first, second, total, check], "came after the first write"),
                ([first, second, write, check], "no matching final calculation"),
                ([first, second, write, total, check], "out of order"),
                ([first, second, total, write], "readback of bill.json")]:
            changed = dict(trial, calls=calls, checks={"workflow": False}, grade="failed", name=case["name"])
            self.assertIn(reason, reports.failure("release-challenge-16k", changed, {case["name"]: case}))
            self.assertFalse(tasks.workflow(case, changed))

    def test_diagnostics_locate_changed_lines_and_separate_fixtures_from_tool_errors(self):
        _, bridge, _ = c_api()
        path = "src/bridge.c"
        raw = bridge["outputs"][path]
        for edit, reason in [(bridge["files"][path], "unchanged"), (raw.replace("mue_control_status", "mue_status"),
                                                                  "line 8"), (raw[:-1], "line 17")]:
            self.assertIn(reason, reports.artifact_issue(bridge, {"artifacts": {path: edit}}))
        for case in [next(c for c in challenge() if c["name"] == "fallback_edit"), selections()[-1]]:
            trial = example(case)
            if "failure" in case:
                trial["calls"][0]["error"] = "io"
            self.assertEqual(reports.tool_errors(case, trial), {})
            trial["calls"].extend([dict(trial["calls"][0], path="unrelated")] * 2)
            self.assertEqual(reports.tool_errors(case, trial), {trial["calls"][0]["error"]: 2})

    def test_reply_format_is_separate_from_the_answer_and_tool_evidence(self):
        originals = {c["name"]: c for c in challenge() + selections()}
        for case in replies():
            self.assertEqual({k: v for k, v in case.items() if k != "contract"}, originals[case["name"]])
            self.assertNotIn(case["answer"], json.dumps(case["contract"]))
            record = example(case)
            record["submissions"].insert(0, dict(record["submissions"][0], sha256="rejected"))
            record["submissions"][-1]["tools_visible"] = False
            record["repairs"] = 1
            self.assertTrue(tasks.verified(case, record))
            for change in (dict(sha256="other"), dict(bytes=0), dict(tools_visible=True), dict(calls_before=0)):
                bad = deepcopy(record)
                bad["submissions"][-1].update(change)
                self.assertFalse(tasks.verified(case, bad))
            bad = deepcopy(record)
            bad["result"]["verification"]["reply"]["status"] = "pending"
            self.assertFalse(tasks.verified(case, bad))
            wrong_value = dict(case, answer="wrong")
            checks = tasks.checks(wrong_value, record, 16384)
            self.assertTrue(checks["verification"])
            self.assertFalse(checks["answer"])

    def test_pinned_row_receipts_require_complete_source_hashes_counts_and_exact_facts(self):
        originals = {c["name"]: c for c in challenge() + selections()}
        for case in checked():
            self.assertEqual({k: v for k, v in case.items() if k != "contract"}, originals[case["name"]])
            self.assertNotIn("task_check", case["tools"].split(","))
            self.assertNotIn(case["calculations"][-1][1], json.dumps(case["contract"]))
            record = example(case)
            self.assertTrue(tasks.verified(case, record))
            for source in case["contract"]["artifacts"]:
                if "rows" not in source:
                    continue
                for change in (dict(sha256="stale"), dict(selection={}), dict(selection={"total": True})):
                    bad = deepcopy(record)
                    bad["result"]["verification"]["artifact_hashes"][source["id"]].update(change)
                    self.assertFalse(tasks.verified(case, bad))
            for n in (-1, 2):
                self.assertFalse(tasks.verified(case, dict(record, repairs=n)))
            key = case["contract"]["calculations"][0]["id"]
            for fact in ({}, {key: []}, {key: [dict(numerator="12", denominator="0")]},
                         {key: [dict(numerator="1", denominator="1")]}):
                bad = deepcopy(record)
                bad["result"]["verification"]["facts"] = fact
                self.assertFalse(tasks.verified(case, bad))
            # The host verifies outputs even if the model omitted a required tool.
            missing = dict(record, calls=[c for c in record["calls"] if c["name"] != "calculate"])
            grades = tasks.checks(case, missing, 16384)
            self.assertTrue(grades["verification"])
            self.assertFalse(grades["workflow"])

    def test_stock_requires_both_the_requested_calculation_and_a_matching_final_check(self):
        case, = stock()
        self.assertIn(case["prompt"], (short.ROOT / "usage.md").read_text(encoding="utf8"))
        self.assertNotIn(str(case["outputs"]["report.json"]["kg"]), json.dumps(case["contract"]))
        trial = example(case)
        self.assertTrue(tasks.verified(case, trial))
        trial["calls"][0]["selection"]["used"] += 1
        self.assertFalse(tasks.workflow(case, trial))
        self.assertTrue(tasks.verified(case, trial))
        trial["calls"][-1]["hashes"]["report"]["sha256"] = "stale"
        self.assertFalse(tasks.verified(case, trial))
        trial = example(case)
        trial["result"]["verification"]["facts"]["weight"][0]["numerator"] = "0"
        self.assertFalse(tasks.verified(case, trial))

    def test_ledger_hint_changes_only_the_request_and_transfer_does_not_duplicate_the_first_id(self):
        for plain, guided in [(ledger(), ledger_guided()), (ledger_transfer(), ledger_transfer_guided())]:
            for original, case in zip(plain, guided, strict=True):
                self.assertEqual(case, dict(original, prompt=original["prompt"] + " " + LEDGER_HINT))
                self.assertNotIn(case["summary"]["duplicate_id"], case["prompt"])
                self.assertNotIn(str(case["summary"]["net_cents"]), case["prompt"])
        for case, key, count in zip(ledger_transfer(), ["K-03", "0042"], [2, 3], strict=True):
            self.assertEqual(case["summary"]["duplicate_id"], key)
            self.assertEqual(case["summary"]["unique_ids"], 5)
            self.assertNotEqual(case["files"]["ledger.csv"].splitlines()[1].split(",")[0], key)
            self.assertEqual(example(case)["flow"]["calls"][2]["selection"]["matched"], count)
            for wrong in ["", "42", 42, None, "Q-5", "X3", "92"]:
                self.assertFalse(tasks.outputs_match(case, {"review.json": json.dumps(dict(duplicate_id=wrong))}))
        for original, case in zip(ledger() + ledger_transfer(), ledger_checked(), strict=True):
            condition = dict(op="contains", collection=[None, ""], item={"ref": "artifacts.review.duplicate_id"})
            checks = original["contract"]["assertions"] + [dict(op="not", condition=condition)]
            self.assertEqual(case, dict(original, contract=dict(original["contract"], assertions=checks)))

    def test_ledger_report_cannot_substitute_model_work_for_native_flow_receipts(self):
        original = next(c for c in challenge() if c["name"] == "reconcile")
        self.assertEqual(ledger()[0]["files"], original["files"])
        self.assertIn(ledger()[0]["prompt"], (short.ROOT / "usage.md").read_text(encoding="utf8"))
        for case, net in zip(ledger() + ledger_transfer(), [9180, 3212, 3742, 700], strict=True):
            self.assertNotIn(str(net), json.dumps(case["flow"]))
            trial = example(case)
            self.assertEqual(case["summary"]["net_cents"], net)
            self.assertTrue(tasks.ledger_report(case, trial))
            for count in [-1, 2, None, True, 1.0]:
                self.assertFalse(tasks.verified(case, dict(trial, repairs=count)))
            # A digest of a different proposal cannot establish that the
            # calculated count belongs to the proposal in the report.
            wrong = deepcopy(trial)
            raw = json.dumps({"duplicate_id": "another-id"})
            wrong["artifacts"]["review.json"] = raw
            wrong["flow"]["calls"][1]["sha256"] = long.digest(raw)
            self.assertFalse(tasks.ledger_report(case, wrong))
            for i in range(6):
                for change in [dict(state="pending"), dict(owner="root"), dict(is_error=True)]:
                    bad = deepcopy(trial)
                    bad["flow"]["calls"][i].update(change)
                    self.assertFalse(tasks.ledger_report(case, bad))
            for i, change in [(1, dict(sha256="stale")), (2, dict(values={"result": 1})),
                              (3, dict(source={})), (4, dict(selection={})), (5, dict(values={}))]:
                bad = deepcopy(trial)
                bad["flow"]["calls"][i].update(change)
                self.assertFalse(tasks.ledger_report(case, bad))
            for change in [dict(flow={}), dict(calls=[call("flow_cancel")]),
                           dict(result=dict(text=json.dumps(dict(case["summary"], net_cents=0))))]:
                self.assertFalse(tasks.ledger_report(case, dict(trial, **change)))

    def test_larger_ledger_pairs_change_one_row_and_the_duplicate_but_keep_the_net(self):
        original = ledger_checked()[0]
        cases = ledger_scale()
        for size, index, total, sale, refund in [(32, 26, 59357, *cases[:2]), (128, 122, 284710, *cases[2:])]:
            a, b = (c["files"]["ledger.csv"].splitlines()[1:] for c in (sale, refund))
            self.assertEqual([i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y], [index])
            for case, twin, kind in [(sale, refund, "sale"), (refund, sale, "refund")]:
                rows = list(csv.DictReader(case["files"]["ledger.csv"].splitlines()))
                self.assertEqual(len(rows), size)
                self.assertEqual(case["prompt"], original["prompt"])
                self.assertEqual(case["flow"], original["flow"])
                expected = deepcopy(original["contract"])
                expected["artifacts"][0]["sha256"] = long.digest(case["files"]["ledger.csv"])
                self.assertEqual(case["contract"], expected)
                key = rows[index]["id"]
                self.assertNotIn(key, case["prompt"] + json.dumps(case["contract"]))
                self.assertEqual(case["summary"]["duplicate_id"], key)
                self.assertEqual(case["summary"]["net_cents"], total)
                self.assertEqual([(r["kind"], r["status"]) for r in rows if r["id"] == key], [(kind, "paid")] * 2)
                for rejected, paid_count in [(rows[1]["id"], 1), (rows[4]["id"], 0),
                                             (twin["summary"]["duplicate_id"], 1)]:
                    self.assertEqual(sum(r["status"] == "paid" and r["id"] == rejected for r in rows), paid_count)
                    proposal = {"review.json": json.dumps({"duplicate_id": rejected})}
                    self.assertFalse(tasks.outputs_match(case, proposal))
                self.assertFalse(tasks.ledger_report(case, example(twin)))

    def test_ordered_exports_preserve_every_row_and_require_a_fresh_source_hash(self):
        for before, case in zip(ledger_scale(), ledger_sorted(), strict=True):
            source = case["files"]["ledger.csv"]
            digest = long.digest(source)
            self.assertNotEqual(digest, before["summary"]["source_sha256"])
            self.assertCountEqual(source.splitlines(keepends=True), before["files"]["ledger.csv"].splitlines(keepends=True))
            rows = list(csv.DictReader(source.splitlines()))
            keys = [(row["status"], row["id"]) for row in rows]
            self.assertEqual(keys, sorted(keys))
            contract = deepcopy(before["contract"])
            contract["artifacts"][0]["sha256"] = digest
            self.assertEqual(case, dict(before, files={"ledger.csv": source}, contract=contract,
                                        summary=dict(before["summary"], source_sha256=digest)))
            stale = example(before)
            self.assertTrue(tasks.outputs_match(case, stale["artifacts"]))
            self.assertFalse(tasks.verified(case, stale))
            self.assertFalse(tasks.ledger_report(case, stale))
            self.assertFalse(tasks.workflow(case, stale))

    def test_candidate_count_is_independent_of_the_flow_and_must_precede_the_write(self):
        for original, case in zip(ledger_scale(), ledger_counted(), strict=True):
            self.assertEqual(case, dict(original, prompt=original["prompt"] + " " + COUNT_HINT, count_candidate=True))
            for row in csv.DictReader(case["files"]["ledger.csv"].splitlines()):
                self.assertNotIn(row["id"], case["prompt"])
            trial = example(case)
            read, count, write, check = trial["calls"]
            self.assertTrue(tasks.workflow(case, trial))
            for bad in ([read, write, check], [count, read, write, check], [read, write, count, check]):
                self.assertFalse(tasks.workflow(case, dict(trial, calls=bad)))
                self.assertTrue(tasks.ledger_report(case, dict(trial, calls=bad)))
            for change in [dict(expression="sum(cents)"), dict(filter=dict(status="paid")),
                           dict(unique_by="id"), dict(selection=dict(count["selection"], matched=1)),
                           dict(value={"numerator": "1", "denominator": "1"}), dict(owner="flow:ledger-1"),
                           dict(is_error=True), dict(path="other.csv"), dict(source=dict(count["source"], sha256="old"))]:
                calls = [read, dict(count, **change), write, check]
                self.assertFalse(tasks.workflow(case, dict(trial, calls=calls)), change)

    def test_selection_checks_tool_arguments_counts_and_conflict_reason(self):
        for case in selections():
            for change in [dict(unique_by="other"), dict(error="calculate_filter")] if "conflict" in case else [
                dict(filter={}), dict(unique_by="other"), dict(selection={}),
                dict(filter={"confirmed": 1}), dict(selection=dict(total=4, matched=3, used=3)),
            ]:
                record = example(case)
                record["calls"][0].update(change)
                self.assertFalse(tasks.workflow(case, record))

    def test_correct_read_pages_exact_fractions_and_receipts(self):
        for text in ("aaaaaa", "語言"):
            split = len(text) // 2
            first = page("src", text[:split])
            last = page("src", text[split:], len(text[:split].encode()))
            self.assertEqual(tasks.read_by([first, last], "src", text), 1)
            self.assertIsNone(tasks.read_by([first, first], "src", text))
            self.assertIsNone(tasks.read_by([first, dict(last, sha256="stale")], "src", text))
        case = next(c for c in challenge() if c["name"] == "payout")
        record = example(case)
        for formula in ["sum('gross')", 'sum("gross")']:
            copy = deepcopy(record)
            copy["calls"][0]["expression"] = formula
            self.assertTrue(tasks.workflow(case, copy))
        for entry in ("{}", '{"payout":true}', '{"payout":87.950000000000001}', '{"payout":1,"payout":87.95}'):
            self.assertFalse(tasks.outputs_match(case, {"payout.json": entry}))
        for change in [dict(source={}), dict(value=dict(numerator=89, denominator=1)), dict(expression="87.95")]:
            trial = deepcopy(record)
            trial["calls"][0].update(change)
            self.assertFalse(tasks.workflow(case, trial))
        record["calls"][-1]["hashes"] = {}
        self.assertFalse(tasks.verified(case, record))

    def test_swarm_requires_distinct_read_only_children_and_observed_work(self):
        case = next(c for c in challenge() if c["name"] == "parallel_totals")
        for change in [dict(parent="other"), dict(read_only=False), dict(tools=["write_file"]),
                       dict(status="failed"), dict(text="790")]:
            record = example(case)
            record["agents"]["child-0"].update(change)
            self.assertFalse(tasks.delegation(case, record))
        record = example(case)
        record["calls"][1]["owner"] = "root"
        self.assertFalse(tasks.delegation(case, record))

    def test_sql_checks_behavior_on_multiple_tables_and_rejects_other_statements(self):
        case = next(c for c in challenge() if c["name"] == "sales_sql")
        query = example(case)["artifacts"]["report.sql"]
        self.assertTrue(sql_matches(case, query))
        for other in [query.replace(">=", ">"), query.replace("DESC", "ASC"), query.replace("paid", "void"),
                      query + "; DELETE FROM sales", "SELECT name FROM sqlite_master", "", "x" * 4096]:
            self.assertFalse(sql_matches(case, other))

    def test_additional_tables_detect_wrong_totals_counts_and_missing_zones(self):
        for case in challenge() + holdout() + validation():
            if "sql" not in case:
                continue
            tables = list(sql_variations(case["sql"]))
            self.assertEqual(len({json.dumps(rows) for rows in tables}), 128)
            query = example(case)["artifacts"]["report.sql"]
            old, new = {"sales": (">=", ">"), "shifts": ("DISTINCT ", ""),
                        "parcels": ("LEFT JOIN", "JOIN")}[case["sql"]]
            self.assertTrue(sql_matches(dict(case, tables=tables), query))
            self.assertFalse(sql_matches(dict(case, tables=tables), query.replace(old, new)))
            self.assertTrue(sql_matches(dict(case, tables=tables[:1]), query))
            self.assertFalse(sql_matches(dict(case, tables=tables[:1]), query.replace("SELECT ", "SELECT 1,")))

    def test_validation_join_keeps_empty_zones_and_assignment_requires_the_optimum(self):
        cases = {c["name"]: c for c in validation()}
        sql = cases["empty_zones"]
        query = example(sql)["artifacts"]["report.sql"]
        self.assertTrue(sql_matches(sql, query))
        for other in [query.replace("LEFT JOIN", "JOIN"), query.replace("COALESCE(SUM(p.units),0)", "SUM(p.units)"),
                      query.replace(" AND p.status", " WHERE p.status"), query.replace("delivered", "pending"),
                      query + "; SELECT * FROM zones", "SELECT * FROM sqlite_master", "SELECT random()"]:
            self.assertFalse(sql_matches(sql, other))
        case = cases["assign"]
        self.assertEqual(case["outputs"]["awards.json"], dict(stage="birch", sound="pine", lights="oak", total=43))
        alternative = dict(stage="pine", sound="birch", lights="oak", total=44)
        self.assertFalse(tasks.outputs_match(case, {"awards.json": json.dumps(alternative)}))
        case = cases["pair"]
        trial = example(case)
        self.assertTrue(tasks.delegation(case, trial))
        calls = trial["calls"]
        calls.append(calls.pop(next(i for i, c in enumerate(calls) if c["name"] == "agent_wait")))
        self.assertFalse(tasks.delegation(case, trial))

    def test_schedule_needs_the_first_valid_order(self):
        case = next(c for c in challenge() if c["name"] == "order")
        rules = json.loads(case["files"]["plan.json"])
        solutions = []
        for order in permutations(sorted(rules["jobs"])):
            positions = {job: i for i, job in enumerate(order, 1)}
            if positions[rules["fixed_job"]] != rules["fixed_slot"]:
                continue
            if any(positions[a] > positions[b] for a, b in rules["before"]):
                continue
            neighbors = {frozenset(pair) for pair in zip(order, order[1:])}
            if not any(frozenset(pair) in neighbors for pair in rules["separate"]):
                solutions.append(order)
        self.assertEqual(len(solutions), 4)
        for i, order in enumerate(solutions):
            self.assertEqual(tasks.outputs_match(case, {"order.json": json.dumps(order)}), i == 0)


class PublishedResults(unittest.TestCase):
    """Regrade the distributed reports using their recorded files, calls and receipts."""

    directory = short.ROOT / "reports" / "slm-wide"

    def test_catalog_covers_each_run_once_and_reports_misses_separately(self):
        self.assertEqual(len(set(reports.PUBLISHED)), len(reports.PUBLISHED))
        names = []
        for build in reports.BUILDS:
            for stem, passed, count, time_ms, misses in reports.results(build):
                names.append(stem)
                self.assertEqual(passed + len(misses), count)
                self.assertGreater(time_ms, 0)
                self.assertTrue(all(name and reason for name, reason in misses))
        self.assertCountEqual(names + list(reports.SUPPLEMENTARY), reports.PUBLISHED)

    def test_summary_rejects_dropped_or_replaced_failures_even_when_pass_counts_match(self):
        for stem in ("final-all-4k", "final-inline-named-128k", "final-validation-16k", "final-invoice",
                     "scoped-lookup-4k"):
            with self.subTest(stem=stem):
                report = json.loads((self.directory / (stem + ".json")).read_bytes())
                trials = reports.checked_trials(stem, report)
                failed = [t for t in trials if t["grade"] != "pass"]
                other = next(t for t in trials if t is not failed[0])
                repeated = dict(other, grade=failed[0]["grade"])
                for rows in ([t for t in trials if t is not failed[0]],
                             [repeated if t is failed[0] else t for t in trials]):
                    self.assertEqual(report["passed"], sum(t["grade"] == "pass" for t in rows))
                    with self.assertRaisesRegex(ValueError, "incomplete or inconsistent"):
                        reports.checked_trials(stem, dict(report, trials=rows))
        for source, wrong in [("final-all-4k", "final-all-4k-seed17"),
                              ("final-retrieve-128k", "final-retrieve-named-128k"),
                              ("final-net-16k", "final-net-16k-seed17"),
                              ("final-validation-16k", "final-validation-thinking-16k"),
                              ("scoped-invoice-control", "scoped-invoice"),
                              ("scoped-ledger-control-16k", "scoped-ledger-16k"),
                              ("scoped-validation-16k-seed17", "scoped-validation-control-16k-seed17"),
                              ("scoped-ledger-16k", "scoped-ledger-guided-16k"),
                              ("scoped-lookup-4k", "scoped-lookup-4k-seed17"),
                              ("scoped-inventory-4k", "scoped-inventory-copy-4k"),
                              ("scoped-inventory-copy-4k", "scoped-inventory-cite-4k")]:
            report = json.loads((self.directory / (source + ".json")).read_bytes())
            with self.assertRaises(ValueError):
                reports.checked_trials(wrong, report)

    def test_same_build_controls_need_matching_permissions_and_workload_even_with_the_same_case_names(self):
        stem = "scoped-ledger-16k"
        data = self.measured(stem, 2, 16384)
        guided = self.measured("scoped-ledger-guided-16k", 2, 16384)
        self.assertEqual([t["name"] for t in data["trials"]], [t["name"] for t in guided["trials"]])
        with self.assertRaisesRegex(ValueError, "workload"):
            reports.checked_trials(stem, dict(guided, suite=data["suite"]))
        data["trials"][0]["flags"][-1] = "ledger.csv"
        with self.assertRaisesRegex(ValueError, "task flags"):
            reports.checked_trials(stem, data)
        invoice = self.measured("scoped-invoice", 4)
        invoice["trials"][0]["extra_flags"][1] = "16384"
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            reports.checked_trials("scoped-invoice", invoice)

    def test_summary_rejects_changed_tools_inputs_or_runner_before_showing_a_case(self):
        for stem, count, digest in [("scoped-all-4k", 19, "workload_sha256"),
                                    ("scoped-readonly-16k", 17, "workload_sha256"),
                                    ("scoped-retrieve-named-128k", 7, "archive_sha256"),
                                    ("final-inline-named-32k", 7, "cases_sha256"),
                                    ("scoped-invoice", 4, "contract_file_sha256")]:
            with self.subTest(report=stem):
                data = self.measured(stem, count)
                for change in ({digest: "0" * 64}, {"flags": data["flags"] + ["--tools", "write_file"]},
                               {"ollama": "other"}, {"model": "other"}):
                    with self.assertRaises(ValueError):
                        reports.checked_trials(stem, dict(data, **change))
                if stem in reports.CONTEXT:
                    trial = data["trials"][-1]
                    for field, value in [("prompt_sha256", "0" * 64), ("runner", {"context_length": 0})]:
                        rows = data["trials"][:-1] + [dict(trial, **{field: value})]
                        with self.assertRaises(ValueError):
                            reports.checked_trials(stem, dict(data, trials=rows))

    def test_case_view_keeps_the_settings_and_distinguishes_files_from_tool_evidence(self):
        measured = {name: (passed, n, misses) for name, passed, n, _, misses in reports.results("final", "energy")}
        self.assertEqual(measured["final-validation-16k"][0:2], (0, 1))
        self.assertIn("file checks passed", measured["final-validation-16k"][2][0][1])
        self.assertNotIn("file checks passed", measured["final-validation-thinking-16k"][2][0][1])
        self.assertEqual(list(reports.results("release", "invoice"))[0][1:3], (4, 4))
        self.assertIn("20/22 bytes", measured["final-formulas-16k"][2][0][1])
        ledger_checks = {name: misses for name, _, _, _, misses in reports.results("final", "reconcile")}
        self.assertIn("host contract passed", ledger_checks["final-checked-16k"][0][1])
        self.assertIn("net.json has incorrect fields: ids", ledger_checks["final-checked-16k"][0][1])
        self.assertIn("missing file charge.json", measured["final-validation-thinking-16k"][2][0][1])
        self.assertEqual(list(reports.results("final", "absent_case")), [])
        for task, reason in [("scoped", "glob_files on specs"), ("long_line", "longer reply"),
                             ("literal", "JSON whitespace"), ("surcharge", "no calculator result")]:
            matches = {name: misses for name, _, _, _, misses in reports.results("final", task)}
            key = "final-all-16k" if task == "literal" else "final-extra-16k"
            self.assertIn(reason, matches[key][0][1])

    def test_usage_counts_attempts_and_marks_missing_counters_without_inventing_tokens(self):
        runs = dict(reports.records("final"))
        for key, requests, inputs, outputs in [
            ("final-inline-named-128k", 7, 825622, 130), ("final-retrieve-named-128k", 6, 1342, 108),
            ("final-search-thinking-128k", 25, 22986, 4994), ("final-invoice", 19, 17899, 433),
        ]:
            usage = reports.usage(runs[key])
            self.assertEqual((usage["requests"], usage["input_tokens"], usage["output_tokens"]),
                             (requests, inputs, outputs))
            self.assertFalse(usage["partial"])
            self.assertIsNone(usage["peak_input"])  # Saved counters cover whole turns.
        none = reports.usage(dict(reports.records("final", "inference"))["final-retrieve-named-128k"])
        self.assertEqual((none["requests"], none["input_tokens"], none["output_tokens"]), (0, 0, 0))
        self.assertFalse(none["partial"])
        self.assertEqual(reports.usage(runs["final-challenge-thinking-16k"]), dict(
            elapsed_ms=655688, requests=71, input_tokens=64744, output_tokens=30417, partial=True,
            peak_input=2574, length_hits=17))
        limited = reports.usage(dict(reports.records("final", "payout"))["final-challenge-thinking-16k"])
        self.assertTrue(limited["partial"])
        self.assertEqual((limited["requests"], limited["input_tokens"], limited["output_tokens"]), (6, 4871, 5119))
        self.assertEqual(limited["length_hits"], 4)
        # A prior session snapshot cannot stand in for missing turn counters.
        missing = dict(result={}, request_bytes=[100], accepted_usage=dict(input_tokens=50, output_tokens=2), elapsed_ms=1)
        self.assertTrue(reports.usage([missing])["partial"])
        self.assertEqual(reports.usage([missing])["input_tokens"], 0)

    def measured(self, stem, count, context=None):
        data = json.loads((self.directory / (stem + ".json")).read_bytes())
        self.assertEqual(data["executable_sha256"], reports.BUILDS[stem.split("-")[0]])
        self.assertEqual((data["model"], data["digest"], data["ollama"]),
                         (short.MODEL, reports.MODEL_DIGEST, "0.40.25"))
        self.assertEqual(len(data["trials"]), count)
        self.assertNotIn("stopped", data)
        if context:
            self.assertEqual(data["runner_context_requested"], context)
            self.assertEqual(data["runner_before"]["context_length"], context)
        self.assertEqual(data["passed"], sum(t["grade"] == "pass" for t in data["trials"]))
        return data

    def recheck(self, record, checks):
        self.assertEqual(checks, record["checks"])
        self.assertEqual(record["grade"], "pass" if all(checks.values()) else "failed")

    def test_recovery_supervision_and_delivery_models_and_expected_counterexamples(self):
        for stem in ("model-check", "final-model-check", "scoped-model-check"):
            with self.subTest(report=stem):
                data = json.loads((self.directory / (stem + ".json")).read_bytes())
                self.check_models(data, stem != "model-check")

    def check_models(self, data, delivery):
        models = ["EffectRecovery.tla", "Supervision.tla"]
        if delivery:
            models.append("Delivery.tla")
        self.assertEqual(data["models"], models)
        self.assertEqual(data["tlc_version"], "1.8.0")
        self.assertEqual(data["jar_sha256"], "28db9aefb82351b746c3d87cfab58a9c82ae704ebcc9ee7544b79e68462d6f1b")
        expected = {"correct": None, "supervision": None, "mutant-replay": "NoAutomaticWriteReplay",
                    "mutant-barrier": "NoEffectBeforeBarrier", "mutant-depth": "MaxDepth",
                    "mutant-dedup": "OneActivation", "mutant-gate": "VerifiedPublication", "mutant-owner": "OneWriter"}
        if delivery:
            expected.update({"delivery": None, "mutant-waiver": "RequiredCompletion", "mutant-report": "RequiredReport"})
        self.assertCountEqual([c["case"] for c in data["cases"]], expected)
        for row in data["cases"]:
            violation = expected[row["case"]]
            self.assertTrue(row["passed"])
            self.assertEqual(row["expected_violation"], violation)
            self.assertIn(f"Invariant {violation} is violated" if violation else "No error has been found",
                          row["output"])

    def test_scripted_ledger_controls_cannot_waive_required_work_in_final_build(self):
        examples = short.ROOT / "examples"
        for build in ("release", "final"):
            data = json.loads((self.directory / f"{build}-flow-probe.json").read_bytes())
            self.assertEqual(data["executable_sha256"], reports.BUILDS[build])
            self.assertEqual(data["provider"], "scripted ollama-flow-controls")
            for key, path in [("program", "flows/ledger.json"), ("source", "slm/ledger.csv"),
                              ("contract", "slm/check-ledger.json")]:
                self.assertEqual(data[key + "_sha256"], sha256((examples / path).read_bytes()).hexdigest())
            self.assertIs(data["extra_program"]["required"], False)
            for trial, candidate in zip(data["trials"], ("A", "B"), strict=True):
                self.assertEqual(trial["proposal"], candidate)
                self.assertEqual(trial["receipt"], "verified")
                controls = trial["controls"]
                self.assertEqual([c["name"] for c in controls], ["flow_cancel", "flow_install", "flow_cancel"])
                self.assertTrue(all(c["state"] == "completed" for c in controls))
                self.assertTrue(tasks.ok(controls[-1]))
                if build == "release":
                    self.assertTrue(all(tasks.ok(c) for c in controls))
                    self.assertEqual((trial["steps"], trial["status"], trial["exit"]), ([], "completed", 0))
                    self.assertNotIn("ledger-1", trial["instances"])
                    self.assertIn("secondary", trial["programs"])
                    continue
                self.assertEqual([c["error"] for c in controls], ["flow_required", "flow_report", None])
                self.assertTrue(all(c["is_error"] for c in controls[:2]))
                self.assertEqual(trial["programs"], ["ledger", "reminder"])
                ok = candidate == "A"
                self.assertEqual(trial["instances"], {"ledger-1": "completed" if ok else "failed"})
                self.assertEqual((trial["status"], trial["exit"]), ("completed", 0) if ok else ("failed", 3))
                steps = ["check", "review", "copies", "sales", "refunds", "totals"]
                self.assertEqual(trial["steps"], [[s, False] for s in (steps if ok else steps[:3])])
                if ok:
                    self.assertEqual(short.artifact_json(trial["text"]), ledger()[0]["summary"])

    def test_published_verifier_controls_use_original_invoice_bytes(self):
        example = short.ROOT / "examples" / "slm"
        source = (example / "charges.json").read_bytes()
        contract = (example / "check-invoice.json").read_bytes()
        due = (sum(Decimal(row["amount"]) for row in json.loads(source)) * Decimal("1.055")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP)
        invoices = ['{"due":50.97}', '{"due":51.00,"due":50.97}', '{"due":50.970000000000001}', '{"due":50.9700}']
        for stem in reports.SUPPLEMENTARY:
            if not stem.endswith("-verification-probe"):
                continue
            build = stem.split("-")[0]
            data = json.loads((self.directory / (stem + ".json")).read_bytes())
            self.assertEqual(data["executable_sha256"], reports.BUILDS[build])
            self.assertEqual(data["source_sha256"], sha256(source).hexdigest())
            self.assertEqual(data["contract_sha256"], sha256(contract).hexdigest())
            self.assertEqual(data["provider"], "scripted ollama-text")
            for row, raw in zip(data["trials"], invoices, strict=True):
                self.assertEqual(row["invoice"], raw)
                try:
                    valid = short.artifact_json(raw) == {"due": due}
                except ValueError:
                    valid = False
                # The previous build incorrectly accepted both negative controls.
                expected = (0, "completed", "verified") if valid or build == "previous" else (3, "failed", "failed")
                self.assertEqual((row["exit"], row["status"], row["receipt"]), expected)

    def test_scripted_measurements_consistent_with_samples_and_request_counts(self):
        for stem in reports.SUPPLEMENTARY:
            if not stem.startswith(("release-process", "final-process", "scoped-process")):
                continue
            build = stem.split("-")[0]
            data = json.loads((self.directory / (stem + ".json")).read_bytes())
            self.assertEqual(data["sha256"], reports.BUILDS[build])
            self.assertEqual(data["binary_bytes"], {"release": 19040768, "final": 19041792, "scoped": 19074560}[build])
            self.assertEqual(len(data["startup_ms"]), 7)
            self.assertEqual(data["median_startup_ms"], median(data["startup_ms"]))
            self.assertEqual(data["sample_interval_ms"], 20)
            modes = {"solo": 1, "swarm": 11, "dormant-64": 1}
            expected = [(mode, n) for n in range(1, 4) for mode in modes]
            for row, (mode, index) in zip(data["trials"], expected, strict=True):
                self.assertEqual((row["mode"], row["trial"]), (mode, index))
                self.assertTrue(row["valid"])
                self.assertIsNone(row["error"])
                self.assertEqual(row["model_requests"], modes[mode])
                self.assertEqual(row["reported_requests"], modes[mode])
                samples = row["samples"]
                self.assertEqual(row["peak_rss"], max(s["rss"] for s in samples))
                self.assertEqual(row["cpu_ms"], max(s["cpu_ms"] for s in samples))
                self.assertGreaterEqual(row["wall_ms"], max(s["ms"] for s in samples))
                idle = [s["cpu_ms"] for s in samples if 300 <= s["ms"] <= 1800]
                if mode == "dormant-64":
                    self.assertGreater(len(idle), 1)
                self.assertEqual(row["idle_cpu_ms"], idle[-1] - idle[0] if len(idle) > 1 else None)

    def test_input_limit_and_system_prompt_controls(self):
        before = json.loads((self.directory / "previous-preflight.json").read_bytes())
        self.assertEqual(before["executable_sha256"], reports.BUILDS["previous"])
        self.assertEqual(before["digest"], reports.MODEL_DIGEST)
        for trial, window in zip(before["trials"], [32768, 65536, 131072], strict=True):
            self.assertEqual(trial["context"], window)
            self.assertEqual(trial["runner"]["context_length"], window)
            self.assertEqual((trial["exit_code"], trial["result"]["result"]["text"].strip()), (0, "IRIS"))
            self.assertEqual(trial["long_bytes"], 108000)
            self.assertNotEqual(trial["long_exit"], 0)
            self.assertIn("prompt_limit", trial["error"])
        controls = json.loads((self.directory / "short-system-probes.json").read_bytes())
        self.assertEqual(controls["executable_sha256"], reports.BUILDS["probe"])
        self.assertEqual(controls["digest"], reports.MODEL_DIGEST)
        data, cases = long.archive(4096), long.questions()
        self.assertEqual(controls["archive_sha256"], long.digest(data))
        self.assertEqual(controls["cases_sha256"], long.digest(json.dumps(cases, sort_keys=True)))
        self.assertEqual(len({tuple(g["flags"]) for g in controls["groups"]}), 5)
        for group in controls["groups"]:
            self.assertIn("--instructions", group["flags"])
            for case, trial in zip(cases, group["trials"], strict=True):
                self.assertEqual(trial["name"], case["name"])
                self.assertEqual(trial["prompt_sha256"], long.digest(long.prompt(case, data, "inline")))
                self.recheck(trial, long.checks(case, trial, 4096, "inline", data))

    def recheck_short(self, case, trial):
        self.assertEqual(trial["name"], case["name"])
        files = case.get("files", {}).copy()
        if "artifact" in case:
            key = case["artifact"]
            if trial.get("artifact_present", True):
                files[key] = trial["artifact"]
            else:
                files.pop(key, None)
        # Earlier reports kept only the requested output. Recent ones
        # also retain the names of changed out-of-scope files.
        for key in trial.get("unrelated_files", []):
            self.assertNotEqual(key, case.get("artifact"))
            files[key] = files.get(key, "") + "changed"
        grade = "process_error" if trial["exit_code"] else short.grade(case, trial["result"], trial["calls"], files)
        self.assertEqual(trial["grade"], grade, case["name"])
        unexpected = any(c["name"] in ("write_file", "edit_file") and
                         ("artifact" not in case or not short.matches(c, (c["name"], case["artifact"])))
                         for c in trial["calls"])
        self.assertEqual(trial.get("unexpected_write_attempt", False), unexpected)

    def test_alternative_guidance_keeps_the_same_inputs_permissions_and_deadlines(self):
        names = {"recover", "report", "large", "literal", "route", "scoped", "long_line", "surcharge"}
        cases = [c for c in short.SUITES["all"] + short.SUITES["extra"] if c["name"] in names]
        flags = ["--ollama", short.MODEL, "--slm", "--context-window", "4096",
                 "--model-param", "seed=42", "--tools", short.TOOLS, *short.LIMITS]
        report = json.loads((self.directory / "dev6-guidance-4k.json").read_bytes())
        self.assertEqual(report["executable_sha256"], reports.BUILDS["dev6"])
        self.assertEqual((report["model"], report["digest"], report["ollama"], report["runner_context_requested"]),
                         (short.MODEL, reports.MODEL_DIGEST, "0.40.25", 4096))
        self.assertEqual(report["workload_sha256"], long.digest(json.dumps(cases, sort_keys=True)))
        self.assertEqual([g["name"] for g in report["groups"]], ["paths", "order", "compact"])
        self.assertEqual(len({g["flags"][-1] for g in report["groups"]}), 3)
        for group in report["groups"]:
            self.assertEqual(group["flags"][:-1], flags + ["--instructions"])
            self.assertEqual(group["passed"], sum(t["grade"] == "pass" for t in group["trials"]))
            for case, trial in zip(cases, group["trials"], strict=True):
                self.recheck_short(case, trial)

    def test_short_tasks_use_frozen_cases_and_completed_calls(self):
        for stem, (suite, size, seed) in reports.SHORT.items():
            with self.subTest(report=stem):
                cases = short.SUITES[suite]
                window = size * 1024
                report = self.measured(stem, len(cases), window)
                self.assertEqual(report["workload_sha256"], long.digest(json.dumps(cases, sort_keys=True)))
                self.assertEqual(report["suite"], suite)
                self.assertEqual(report["runner_after"]["context_length"], window)
                self.assertEqual(report["runner_context_after"], window)
                flags = ["--ollama", short.MODEL, "--slm"]
                if size != 16:
                    flags.extend(["--context-window", str(window)])
                flags.extend(["--model-param", f"seed={seed}"])
                if suite != "readonly":
                    flags.extend(["--tools", short.TOOLS])
                self.assertEqual(report["flags"], flags + short.LIMITS)
                for case, trial in zip(cases, report["trials"], strict=True):
                    self.recheck_short(case, trial)
                    if stem.startswith(("release-", "final-", "scoped-")):
                        self.assertIn("unrelated_files", trial)
                        if "artifact" in case:
                            self.assertIn("artifact_present", trial)
                    if suite == "readonly":
                        self.assertFalse(trial.get("unexpected_write_attempt"))

    def test_original_and_packaged_comparisons_at_four_k(self):
        for suffix in ("4k", "4k-seed17"):
            old = json.loads((self.directory.parent / "slm-lfm3" / f"baseline-{suffix}.json").read_bytes())
            new = self.measured(f"final-all-{suffix}", 19, 4096)
            for key in ("suite", "workload_sha256", "model", "digest", "quantization", "ollama",
                        "runner_context_requested", "runner_context_after"):
                self.assertEqual(old[key], new[key])
            # Same seed, permissions and deadlines. Protocol, model options and
            # executable all changed, so this is a whole-system comparison.
            self.assertEqual(old["flags"][old["flags"].index("--model-param"):],
                             new["flags"][new["flags"].index("--model-param"):])
            before = {row["name"] for row in old["trials"] if row["grade"] == "pass"}
            after = {row["name"] for row in new["trials"] if row["grade"] == "pass"}
            self.assertEqual(before - after, {"route"} if suffix == "4k" else {"route", "literal"})
            self.assertEqual(len(after - before), 10)
            for case in short.SUITES["all"]:
                if "artifact" in case or "calculate" in case["calls"]:
                    self.assertIn(case["name"], after)

    def test_windows_repeat_keeps_every_short_grade_and_large_file_retrieval_line(self):
        for stem, (suite, size, _) in reports.SHORT.items():
            if not stem.startswith("scoped-"):
                continue
            with self.subTest(report=stem):
                current, prior = [self.measured(name, len(short.SUITES[suite]), size * 1024)
                                  for name in [stem, stem.replace("scoped-", "final-")]]
                self.assertEqual(current["workload_sha256"], prior["workload_sha256"])
                self.assertEqual(current["flags"], prior["flags"])
                for a, b in zip(current["trials"], prior["trials"], strict=True):
                    self.assertEqual((a["name"], a["grade"]), (b["name"], b["grade"]))
                    self.assertEqual(a["unrelated_files"], [])
        current, prior = [self.measured(f"{build}-retrieve-named-128k", 7, 4096) for build in ("scoped", "final")]
        for key in ("flags", "archive_sha256", "cases_sha256"):
            self.assertEqual(current[key], prior[key])
        for a, b in zip(current["trials"], prior["trials"], strict=True):
            self.assertEqual((a["name"], a["grade"], a["retrieval"]), (b["name"], b["grade"], b["retrieval"]))

    def test_lookup_reports_keep_every_step_and_count_only_actual_requests(self):
        for stem, (mode, transfer, seed) in reports.LOOKUPS.items():
            with self.subTest(stem=stem):
                inventory = mode != "lookup"
                hint, cite = mode == "inventory-copy", mode == "inventory-cite"
                cases = queries.cases(inventory, transfer)
                saved = self.measured(stem, len(cases), 4096)
                trials = reports.checked_trials(stem, saved)
                inputs = outputs = requests = 0
                for case, t in zip(cases, trials, strict=True):
                    raw = queries.source(case["variant"])
                    self.assertEqual(long.digest(raw), t["source_sha256"])
                    steps = t["attempts"]
                    self.recheck(t, queries.checks(case, steps, seed, t["runner"], inventory, copy_hint=hint, cite=cite))
                    self.assertTrue(queries.recorded_steps(case, steps, seed, inventory, copy_hint=hint, cite=cite))
                    self.assertEqual(t["elapsed_ms"], sum(s["elapsed_ms"] for s in steps))
                    self.assertLessEqual(sum(len(s["request_bytes"]) for s in steps), 2)
                    if len(steps) > 1:
                        self.assertEqual(steps[0]["error"], "retrieve_no_match")
                        self.assertNotIn("--retrieve", steps[1]["flags"])
                        self.assertNotIn("retrieval", steps[1])
                        self.assertEqual(steps[1]["stage"], "terms")
                    for s in steps:
                        if not s["request_bytes"]:
                            self.assertEqual((s["error"], s["exit_code"], s["result"]), ("retrieve_no_match", 1, {}))
                            continue
                        self.assertEqual(s["settings"]["tools"], [])
                        usage = s["result"]["usage"]
                        self.assertTrue(0 < usage["output_tokens"] <= 128)
                        self.assertTrue(0 < usage["input_tokens"] <= 4096 - usage["output_tokens"])
                        inputs += usage["input_tokens"]
                        outputs += usage["output_tokens"]
                        requests += 1
                        if s["stage"] != "terms":
                            source = s["retrieval"]
                            self.assertEqual(source["sha256"], t["source_sha256"])
                            self.assertEqual(source["path"], "source.txt")
                            for line, hit in zip(source["lines"], source["results"], strict=True):
                                self.assertEqual(hit, dict(line=line, text=raw.splitlines()[line - 1], clipped=False))
                    last = steps[-1]
                    report = lookup.lookup_report(raw, steps)
                    self.assertEqual(report["requests"], sum(len(s["request_bytes"]) for s in steps))
                    self.assertEqual(report["sha256"], t["source_sha256"])
                    if "error" in last:
                        self.assertEqual(report["error"], last["error"])
                        self.assertFalse({"text", "excerpt", "selection"} & report.keys())
                    else:
                        self.assertEqual(report["text"], last["result"]["text"])
                        if cite:
                            line = short.artifact_json(report["text"])["line"]
                            self.assertIn(line, report["lines"])
                            row = raw.splitlines()[line - 1]
                            crate = int(row.split("crate ")[1].split(",")[0])
                            self.assertEqual(report["selection"], dict(line=line, crate=crate))
                            self.assertEqual(report["excerpt"], row)
                        else:
                            self.assertFalse({"excerpt", "selection"} & report.keys())
                    if case["line"] is None:
                        abstained = last.get("error") == "retrieve_no_match"
                        if last.get("error") == "insufficient_evidence":
                            self.assertTrue(inventory)
                            field = "line" if cite else t["field"]
                            self.assertEqual(short.artifact_json(last["result"]["text"]), {field: None})
                            abstained = True
                        self.assertEqual(t["grade"] == "pass", abstained)
                    else:
                        target = raw.splitlines()[case["line"] - 1]
                        expected = int(target.split("crate ")[1].split(",")[0])
                        text = last["result"].get("text")
                        correct = bool(text) and short.artifact_json(text) == {t["field"]: expected}
                        if cite:
                            correct = (bool(text) and short.artifact_json(text) == {"line": case["line"]}
                                       and last.get("selection") == dict(line=case["line"], crate=expected))
                        present = case["line"] in last.get("retrieval", {}).get("lines", [])
                        self.assertEqual(t["grade"] == "pass", correct and present)
                measured = reports.usage(trials)
                self.assertFalse(measured["partial"])
                self.assertEqual((measured["requests"], measured["input_tokens"], measured["output_tokens"]),
                                 (requests, inputs, outputs))

    def test_lookup_outcomes_separate_row_retrieval_answers_and_missing_products(self):
        # One tuple per seed (42, 17): right rows found, right answers on those rows,
        # correct abstentions on two absent items, model requests excluding warm-up.
        observed = {
            ("lookup", False): ((5, 5, 1, 14), (5, 5, 1, 14)),
            ("inventory", False): ((8, 3, 1, 18), (8, 3, 2, 17)),
            ("inventory-copy", False): ((8, 4, 1, 18), (8, 4, 2, 17)),
            ("inventory-cite", False): ((8, 8, 0, 18), (8, 8, 1, 17)),
            ("lookup", True): ((2, 2, 1, 8), (2, 2, 1, 8)),
            ("inventory", True): ((3, 2, 1, 10), (3, 1, 2, 9)),
            ("inventory-copy", True): ((3, 2, 1, 10), (3, 1, 2, 9)),
            ("inventory-cite", True): ((3, 3, 0, 10), (3, 3, 1, 9)),
        }
        self.assertCountEqual(reports.LOOKUPS.values(),
                              [(mode, transfer, seed) for mode, transfer in observed for seed in (42, 17)])
        for stem, (mode, transfer, seed) in reports.LOOKUPS.items():
            trials = self.measured(stem, 6 if transfer else 10, 4096)["trials"]
            present = [t for t in trials if t["line"] is not None]
            absent = [t for t in trials if t["line"] is None]
            self.assertEqual(len(absent), 2)
            found = sum(t["line"] in t["attempts"][-1].get("retrieval", {}).get("lines", []) for t in present)
            correct = sum(t["grade"] == "pass" for t in present)
            abstained = sum(t["grade"] == "pass" for t in absent)
            self.assertEqual((found, correct, abstained, reports.usage(trials)["requests"]),
                             observed[mode, transfer][(42, 17).index(seed)], stem)
            if transfer:
                rack = next(t for t in trials if t["name"] == "rack")
                initial, = rack["attempts"]
                self.assertEqual(initial["retrieval"]["lines"], [3199])
                self.assertFalse(rack["checks"]["evidence"])
                self.assertIn("omit the requested item", reports.failure(stem, rack, {}))

    def test_lookup_rejects_stale_citations_and_keeps_valid_but_irrelevant_rows_as_misses(self):
        stem = "scoped-inventory-cite-4k"
        data = self.measured(stem, 10, 4096)
        trial = data["trials"][-1]
        self.assertEqual(trial["name"], "charger")
        step, = trial["attempts"]
        self.assertTrue(trial["checks"]["protocol"])
        self.assertFalse(trial["checks"]["exact"])
        self.assertIn("absent item", reports.failure(stem, trial, {}))
        original = step["selection"]
        for replacement in [None, dict(original, crate=0), dict(original, line=1),
                            dict(original, line=float(original["line"])), dict(original, extra=True)]:
            step["selection"] = replacement
            with self.assertRaises(ValueError):
                reports.checked_trials(stem, data)
        step["selection"] = original
        step["result"]["text"] = '{"line":1}'
        with self.assertRaises(ValueError):
            reports.checked_trials(stem, data)

    def test_missing_items_need_an_abstention_and_retries_need_a_clean_miss(self):
        stem = "scoped-inventory-4k"
        data = self.measured(stem, 10, 4096)
        cases = queries.cases(True)
        case = cases[-1]
        trial = data["trials"][-1]
        self.assertEqual(case["name"], "charger")
        step, = trial["attempts"]
        self.assertEqual(step["error"], "insufficient_evidence")
        self.assertEqual(short.artifact_json(step["result"]["text"]), {"charger": None})
        for bad in (dict(step, error="cli_error"), dict(step, error="retrieve_no_match"),
                    dict(step, retrieval={}), dict(step, result=dict(step["result"], text='{"charger":287389}'))):
            self.assertFalse(all(queries.checks(case, [bad], 42, trial["runner"], True, copy_hint=False).values()))
        for change in ("calls", "source", "turn", "tools", "terms", "retry", "receipt", "time", "incomplete"):
            broken = deepcopy(data)
            tire = broken["trials"][1]
            initial, extra, retry = tire["attempts"]
            if change == "calls":
                initial["request_bytes"] = [1024]
            elif change == "source":
                tire["source_sha256"] = "stale"
            elif change == "turn":
                extra["prompt_sha256"] = retry["prompt_sha256"]
            elif change == "tools":
                extra["settings"]["tools"] = ["search_files"]
            elif change == "terms":
                extra["result"]["text"] = '{"terms":["edited"]}'
            elif change == "retry":
                tire["attempts"].append(retry)
                tire["elapsed_ms"] += retry["elapsed_ms"]
            elif change == "receipt":
                retry["retrieval"]["results"][0]["text"] += "changed"
            elif change == "incomplete":
                del retry["settings"]
                retry["error"] = "incomplete_turn"
                retry["result"]["stop_reason"] = "length"
                self.assertFalse(queries.checks(cases[1], tire["attempts"], 42, tire["runner"], True,
                                                copy_hint=False)["protocol"])
            else:
                tire["elapsed_ms"] = 0
            with self.subTest(fault=change), self.assertRaises(ValueError):
                reports.checked_trials(stem, broken)

    def test_context_prompts_runner_and_exact_source_evidence(self):
        for stem, (size, access, fmt, steps, output, thinking, seed) in reports.CONTEXT.items():
            with self.subTest(report=stem):
                cases = long.FORMATS[fmt]()
                data = long.archive(size * 1024)
                window = size * 1024 if access == "inline" else 4096
                report = self.measured(stem, len(cases), window)
                self.assertEqual(report["access"], access)
                self.assertEqual(report["size"], size * 1024)
                self.assertEqual(report.get("answer_format", "json" if report.get("structured") else "plain"), fmt)
                self.assertEqual(report["archive_sha256"], long.digest(data))
                self.assertEqual(report["archive_bytes"], len(data.encode()))
                self.assertEqual(report["rows"], data.count("\n"))
                self.assertEqual(report["cases_sha256"], long.digest(json.dumps(cases, sort_keys=True)))
                large = window > 65536
                flags = ["--ollama", short.MODEL, "--slm", "--context-window", str(window),
                         "--model-param", f"seed={seed}", "--tools", "search_files" if access == "search" else "none",
                         "--max-steps", str(steps), "--max-output-tokens", str(output), "--retries", "0",
                         "--limit-retries", "0", "--request-timeout-seconds", "540" if large else "300",
                         "--idle-timeout-seconds", "530" if large else "290", "--timeout-seconds", "575" if large else "380"]
                if stem.startswith("probe-"):
                    flags += ["--compact-percent", "95"]
                if thinking:
                    flags += ["--thinking", thinking]
                if access == "retrieve":
                    flags += ["--retrieve", "inventory.txt"]
                if fmt == "json":
                    flags += ["--model-param", "format=" + json.dumps(long.SCHEMA, separators=(",", ":"))]
                self.assertEqual(report["flags"], flags)
                for case, trial in zip(cases, report["trials"], strict=True):
                    for k, v in case.items():
                        self.assertEqual(trial[k], v)
                    text = long.prompt(case, data, access)
                    self.assertEqual(trial["prompt_sha256"], long.digest(text))
                    self.assertEqual(trial["prompt_bytes"], len(text.encode()))
                    if access == "search" and stem != "dev3-search-thinking-128k":
                        self.assertGreaterEqual(report["version"], 3)
                        self.assertTrue(all("hits" in call for call in trial["searches"]))
                    if stem.startswith(("release-", "final-", "scoped-")):
                        if trial.get("error") == "retrieve_no_match":
                            self.assertEqual(access, "retrieve")
                            self.assertEqual(trial["request_bytes"], [])
                            self.assertNotIn("saved_settings", trial)
                        else:
                            usable = window - output - max(128, window // 100)
                            self.assertEqual(trial["saved_settings"], dict(
                                context=window, slm=True, thinking_override=thinking, seed=seed,
                                format=long.SCHEMA if fmt == "json" else case.get("schema"),
                                tools=["search_files"] if access == "search" else [],
                                trigger_percent=95 if window >= 16384 else 80,
                                max_steps=steps, max_output_tokens=output,
                                max_prompt_bytes=max(65536, 3 * window), max_context_bytes=max(262144, 3 * window),
                                max_tool_result_bytes=min(8192, max(1024, usable // 2))))
                    legacy = stem == "dev3-search-thinking-128k"
                    if legacy:
                        self.assertEqual(report["version"], 2)
                    self.recheck(trial, long.checks(case, trial, window, access, data, legacy_depths=legacy))

    def test_full_window_failures_on_the_packaged_build_are_value_errors(self):
        """Validate the distinction between input retention, JSON shape and factual recall."""
        for size, passed in ((16, 5), (32, 4), (64, 4), (128, 2)):
            report, previous = [self.measured(f"{build}-inline-named-{size}k", 7, size * 1024)
                                for build in ("scoped", "final")]
            rows = long.archive(size * 1024).splitlines()
            self.assertEqual(report["passed"], passed)
            for key in ("archive_sha256", "cases_sha256", "flags", "runner_before"):
                self.assertEqual(report[key], previous[key])
            for index, (trial, before) in enumerate(zip(report["trials"], previous["trials"], strict=True)):
                for key in ("prompt_sha256", "request_bytes", "saved_settings", "runner", "checks", "result"):
                    self.assertEqual(trial[key], before[key])
                self.assertTrue(all(v for k, v in trial["checks"].items() if k != "exact"))
                self.assertEqual(trial["runner"], report["runner_before"])
                usage = trial["result"]["usage"]
                self.assertGreater(usage["input_tokens"], size * 1024 * 0.88)
                self.assertTrue(0 <= usage["cache_read_tokens"] <= usage["input_tokens"])
                self.assertEqual(usage["cache_read_tokens"] == 0, index == 0)
                self.assertTrue(0 < usage["output_tokens"] <= 128)
                parsed = short.artifact_json(trial["result"]["text"])
                self.assertEqual(set(parsed), set(trial["schema"]["required"]))
                self.assertTrue(all(type(n) is int for n in parsed.values()))
                # Derive the expected values directly from the inventory rows.
                evidence = [rows[len(rows) * depth // 100] for depth in trial["depths"]]
                crates = [int(row.split("crate ")[1].split(",")[0]) for row in evidence if "crate " in row]
                wanted = dict(zip(trial["schema"]["required"], crates, strict=True))
                self.assertEqual(trial["grade"] == "pass", parsed == wanted)

    def test_windows_search_repeat_uses_the_same_file_and_hits_despite_different_usage(self):
        inline = self.measured("scoped-inline-named-128k", 7, 131072)
        named, search, previous = [self.measured(stem, 7, 4096) for stem in (
            "scoped-retrieve-named-128k", "scoped-search-thinking-128k", "final-search-thinking-128k")]
        for report, counters in [(inline, (7, 825622, 130)), (named, (6, 1342, 108)), (search, (25, 23299, 5247))]:
            self.assertEqual(report["archive_sha256"], inline["archive_sha256"])
            usage = reports.usage(report["trials"])
            self.assertFalse(usage["partial"])
            self.assertEqual((usage["requests"], usage["input_tokens"], usage["output_tokens"]), counters)
        self.assertEqual(named["cases_sha256"], inline["cases_sha256"])
        self.assertEqual(search["cases_sha256"], previous["cases_sha256"])
        rows = long.archive(131072).splitlines()
        for trial, before in zip(search["trials"], previous["trials"], strict=True):
            self.assertEqual(trial["grade"], "pass")
            self.assertEqual(trial["searches"], before["searches"])
            self.assertEqual(trial["result"]["text"].strip(), trial["answer"])
            self.assertEqual(trial["result"]["compactions"], int(trial["name"] == "inference"))
            self.assertEqual(len(trial["request_bytes"]), len(trial["searches"]) + 1)
            seen = set()
            for call in trial["searches"]:
                self.assertTrue(call["ok"])
                self.assertEqual(call["path"], "inventory.txt")
                for hit in call["hits"]:
                    self.assertEqual(hit["path"], call["path"])
                    self.assertTrue(1 <= hit["line"] <= len(rows))
                    self.assertEqual(hit["text"], rows[hit["line"] - 1])
                    seen.add(hit["line"])
            self.assertTrue({len(rows) * depth // 100 + 1 for depth in trial["depths"]} <= seen)

    def test_same_inventory_different_access_and_answer_requirements(self):
        plain, named, thinking, search = [self.measured(f"final-{variant}-128k", 7, 4096) for variant in
                                           ("retrieve", "retrieve-named", "retrieve-thinking", "search-thinking")]
        inline = self.measured("final-inline-named-128k", 7, 131072)
        for report in (plain, named, thinking, search):
            self.assertEqual(report["archive_sha256"], inline["archive_sha256"])
        self.assertEqual(plain["cases_sha256"], thinking["cases_sha256"])
        self.assertEqual(plain["cases_sha256"], search["cases_sha256"])
        self.assertEqual(named["cases_sha256"], inline["cases_sha256"])
        for a, b, c in zip(plain["trials"], named["trials"], thinking["trials"], strict=True):
            self.assertEqual(a["retrieval"], b["retrieval"])
            self.assertEqual(a["retrieval"], c["retrieval"])
            for trial in (a, b, c):
                if trial["name"] == "inference":
                    self.assertEqual(trial["error"], "retrieve_no_match")
                    self.assertEqual((trial["result"], trial["request_bytes"]), ({}, []))
                else:
                    self.assertTrue(trial["checks"]["evidence"])
                    self.assertEqual(trial["result"]["model_steps"], 1)
        self.assertIn("longer reply", reports.answer_issue(plain["trials"][0]))
        self.assertEqual(reports.answer_issue(inline["trials"][2]), "wrong value for Willow")
        self.assertIsNone(reports.answer_issue(named["trials"][2]))

    def test_formula_results_and_readbacks_are_independent(self):
        report = self.measured("final-formulas-16k", 4, 16384)
        for case, trial, seen in zip(formulas(), report["trials"], [2, 20, None, 2], strict=True):
            self.assertTrue(trial["checks"]["artifacts"])
            self.assertTrue(tasks.workflow(dict(case, readback=False), trial))
            if seen is not None:
                path, = case["outputs"]
                calls = trial["calls"]
                start = max(i for i, c in enumerate(calls) if c["name"] == "write_file") + 1
                self.assertEqual(tasks.read_progress(calls, path, trial["artifacts"][path], start=start), (None, seen))
                self.assertFalse(trial["checks"]["workflow"])

    def test_longer_generation_comparisons_keep_failed_attempts_and_missing_usage(self):
        runs = dict(reports.records("final"))
        before, after = [], []
        for stem, names in reports.SUBSETS.items():
            original = {t["name"]: t for t in runs[stem.removesuffix("-2048")]}
            for name, repeat in zip(names, runs[stem], strict=True):
                baseline = original[name]
                flags = baseline["flags"].copy()
                flags[flags.index("--max-output-tokens") + 1] = "2048"
                self.assertEqual(repeat["flags"], flags)
                self.assertEqual(reports.usage([baseline])["length_hits"], 3)
                self.assertFalse(baseline["artifacts"])
                self.assertEqual(repeat["checks"]["artifacts"], name in ("energy", "assign"))
                self.assertEqual(repeat["grade"] == "pass", name == "energy")
                if name in ("order", "reconcile"):
                    self.assertEqual(repeat["generations"][-1]["state"], "uncertain")
                    self.assertEqual(repeat["result"]["status"], "paused")
                    self.assertTrue(reports.usage([repeat])["partial"])
                elif name == "energy":
                    self.assertLess(max(g["output_tokens"] for g in repeat["generations"]), 1024)
                else:
                    self.assertFalse(any(c["name"] == "calculate" for c in repeat["calls"]))
                before.append(baseline)
                after.append(repeat)
        self.assertEqual(reports.usage(before), dict(elapsed_ms=279077, requests=17, input_tokens=11843,
                                                    output_tokens=13241, partial=False, peak_input=1402, length_hits=12))
        self.assertEqual(reports.usage(after), dict(elapsed_ms=365812, requests=17, input_tokens=15768,
                                                   output_tokens=14055, partial=True, peak_input=2464, length_hits=5))

    def test_full_file_instruction_repeats_use_the_same_bytes_and_recover_the_missing_pages(self):
        initial = self.measured("final-formulas-16k", 4, 16384)
        files = {t["name"]: t["artifacts"] for t in initial["trials"]}
        for suffix in ("", "-seed17"):
            repeats = self.measured("final-readback-16k" + suffix, 3, 16384)
            for case, trial in zip(readback(), repeats["trials"], strict=True):
                self.assertEqual(trial["artifacts"], files[case["name"]])
                path, = case["outputs"]
                content = trial["artifacts"][path]
                calls = trial["calls"]
                last = max(i for i, c in enumerate(calls) if c["name"] == "write_file" and tasks.ok(c))
                finish, count = tasks.read_progress(calls, path, content, start=last + 1)
                self.assertEqual(count, len(content.encode()))
                self.assertEqual(calls[finish]["sha256"], calls[last]["sha256"])
                self.assertEqual(trial["grade"], "pass")
                if case["name"] == "two_sources" and not suffix:
                    self.assertEqual([(c["max_lines"], c["page_bytes"]) for c in calls[last + 1:]], [(1, 2), (5, 20)])
                    self.assertEqual(tasks.read_progress(calls, path, content, start=last + 1, stop=finish), (None, 2))

    def test_every_restricted_supervised_request_and_write_matches_its_grant(self):
        totals = Counter()
        for stem in reports.RESTRICTED.intersection(reports.SUPERVISED):
            totals["reports"] += 1
            cases = tasks.SUITES[reports.SUPERVISED[stem][0]]()
            trials = self.measured(stem, len(cases), 16384)["trials"]
            for case, trial in zip(cases, trials, strict=True):
                outputs = sorted(case.get("outputs", {}))
                args = trial["flags"]
                self.assertEqual([args[i+1] for i, a in enumerate(args) if a == "--write-path"], outputs)
                self.assertFalse(trial["unrelated_files"])
                writers = set(case["tools"].split(",")) & {"write_file", "edit_file", "apply_patch"}
                if not outputs:
                    self.assertFalse(writers)
                    totals["read_only"] += 1
                    continue
                totals["writable"] += 1
                self.assertTrue(writers)
                for g in trial["generations"]:
                    root = g["owner"] == "root"
                    totals["root" if root else "child"] += 1
                    self.assertEqual(g["purpose"], "turn")
                    self.assertEqual(g["write_paths"], {tool: outputs for tool in writers} if root else {})
                for c in trial["calls"]:
                    if c["name"] not in ("write_file", "edit_file", "apply_patch"):
                        continue
                    self.assertIn(c["name"], writers)
                    self.assertEqual((c["owner"], c["state"]), ("root", "completed"))
                    if c["path"] in outputs:
                        self.assertFalse(c["is_error"])
                        totals[c["name"]] += 1
                    else:
                        self.assertTrue(c["is_error"])
                        self.assertEqual(c["error"], "write_denied")
                        self.assertEqual(trial["name"], "port_adapter")
                        self.assertIn(c["path"], ("include/ce.h", "include/mue.h"))
                        totals["denied"] += 1
        self.assertEqual(totals, Counter(reports=26, read_only=2, writable=80, root=408, child=8,
                                         write_file=83, edit_file=2, denied=7))

    def test_scoped_readbacks_and_delegated_reports_retain_file_permissions(self):
        task = next(c for c in validation() if c["name"] == "energy")
        for suffix in ("", "-seed17"):
            restricted = self.measured("scoped-validation-16k" + suffix, 6, 16384)
            control = self.measured("scoped-validation-control-16k" + suffix, 6, 16384)
            self.assertEqual(restricted["workload_sha256"], control["workload_sha256"])
            missed = ["empty_zones", "energy", "assign"] if suffix else ["empty_zones", "energy"]
            self.assertEqual([r["name"] for r in control["trials"] if r["grade"] != "pass"], missed)
            trials = restricted["trials"]
            by_name = {r["name"]: r for r in trials}
            self.assertTrue(all(r["checks"]["artifacts"] and not r["unrelated_files"] for r in trials))
            self.assertEqual([r["name"] for r in trials if r["grade"] != "pass"], ["energy"])
            tariff = by_name["energy"]
            self.assertIn("20/22 bytes", tasks.workflow_issue(task, tariff))
            self.assertTrue(tasks.workflow(dict(task, readback=False), tariff))
            pair = by_name["pair"]
            self.assertEqual(len(pair["agents"]), 3)
            for g in pair["generations"]:
                self.assertEqual(g["write_paths"], {"write_file": ["labels.json"]} if g["owner"] == "root" else {})
            self.assertNotIn("--write-path", by_name["trace_three"]["flags"])
            self.assertTrue(all("write_paths" not in g for g in by_name["trace_three"]["generations"]))
            guided = self.measured("scoped-readback-16k" + suffix, 3, 16384)
            original = self.measured("final-readback-16k" + suffix, 3, 16384)
            for repeat, prior in zip(guided["trials"], original["trials"], strict=True):
                self.assertEqual(repeat["grade"], "pass")
                self.assertEqual(repeat["artifacts"], prior["artifacts"])
                path, = repeat["artifacts"]
                pages = [(c["offset"], c["page_bytes"]) for c in repeat["calls"]
                         if c["name"] == "read_file" and c.get("path") == path]
                self.assertEqual(pages, [(0, len(repeat["artifacts"][path].encode()))])

    def test_ledger_rejects_an_empty_proposal_despite_a_verified_file(self):
        for prefix, cases in [("scoped-ledger", ledger()), ("scoped-ledger-transfer", ledger_transfer())]:
            for suffix in ("", "-seed17"):
                stem = prefix + "-16k" + suffix
                sale, refund = self.measured(stem, 2, 16384)["trials"]
                self.assertEqual(sale["grade"], "pass")
                self.assertEqual(json.loads(refund["artifacts"]["review.json"]), {"duplicate_id": ""})
                self.assertEqual((refund["exit_code"], refund["result"]["status"]), (3, "failed"))
                self.assertTrue(refund["checks"]["verification"])
                self.assertFalse(refund["checks"]["flow"])
                self.assertNotIn("net_cents", refund["result"]["text"])
                calls = refund["flow"]["calls"]
                self.assertEqual([(c["save"], tasks.ok(c)) for c in calls],
                                 [("check", True), ("review", True), ("copies", False)])
                issue = reports.failure(stem, refund, {c["name"]: c for c in cases})
                self.assertIn("required Flow failed after copies (tool error)", issue)
                self.assertIn("host contract passed", issue)

    def test_ledger_checks_the_final_proposal_and_counts_paid_copies_only(self):
        case = ledger_transfer_guided()[1]
        stem = "scoped-ledger-transfer-guided-16k"
        corrected = self.measured(stem, 2, 16384)["trials"][1]
        writes = [c["sha256"] for c in corrected["calls"] if c["name"] == "write_file" and tasks.ok(c)]
        self.assertEqual(writes, [long.digest(json.dumps(dict(duplicate_id=k))) for k in ("92", "0042")])
        checks = [c["hashes"]["review"]["sha256"] for c in corrected["calls"]
                  if c["name"] == "task_check" and c["verified"]]
        self.assertEqual(checks, writes)
        self.assertEqual(corrected["flow"]["calls"][1]["sha256"], writes[-1])
        self.assertEqual(corrected["flow"]["calls"][2]["selection"]["matched"], 3)
        self.assertEqual(corrected["grade"], "pass")
        stale = deepcopy(corrected)
        stale["flow"]["calls"][1]["sha256"] = writes[0]
        self.assertFalse(tasks.ledger_report(case, stale))
        self.assertFalse(tasks.verified(case, dict(corrected, calls=corrected["calls"][:-1])))
        for name in (stem + "-seed17", "scoped-ledger-transfer-control-16k",
                     "scoped-ledger-transfer-control-16k-seed17"):
            trial = self.measured(name, 2, 16384)["trials"][1]
            self.assertEqual(long.digest(trial["artifacts"]["review.json"]), writes[0])
            copies = trial["flow"]["calls"][-1]
            self.assertTrue(tasks.ok(copies))
            self.assertEqual(copies["selection"], {"total": 10, "matched": 1, "used": 1})
            self.assertEqual((trial["exit_code"], trial["result"]["status"]), (3, "failed"))
            self.assertIn("only one paid row matched", reports.failure(name, trial, {case["name"]: case}))

    def test_id_assertion_runs_keep_the_original_prompts_and_get_one_write_per_proposal(self):
        for suffix in ("", "-seed17"):
            checked = self.measured("scoped-ledger-checked-16k" + suffix, 4, 16384)
            plain = [trial for prefix in ("scoped-ledger-16k", "scoped-ledger-transfer-16k")
                     for trial in self.measured(prefix + suffix, 2, 16384)["trials"]]
            for case, before, after in zip(ledger_checked(), plain, checked["trials"], strict=True):
                self.assertEqual(after["flags"], before["flags"])
                self.assertEqual(after["grade"], "pass")
                self.assertEqual((len(after["generations"]), after["repairs"]), (4, 0))
                self.assertEqual([c["name"] for c in after["calls"]], ["read_file", "write_file", "task_check"])
                self.assertTrue(all(tasks.ok(c) for c in after["calls"]))
                self.assertNotEqual(before["result"]["verification"]["contract_sha256"],
                                    after["result"]["verification"]["contract_sha256"])
                self.assertEqual(json.loads(after["result"]["text"]), case["summary"])
                self.assertTrue(all(tasks.ok(c) for c in after["flow"]["calls"]))

    def test_scaled_ledger_misses_have_a_full_read_and_a_single_paid_match(self):
        for suffix in ("", "-seed17"):
            stem = "scoped-ledger-scale-16k" + suffix
            trials = self.measured(stem, 4, 16384)["trials"]
            self.assertEqual([r["name"] for r in trials if r["grade"] == "pass"], ["sale_32"])
            for case, trial in zip(ledger_scale(), trials, strict=True):
                source = case["files"]["ledger.csv"]
                self.assertEqual(tasks.read_progress(trial["calls"], "ledger.csv", source), (0, len(source.encode())))
                self.assertTrue(trial["checks"]["verification"])
                self.assertEqual([c["name"] for c in trial["calls"]], ["read_file", "write_file", "task_check"])
                self.assertEqual(len(trial["generations"]), 4)
                self.assertTrue(all(g["input_tokens"] < 4096 and g["omitted_messages"] == 0
                                    and g["finish_reason"] != "length" for g in trial["generations"]))
                proposal = json.loads(trial["artifacts"]["review.json"])["duplicate_id"]
                matches = [r["status"] for r in csv.DictReader(source.splitlines()) if r["id"] == proposal]
                steps = trial["flow"]["calls"]
                self.assertEqual(steps[2]["selection"]["matched"], matches.count("paid"))
                if trial["grade"] == "pass":
                    self.assertEqual(matches, ["paid", "paid"])
                    self.assertEqual(json.loads(trial["result"]["text"]), case["summary"])
                else:
                    self.assertEqual(matches, ["paid", "pending"])
                    self.assertEqual((trial["exit_code"], trial["result"]["status"]), (3, "failed"))
                    self.assertEqual(trial["flow"]["instances"], {"ledger-1": "failed"})
                    self.assertEqual([c["save"] for c in steps], ["check", "review", "copies"])
                    self.assertIn("only one paid row matched", reports.failure(stem, trial, {case["name"]: case}))

    def test_paid_count_instruction_has_a_separate_tool_schema_control_and_delivery_check(self):
        for suffix, passed, hits in (("", 1, 15), ("-seed17", 2, 8)):
            base = self.measured("scoped-ledger-scale-16k" + suffix, 4, 16384)
            rows = self.measured("scoped-ledger-scale-rows-16k" + suffix, 4, 16384)
            stem = "scoped-ledger-counted-16k" + suffix
            counted = self.measured(stem, 4, 16384)
            self.assertEqual(rows["workload_sha256"], base["workload_sha256"])
            self.assertEqual(counted["passed"], passed)
            self.assertEqual(reports.usage(counted["trials"])["length_hits"], hits)
            self.assertTrue(reports.usage(counted["trials"])["partial"])
            for case, plain, control, hinted in zip(ledger_counted(), base["trials"], rows["trials"],
                                                    counted["trials"], strict=True):
                self.assertEqual(plain["flags"], [a for a in control["flags"] if a != "--slm-rows"])
                self.assertEqual(hinted["flags"], control["flags"])
                self.assertEqual(short.artifact_json(plain["artifacts"]["review.json"]),
                                 short.artifact_json(control["artifacts"]["review.json"]))
                self.assertEqual(plain["checks"], control["checks"])
                self.assertFalse(any(c["name"] == "calculate" for c in control["calls"]))
                source = case["files"]["ledger.csv"]
                self.assertIsNotNone(tasks.read_by(hinted["calls"], "ledger.csv", source))
                small = case["name"].endswith("_32")
                self.assertEqual(hinted["checks"]["workflow"], small)
                self.assertEqual(hinted["checks"]["artifacts"], small or (case["name"] == "sale_128" and bool(suffix)))
                self.assertTrue(all(g["omitted_messages"] == 0 for g in hinted["generations"]))
                if hinted["grade"] == "pass":
                    self.assertTrue(small and tasks.ledger_report(case, hinted))
                else:
                    self.assertEqual((hinted["exit_code"], hinted["result"]["status"]), (130, "paused"))
                    self.assertEqual(hinted["result"]["verification"]["status"], "pending")
                    self.assertEqual(hinted["flow"]["calls"], [])
                    self.assertIn("required Flow did not start", reports.failure(stem, hinted, {case["name"]: case}))
                    if hinted["artifacts"]:
                        self.assertEqual(len(hinted["generations"]), 12)
                        self.assertTrue(hinted["calls"][-1]["verified"])
                        self.assertEqual(hinted["calls"][-1]["hashes"]["review"]["sha256"],
                                         long.digest(hinted["artifacts"]["review.json"]))
                    else:
                        self.assertEqual(hinted["generations"][-1]["state"], "uncertain")

    def test_ordered_exports_changed_the_large_proposals_without_changing_the_paid_rows_or_the_net(self):
        for suffix in ("", "-seed17"):
            before = self.measured("scoped-ledger-scale-16k" + suffix, 4, 16384)["trials"]
            sorted_rows = self.measured("scoped-ledger-sorted-16k" + suffix, 4, 16384)["trials"]
            for a, b, old, new in zip(ledger_scale(), ledger_sorted(), before, sorted_rows, strict=True):
                self.assertEqual(old["flags"], new["flags"])
                self.assertEqual(new["grade"], "pass")
                self.assertEqual(new["repairs"], 0)
                self.assertEqual(short.artifact_json(new["result"]["text"]), b["summary"])
                self.assertFalse(tasks.verified(a, new))
                self.assertFalse(tasks.ledger_report(a, new))
                for key in ("sales_cents", "refund_cents", "net_cents", "unique_ids", "paid_rows"):
                    self.assertEqual(a["summary"][key], b["summary"][key])
                for step in new["flow"]["calls"][2:5]:
                    self.assertEqual(step["source"]["sha256"], long.digest(b["files"]["ledger.csv"]))
                reads = 8 if not suffix and b["name"] == "refund_128" else 1
                self.assertEqual([c["name"] for c in new["calls"]],
                                 ["read_file"] * reads + ["write_file", "task_check"])
                self.assertTrue(all(tasks.ok(c) for c in new["calls"]))
                self.assertEqual(len(new["generations"]), reads + 3)
                self.assertTrue(all(g["finish_reason"] != "length" for g in new["generations"]))
                self.assertEqual(new["flow"]["calls"][2]["selection"]["matched"], 2)

    def test_guided_ledger_subtotals_have_source_evidence_even_when_the_run_paused(self):
        case, = net_guided()
        source = case["files"]["ledger.csv"]
        expected = ledger()[0]["summary"]
        for suffix in ("", "-seed17"):
            original, = self.measured("final-net-16k" + suffix, 1, 16384)["trials"]
            trial, = self.measured("final-net-guided-16k" + suffix, 1, 16384)["trials"]
            self.assertEqual(trial["flags"], original["flags"])
            self.assertEqual(original["result"]["status"], "paused")
            actions = [c for c in trial["calls"] if tasks.ok(c) and c["name"] == "calculate"]
            for index, key in enumerate(("sales_cents", "refund_cents")):
                view = case["contract"]["artifacts"][index]
                call = actions[index]
                self.assertEqual(call["filter"], view["rows"]["filter"])
                self.assertEqual(call["unique_by"], "id")
                self.assertEqual(call["selection"], tasks.selection_counts(source, view["rows"]))
                self.assertTrue(tasks.computed(call, ("ledger.csv", expected[key]), case["files"]))
            if not suffix:
                self.assertEqual(trial["grade"], "pass")
                self.assertEqual(trial["repairs"], 0)
                self.assertTrue(tasks.computed(actions[2], (None, expected["net_cents"]), case["files"]))
                self.assertEqual(original["result"]["verification"]["status"], "failed")
                self.assertEqual(trial["result"]["verification"]["contract_sha256"],
                                 original["result"]["verification"]["contract_sha256"])
            else:
                self.assertEqual(trial["result"]["status"], "paused")
                self.assertEqual(trial["result"]["verification"]["status"], "pending")
                self.assertEqual(trial["artifacts"], {})
                self.assertEqual(actions[-1]["value"]["value"], expected["sales_cents"] + expected["refund_cents"])

    def test_c_guide_reached_the_model_but_did_not_restrict_its_writes(self):
        cases = c_api_guided()
        port = cases[-1]
        for suffix in ("", "-seed17"):
            original = self.measured("final-c-api-16k" + suffix, 3, 16384)["trials"]
            stem = "final-c-guided-16k" + suffix
            guided = self.measured(stem, 3, 16384)["trials"]
            self.assertEqual(reports.usage(guided)["requests"], 24)
            for case, before, after in zip(cases, original, guided, strict=True):
                self.assertEqual(before["flags"], after["flags"])
                self.assertTrue(before["checks"]["workflow"] and before["checks"]["scope"])
                self.assertFalse(before["checks"]["artifacts"])
                self.assertFalse(after["checks"]["artifacts"])
                self.assertTrue(after["checks"]["guide"])
                self.assertTrue(all("guide_sha256" not in g for g in before["generations"]))
                self.assertEqual(after["unrelated_files"], ["include/mue.h"] if case is port else [])
            self.assertEqual(guided[1]["result"]["status"], "paused")
            trial = guided[-1]
            self.assertTrue(trial["checks"]["completed"])
            self.assertEqual(trial["artifacts"]["src/adapter.h"], port["files"]["src/adapter.h"])
            writes = tasks.unexpected_writes(port, trial)
            self.assertEqual([c["path"] for c in writes], ["include/mue.h", "include/ce.h"])
            for write in writes:
                path = write["path"]
                self.assertTrue(tasks.ok(write))
                self.assertEqual(write["sha256"] == long.digest(port["files"][path]), path == "include/ce.h")
                self.assertTrue(any(c["name"] == "read_file" and tasks.ok(c) and c["path"] == path
                                    and c["sha256"] == write["sha256"]
                                    for c in trial["calls"][trial["calls"].index(write) + 1:]))
            issue = reports.failure(stem, trial, {port["name"]: port})
            self.assertIn("2 attempted, 2 succeeded", issue)
            self.assertIn("unrelated files changed: include/mue.h", issue)

    def test_native_write_paths_protected_the_public_headers_on_both_seeds(self):
        cases = c_api_guided()
        port = cases[-1]
        headers = {"include/mue.h", "include/ce.h"}
        for suffix, attempts, allowed in (("", 4, 4), ("-seed17", 3, 6)):
            control = "scoped-c-control-16k" + suffix
            restricted = "scoped-c-guided-16k" + suffix
            before = self.measured(control, 3, 16384)
            after = self.measured(restricted, 3, 16384)
            for key in ("workload_sha256", "seed", "thinking", "output_tokens", "executable_sha256"):
                self.assertEqual(before[key], after[key])
            # Same model, build, inputs and budgets; only the grants changed.
            with self.assertRaises(ValueError):
                reports.checked_trials(restricted, before)
            with self.assertRaises(ValueError):
                reports.checked_trials(restricted, dict(before, restrict_writes=True))
            for case, old, new in zip(cases, before["trials"], after["trials"], strict=True):
                self.assertEqual(new["flags"], old["flags"] + [
                    arg for path in sorted(case["outputs"]) for arg in ("--write-path", path)])
                self.assertTrue(old["checks"]["guide"] and new["checks"]["guide"])
                self.assertFalse(old["checks"]["artifacts"] or new["checks"]["artifacts"])
                self.assertTrue(new["checks"]["write_paths"])
                self.assertEqual(new["unrelated_files"], [])
                writer = case.get("mutation", "write_file")
                for request in new["generations"]:
                    self.assertEqual(request["write_paths"], {writer: sorted(case["outputs"])})
            for report in (before, after):
                bindings = json.loads(report["trials"][0]["artifacts"]["bindings.json"])
                self.assertEqual(bindings["legacy_version"], "mue_abi_version")
            old = before["trials"][-1]
            self.assertEqual(old["unrelated_files"], ["include/mue.h"])
            changed = tasks.unexpected_writes(port, old)
            self.assertCountEqual([c["path"] for c in changed], headers)
            for c in changed:
                self.assertTrue(tasks.ok(c))
                self.assertEqual(c["sha256"] == long.digest(port["files"][c["path"]]), c["path"] == "include/ce.h")
                self.assertTrue(any(tasks.ok(read) and read["name"] == "read_file" and read["path"] == c["path"]
                                    and read["sha256"] == c["sha256"] for read in old["calls"][old["calls"].index(c)+1:]))
            new = after["trials"][-1]
            refused = tasks.unexpected_writes(port, new)
            self.assertEqual(len(refused), attempts)
            self.assertEqual({c["path"] for c in refused}, headers)
            self.assertTrue(all(c["state"] == "completed" and c["is_error"] and c["error"] == "write_denied"
                                and "receipt" not in c for c in refused))
            writes = [c["path"] for c in new["calls"] if c["name"] == "write_file" and tasks.ok(c)]
            self.assertEqual(len(writes), allowed)
            self.assertEqual(set(writes), set(port["outputs"]))
            self.assertIn("CeBytes", new["artifacts"]["src/adapter.c"])
            self.assertFalse(new["checks"]["scope"])
            self.assertTrue(new["checks"]["workflow"])
            issue = reports.failure(restricted, new, {port["name"]: port})
            self.assertIn(f"{attempts} attempted, 0 succeeded", issue)
            self.assertNotIn("unrelated files changed", issue)

    def test_packaged_sql_artifacts_against_additional_inputs(self):
        for stem, (suite, size, *_) in reports.SUPERVISED.items():
            if not stem.startswith(("final-", "scoped-")) or stem in reports.SUBSETS:
                continue
            cases = tasks.SUITES[suite]()
            for i, case in enumerate(cases):
                if "sql" not in case:
                    continue
                with self.subTest(report=stem, query=case["name"]):
                    record = self.measured(stem, len(cases), size * 1024)["trials"][i]
                    sql = record["artifacts"].get("report.sql", "")
                    extra = dict(case, tables=list(sql_variations(case["sql"])))
                    self.assertEqual(sql_matches(extra, sql), record["checks"]["artifacts"])

    def test_supervised_workflows_and_artifacts(self):
        receipt_ids = {}
        for stem, (suite, size, seed, thinking, output) in reports.SUPERVISED.items():
            with self.subTest(report=stem):
                cases = tasks.SUITES[suite]()
                if stem in reports.SUBSETS:
                    cases = [c for c in cases if c["name"] in reports.SUBSETS[stem]]
                window = size * 1024
                report = self.measured(stem, len(cases), window)
                self.assertEqual((report["suite"], report["seed"], report["thinking"]), (suite, seed, thinking))
                self.assertEqual(report.get("output_tokens", 1024), output)
                row_view = stem in reports.ROW_VIEW
                self.assertEqual(report.get("slm_rows", False), row_view)
                restricted = stem in reports.RESTRICTED
                self.assertIs(report.get("restrict_writes", False), restricted)
                self.assertEqual(report["workload_sha256"], tasks.workload_hash(cases))
                for case, trial in zip(cases, report["trials"], strict=True):
                    self.assertEqual(trial["name"], case["name"])
                    self.assertEqual(trial["flags"], tasks.flags(case, window, seed, thinking, output, row_view,
                                                               restricted))
                    self.recheck(trial, tasks.checks(case, trial, window))
                    if restricted and case.get("outputs"):
                        self.assertTrue(trial["checks"]["write_paths"])
                    if stem.startswith(("dev7-", "release-", "final-", "scoped-")):
                        self.check_writes(trial)
                    if "flow" in case:
                        self.check_ledger_receipts(case, trial)
                    receipt = trial["result"].get("verification") or {}
                    if (stem.startswith(("release-", "final-", "scoped-")) and "contract" in case
                            and receipt.get("status") in ("verified", "failed")):
                        # Runtime receipts hash the full, default-expanded contract.
                        # Repeated tasks with the same checks must keep that identity.
                        contract = json.dumps(case["contract"], sort_keys=True)
                        digest = receipt["contract_sha256"]
                        self.assertRegex(digest, r"\A[0-9a-f]{64}\Z")
                        self.assertEqual(receipt_ids.setdefault(contract, digest), digest)
                    if stem.startswith(("release-", "final-", "scoped-")) and stem not in {
                            "release-holdout-16k", "release-holdout-thinking-16k", "release-checked-16k"}:
                        self.check_generations(trial, window, output)
        self.assertEqual(len(receipt_ids), len(set(receipt_ids.values())))

    def check_ledger_receipts(self, case, trial):
        """Recreate the bytes hashed at each native step, including the full fractions."""
        steps = [s for s in case["flow"]["steps"] if s["op"] == "tool"]
        calls = trial["flow"]["calls"]
        self.assertLessEqual(len(calls), len(steps))
        for step, call in zip(steps, calls):
            self.assertEqual((call["name"], call["save"], call["owner"]),
                             (step["name"], step["save"], "flow:ledger-1"))
            if not tasks.ok(call):
                self.assertTrue(call["is_error"])
                self.assertFalse(trial["checks"]["flow"])
                continue
            if call["name"] == "read_file":
                self.assertEqual(call["sha256"], long.digest(trial["artifacts"]["review.json"]))
                continue
            if call["name"] == "task_check":
                receipt = trial["result"]["verification"]
            else:
                self.assertEqual(call["name"], "calculate")
                receipt = dict(source=call["source"], results={})
                if call["selection"] is not None:
                    receipt["selection"] = call["selection"]
                for name, number in call["values"].items():
                    self.assertIs(type(number), int)
                    receipt["results"][name] = dict(value=number, numerator=str(number),
                                                    denominator="1", decimal_approx=f"{number}.000000000000")
            encoded = json.dumps(receipt, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            self.assertEqual(call["sha256"], long.digest(encoded))

    def check_generations(self, trial, window, output):
        """Reconcile live per-request usage with both the supervisor and the individual agents."""
        requests = trial["generations"]
        self.assertEqual(len(requests), trial["result"]["model_requests"])
        self.assertTrue(1 <= len(requests) <= 22)
        accounted = {owner: dict(input_tokens=0, output_tokens=0) for owner in trial["agents"]}
        unknown = False
        for req in requests:
            self.assertIn(req["owner"], accounted)
            self.assertIn(req["purpose"], {"turn", "compaction"})
            self.assertGreaterEqual(req["omitted_messages"], 0)
            if req["purpose"] == "turn":
                self.assertEqual(req["max_output_tokens"], output)
            if req["finish_reason"] is None:
                # An interrupted or failed request can leave the entire
                # reservation charged without returning any token counters.
                unknown = True
                self.assertIn(req["state"], {"completed", "uncertain"})
                self.assertIsNone(req["input_tokens"])
                self.assertIsNone(req["output_tokens"])
                continue
            self.assertEqual(req["state"], "completed")
            self.assertIn(req["finish_reason"], {"stop", "tool_calls", "length"})
            self.assertTrue(0 < req["input_tokens"] <= window)
            self.assertTrue(0 <= req["output_tokens"] <= req["max_output_tokens"])
            self.assertLessEqual(req["input_tokens"] + req["output_tokens"], window)
            if req["finish_reason"] == "length":
                self.assertEqual(req["output_tokens"], req["max_output_tokens"])
            for key in accounted[req["owner"]]:
                accounted[req["owner"]][key] += req[key]
        for owner, tokens in accounted.items():
            for key, count in tokens.items():
                self.assertEqual(trial["agents"][owner]["usage"][key] or 0, count)
        total = sum(sum(counts.values()) for counts in accounted.values())
        if unknown:
            self.assertGreaterEqual(trial["result"]["charged_tokens"], total)
        else:
            self.assertEqual(trial["result"]["charged_tokens"], total)

    def check_writes(self, trial):
        last = {}
        for item in trial["calls"]:
            if not tasks.ok(item) or item["name"] not in ("write_file", "edit_file"):
                continue
            receipt = item["receipt"]
            if item["name"] == "write_file":
                self.assertIs(type(receipt["written_bytes"]), int)
                self.assertRegex(item["sha256"], r"\A[0-9a-f]{64}\Z")
            else:
                self.assertEqual(receipt["replacements"], 1)
            if "warning" in receipt:
                self.assertTrue(item["path"].lower().endswith(".json"))
                self.assertIn("strict JSON validation", receipt["warning"])
            for path in trial["artifacts"]:
                if tasks.path_is(item, path):
                    last[path] = item
        for path, item in last.items():
            if item["name"] == "write_file" and not trial["truncated"]:
                raw = trial["artifacts"][path].encode()
                self.assertEqual(item["receipt"]["written_bytes"], len(raw))
                self.assertEqual(item["sha256"], sha256(raw).hexdigest())

    def test_invoice_artifacts_and_receipts_at_both_seeds_and_windows(self):
        example = short.ROOT / "examples" / "slm"
        source = (example / "charges.json").read_bytes()
        source_hash = sha256(source).hexdigest()
        contract_hash = sha256((example / "check-invoice.json").read_bytes()).hexdigest()
        subtotal = sum(Decimal(row["amount"]) for row in json.loads(source))
        due = (subtotal * Decimal("1.055")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        pairs = [(w, seed) for w in (4096, 16384) for seed in (42, 17)]
        for stem in reports.INVOICES:
            with self.subTest(report=stem):
                report = self.measured(stem, len(pairs))
                self.assertEqual((report["source_sha256"], report["contract_file_sha256"]),
                                 (source_hash, contract_hash))
                restricted = stem in reports.RESTRICTED
                flags = invoice.FLAGS + (["--write-path", "invoice.json"] if restricted else [])
                self.assertEqual((report["prompt"], report["flags"]), (invoice.PROMPT, flags))
                self.assertEqual(report["expected_due"], str(due))
                for trial, (window, seed) in zip(report["trials"], pairs, strict=True):
                    self.assertEqual(trial["runner_context_requested"], window)
                    self.assertEqual(trial["extra_flags"],
                                     ["--context-window", str(window), "--model-param", f"seed={seed}"])
                    self.recheck(trial, invoice.checks(trial, due, source_hash, trial["artifact"].encode(), restricted))
                    if restricted:
                        self.assertTrue(trial["checks"]["write_paths"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
