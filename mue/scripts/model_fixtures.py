"""Protocol and compaction fixtures. All reasoning here is synthetic test data."""

from collections import Counter
import csv
import json
import socket


def chat(text="", calls=None, reasoning=None, finish=None):
    delta = {"content": text, "tool_calls": calls or []}
    if reasoning is not None:
        delta["reasoning_content"] = reasoning
    return {
        "choices": [{"index": 0, "delta": delta,
                     "finish_reason": finish or ("tool_calls" if calls else "stop")}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 30,
                  "completion_tokens_details": {"reasoning_tokens": 12}},
    }


def call(name, arguments, identity):
    return {"index": 0, "id": identity, "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)}}


def reply(handler, value, status=200):
    body = json.dumps(value).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.wfile.write(body)
    handler.close_connection = True


def hold(handler, scenario):
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream")
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.wfile.write(b": compaction held\n\n")
    handler.wfile.flush()
    scenario.started.set()
    handler.connection.settimeout(15)
    try:
        if handler.connection.recv(1) == b"":
            scenario.disconnected.set()
    except (ConnectionResetError, ConnectionAbortedError):
        scenario.disconnected.set()
    except socket.timeout:
        scenario.errors.append("compaction transport was not closed")
    handler.close_connection = True


def response_object(output, status="completed"):
    return {
        "id": "resp_fixture", "object": "response", "status": status, "output": output,
        "incomplete_details": {"reason": "max_output_tokens"} if status == "incomplete" else None,
        "usage": {"input_tokens": 100, "output_tokens": 30,
                  "output_tokens_details": {"reasoning_tokens": 12},
                  "input_tokens_details": {"cached_tokens": 64}},
    }


def message(text, phase="final_answer"):
    return {"id": "msg_fixture", "type": "message", "role": "assistant",
            "status": "completed", "phase": phase,
            "content": [{"type": "output_text", "text": text, "annotations": []}]}


def ollama(handler, mode, request, number):
    assert request["stream"] and not request["truncate"] and not request["shift"]
    assert not {"stream_options", "max_tokens", "max_completion_tokens", "tool_choice"} & request.keys()
    messages = request["messages"]
    terminal = {"done": True, "done_reason": "stop", "message": {"role": "assistant", "content": ""},
                "eval_count": 8, "prompt_eval_count": 50, "prompt_eval_cached_count": 12}
    fragment = {"done": False, "message": {"role": "assistant", "content": ""}}
    frames = [fragment, terminal]
    if mode == "ollama-error":
        reply(handler, {"error": "invalid configuration"}, 400)
        return
    if mode == "ollama-xml-http":
        reply(handler, {"error": "XML syntax error on line 14: private-fragment"}, 500)
        return
    if mode == "ollama-overflow" and number == 2:
        reply(handler, {"error": "the prompt is longer than the context length currently available to the model; shorten the prompt"}, 400)
        return
    if mode == "ollama-ledger-repair":
        # Deliberately submit a blank ID. The next turn must carry the host
        # rejection, the original CSV and permission to repair the proposal.
        name, args = None, {}
        if number == 1:
            name, args = "read_file", {"path": "ledger.csv"}
        elif number in (2, 4):
            key = ""
            if number == 4:
                assert "assertion 1 is false" in messages[-1]["content"]
                source, = [m["content"] for m in messages if m.get("tool_name") == "read_file"]
                paid = Counter(r["id"] for r in csv.DictReader(source.splitlines()) if r["status"] == "paid")
                key, = [k for k, count in paid.items() if count > 1]
            name, args = "write_file", {"path": "review.json", "content": json.dumps({"duplicate_id": key})}
        elif number == 5:
            name, args = "task_check", {}
        else:
            assert number in (3, 6)
            if number == 6:
                assert json.loads(messages[-1]["content"])["status"] == "verified"
            terminal["message"]["content"] = "Submitted."
        if name:
            fragment["message"]["tool_calls"] = [
                {"id": f"proposal_{number}", "function": {"index": 0, "name": name, "arguments": args}}
            ]
    elif number == 1 and mode != "ollama-text":
        name, args = "read_file", {"path": "numbers.json"}
        if mode in ("ollama-disconnect", "ollama-length", "ollama-malformed", "ollama-undeclared",
                    "ollama-xml-stream", "ollama-duplicate"):
            name, args = "write_file", {"path": "must-not-exist.txt", "content": "bad"}
            if mode == "ollama-disconnect":
                frames.pop()
            elif mode == "ollama-length":
                terminal["done_reason"] = "length"
            elif mode == "ollama-malformed":
                args = json.dumps(args)  # Native arguments must be an object.
            elif mode == "ollama-xml-stream":
                frames[-1] = {"error": "XML syntax error on line 7: private-fragment"}
        elif mode == "ollama-overflow":
            args["path"] = "large.txt"
        elif mode == "ollama-reply":
            name, args = "task_check", {}
        elif mode == "ollama-replay":
            fragment["message"]["thinking"] = "synthetic"
            fragment["message"]["content"] = "Checking."
        elif mode == "ollama-verbose":
            fragment["message"]["thinking"] = "synthetic" * 450
        fragment["message"]["tool_calls"] = [
            {"id": "call_a", "function": {"index": 0, "name": name, "arguments": args}}
        ]
        if mode == "ollama-fold":
            fragment["message"]["tool_calls"] = [
                {"id": f"call_{i}", "function": {"index": i, "name": "read_file",
                                                 "arguments": {"path": f"{i}.log"}}}
                for i in range(3)
            ]
        if mode == "ollama-write-scope":
            fragment["message"]["tool_calls"] = [
                {"id": f"call_{i}", "function": {"index": i, "name": "write_file",
                                                 "arguments": {"path": path, "content": "replacement"}}}
                for i, path in enumerate(("numbers.json", "out/report.txt"))
            ]
        if mode == "ollama-writable-child":
            fragment["message"]["tool_calls"] = [
                {"id": "spawn", "function": {"index": 0, "name": "agent_spawn",
                                             "arguments": {"prompt": "Write a report.", "read_only": False}}}
            ]
        if mode == "ollama-flow-controls":
            reporter = {
                "version": 1, "id": "secondary", "required": False, "report": True,
                "on": {"type": "event", "kind": "agent.completed", "source": "root"},
                "steps": [{"op": "return", "value": "Secondary report."}],
            }
            actions = [("flow_cancel", {"id": "ledger"}), ("flow_install", {"program": reporter}),
                       ("flow_cancel", {"id": "reminder"})]
            fragment["message"]["tool_calls"] = [
                {"id": f"call_{i}", "function": {"index": i, "name": name, "arguments": args}}
                for i, (name, args) in enumerate(actions)
            ]
    elif mode in ("ollama-flow-controls", "ollama-writable-child"):
        assert number == 2
        terminal["message"]["content"] = "LOCAL_OK"
    elif mode == "ollama-write-scope":
        terminal["message"]["content"] = "LOCAL_OK"
    elif mode == "ollama-reply":
        if number == 2:
            receipt = json.loads(messages[-1]["content"])
            assert receipt["status"] == receipt["reply"]["status"] == "pending"
            assert receipt["errors"] == []
            terminal["message"]["content"] = "The code is LOCAL_OK."
        else:
            assert number == 3 and "tools" not in request
            assert any(m["content"] == "The code is LOCAL_OK." for m in messages)
            terminal["message"]["content"] = "LOCAL_OK"
    elif mode == "ollama-overflow" and number == 3:
        assert "tools" not in request and "format" not in request and "stop" not in request["options"]
        assert "[M3 tool]" in messages[-1]["content"]
        fragment["message"]["content"] = "M3: large.txt was read. Evidence is saved."
    else:
        if mode == "ollama-replay":
            assistant = messages[2]
            assert assistant["thinking"] == "synthetic" and assistant["content"] == "Checking."
            assert assistant["tool_calls"][0]["function"]["arguments"] == {"path": "numbers.json"}
            assert messages[3]["tool_name"] == "read_file" and messages[3]["tool_call_id"] == "call_a"
            assert json.loads(messages[3]["content"]) == [3, 8, 13, 21, 34]
        elif mode == "ollama-overflow":
            assert any("[μe context checkpoint" in m["content"] for m in messages)
        elif mode == "ollama-verbose":
            assert messages[1]["content"] == "Complete the fixture task."
            checkpoint = messages[2]["content"]
            assert "[μe context checkpoint" in checkpoint and "numbers.json" in checkpoint
            assert "34" in checkpoint and "synthetic" not in checkpoint
            assert request["tools"] and request["think"]
        elif mode == "ollama-fold":
            assert len(messages) == 6 and request["tools"]
            for i, result in enumerate(messages[3:]):
                assert result["role"] == "tool" and result["tool_name"] == "read_file"
                assert messages[2]["tool_calls"][i]["id"] == result["tool_call_id"] == f"call_{i}"
                assert result["content"] == f"id={i}\nunchanged\n[μe: preceding line repeated 119 more times]\nend\n"
        elif mode == "ollama-undeclared":
            assert "write_file" not in {t["function"]["name"] for t in request["tools"]}
            assert "tool_denied" in messages[-1]["content"]
        else:
            assert not any(m.get("tool_calls") or m["role"] == "tool" for m in messages)
        terminal["message"]["content"] = "LOCAL_OK"
        if mode == "ollama-text":
            reply(handler, terminal)
            return
    body = b"\r\n".join(json.dumps(frame).encode() for frame in frames)
    if mode == "ollama-duplicate" and number == 1:
        body = body.replace(b'"path":', b'"path":"other.txt","path":', 1)
    handler.send_response(200)
    handler.send_header("Content-Type", "application/x-ndjson")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.wfile.write(body)
    handler.close_connection = True


def handle(handler, scenario, request, number):
    mode = scenario.mode
    if mode.startswith("ollama-"):
        ollama(handler, mode, request, number)
        return True

    if mode == "chat-reasoning":
        assert request["reasoning_effort"] == "high"
        assert request["thinking"] == {"type": "enabled"}
        assert "max_tokens" in request and "max_completion_tokens" not in request
        if number == 1:
            first = chat(reasoning="planned ")
            first["choices"][0]["finish_reason"] = None
            handler.sse([first, chat(
                calls=[call("read_file", {"path": "numbers.json"}, "reason-1")], reasoning="step",
            )])
        else:
            assistant = next(m for m in request["messages"] if m["role"] == "assistant")
            assert assistant["reasoning_content"] == "planned step"
            assert any(m.get("tool_call_id") == "reason-1" for m in request["messages"])
            handler.sse([chat("BASELINE_OK", reasoning="checked")])
        return True

    if mode == "responses-compact":
        assert request["reasoning"]["effort"] == "low"
        if request.get("instructions", "").startswith("You are the μe context compactor."):
            assert "tools" not in request
            assert "opaque-compaction-fixture" not in json.dumps(request["input"])
            assert "[M3 tool]" in request["input"][0]["content"]
            scenario.state["summarized"] = True
            output = [message("M2/M3: large.txt was read successfully. Its evidence is saved. Reply BASELINE_OK.")]
        elif number == 1:
            output = [
                {"id": "rs_compact", "type": "reasoning", "encrypted_content": "opaque-compaction-fixture", "summary": []},
                {"id": "fc_compact", "type": "function_call", "call_id": "read-once",
                 "name": "read_file", "arguments": '{"path":"large.txt"}', "status": "completed"},
            ]
        else:
            assert scenario.state["summarized"]
            assert any("[μe context checkpoint" in str(item.get("content", "")) for item in request["input"])
            assert any(item.get("content") == "Complete the fixture task." for item in request["input"])
            output = [message("BASELINE_OK")]
        handler.sse([{"type": "response.completed", "response": response_object(output)}], done=False)
        return True

    if mode.startswith("responses-"):
        assert handler.path == "/v1/responses"
        assert request["store"] is False
        assert request["truncation"] == "disabled"
        assert request["reasoning"]["effort"] == "low"
        assert request["reasoning"]["summary"] == "auto"
        assert "messages" not in request and "max_completion_tokens" not in request
        assert "max_output_tokens" in request
        assert request["tools"][0]["type"] == "function" and "function" not in request["tools"][0]
        output = [message("BASELINE_OK")]
        if number == 1:
            output = [
                {"id": "rs_fixture", "type": "reasoning", "encrypted_content": "opaque-fixture",
                 "summary": [{"type": "summary_text", "text": "Visible fixture summary."}]},
                message("Inspecting.", "commentary"),
                {"id": "fc_fixture", "type": "function_call", "call_id": "response-call",
                 "name": "read_file", "arguments": '{"path":"numbers.json"}', "status": "completed"},
            ]
            if mode in ("responses-incomplete", "responses-broken"):
                output[-1].update(name="write_file", arguments=json.dumps(
                    {"path": "must-not-exist.txt", "content": "bad"}))
            scenario.state["output"] = output
        elif mode in ("responses-sse", "responses-json"):
            items = request["input"]
            offset = next(i for i, item in enumerate(items) if item.get("id") == "rs_fixture")
            assert items[offset:offset + 3] == scenario.state["output"]
            assert items[offset + 3]["type"] == "function_call_output"
            assert items[offset + 3]["call_id"] == "response-call"
        else:
            assert not any(item.get("type") == "function_call" for item in request["input"])
        value = response_object(output, "incomplete" if mode == "responses-incomplete" and number == 1 else "completed")
        if mode == "responses-json":
            reply(handler, value)
        elif mode == "responses-broken" and number == 1:
            handler.sse([{"type": "response.output_item.done", "output_index": 2, "item": output[-1]}], done=False)
        else:
            records = []
            if number == 1:
                records = [
                    {"type": "response.output_text.delta", "output_index": 1, "delta": "Inspect"},
                    {"type": "response.output_text.delta", "output_index": 1, "delta": "ing."},
                    {"type": "response.reasoning_summary_text.delta", "output_index": 0,
                     "summary_index": 0, "delta": "Visible fixture summary."},
                    {"type": "response.function_call_arguments.delta", "output_index": 2, "delta": '{"path":'},
                    {"type": "response.output_item.done", "output_index": 2, "item": output[-1]},
                ]
            records.append({"type": "response." + value["status"], "response": value})
            handler.sse(records, done=False)
        return True

    if mode.startswith("compact-"):
        summarizing = request["messages"][0]["content"].startswith("You are the μe context compactor.")
        if summarizing:
            assert "tools" not in request
            assert "[M" in request["messages"][1]["content"]
            count = scenario.state.get("summaries", 0) + 1
            scenario.state["summaries"] = count
            if mode == "compact-hold" and count == 1:
                hold(handler, scenario)
                return True
            reads = scenario.state["reads"]
            text = f"M3: completed {reads} read_file calls for large.txt. Full evidence is in saved history. Continue the task; reply BASELINE_OK after the required reads."
            handler.sse([chat(text, finish="length" if mode == "compact-bad" else "stop")])
            return True
        checkpoint = any("[μe context checkpoint" in str(m.get("content", "")) for m in request["messages"])
        reads = scenario.state.get("reads", 0)
        if mode == "compact-overflow" and reads and not checkpoint and not scenario.state.get("rejected"):
            scenario.state["rejected"] = True
            reply(handler, {"error": {"code": "context_length_exceeded", "message": "fixture context rejection"}}, 400)
            return True
        if reads:
            assert checkpoint, "context was not summarized"
            assert any(m.get("content") == "Complete the fixture task." for m in request["messages"]), "accepted user prompt changed"
        target = 5 if mode == "compact-many" else 1
        if reads < target:
            scenario.state["reads"] = reads + 1
            handler.sse([chat(calls=[call("read_file", {"path": "large.txt"}, f"read-{reads + 1}")])])
        else:
            handler.sse([chat("BASELINE_OK")])
        return True
    return False
