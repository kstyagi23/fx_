"""Offline proxy checks. No real model or benchmark is used."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

from aiohttp import ClientSession, web

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from meter import Meter, Observation


async def start(app: web.Application):
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    return runner, port


class MeterTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_body_tool_calls_reasoning_and_usage_are_forwarded(self):
        expected_body = b'{"model":"fixture","stream":true,"messages":[{"role":"user","content":"unique-private-prompt"}]}'
        secret = "unit-test-secret-canary"
        fragments = [
            b'data: {"id":"call-123","model":"fixture","choices":[{"delta":{"reasoning_content":"private',
            b' thought"}}]}\r\n\r\ndata: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"a","function":{"name":"foo","arguments":"{\\"x\\":"}}]}}]}\n\n',
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"1}"}}]},"finish_reason":"tool_calls"}]}\n\n',
            b'data: {"choices":[],"usage":{"prompt_tokens":100,"completion_tokens":12,"total_tokens":112,"prompt_tokens_details":{"cached_tokens":20},"completion_tokens_details":{"reasoning_tokens":7}}}\n\ndata: [DONE]\n\n',
        ]
        received = {}

        async def upstream(request):
            received["body"] = await request.read()
            received["authorization"] = request.headers.get("Authorization")
            response = web.StreamResponse(status=200, headers={"Content-Type": "text/event-stream"})
            await response.prepare(request)
            for fragment in fragments:
                await response.write(fragment)
                await asyncio.sleep(0.01)
            await response.write_eof()
            return response

        app = web.Application()
        app.router.add_post("/v1/chat/completions", upstream)
        upstream_runner, upstream_port = await start(app)
        with tempfile.TemporaryDirectory() as directory:
            records = Path(directory) / "calls.jsonl"
            async with Meter(f"http://127.0.0.1:{upstream_port}/v1/chat/completions", records,
                             {"benchmark": "diagnostic", "task_id": "unit"}) as meter:
                proxy_runner, proxy_port = await start(meter.application())
                try:
                    async with ClientSession(auto_decompress=False) as client:
                        async with client.post(
                            f"http://127.0.0.1:{proxy_port}/v1/chat/completions",
                            data=expected_body,
                            headers={"Authorization": f"Bearer {secret}", "Content-Type": "application/json"},
                        ) as response:
                            self.assertEqual(response.status, 200)
                            self.assertEqual(await response.read(), b"".join(fragments))
                finally:
                    await proxy_runner.cleanup()
            self.assertEqual(received["body"], expected_body)
            self.assertEqual(received["authorization"], f"Bearer {secret}")
            raw = records.read_text(encoding="utf-8")
            self.assertNotIn(secret, raw)
            self.assertNotIn("unique-private-prompt", raw)
            self.assertNotIn("private thought", raw)
            rows = [json.loads(line) for line in raw.splitlines()]
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual((row["input_tokens"], row["output_tokens"], row["total_tokens"]), (100, 12, 112))
            self.assertEqual((row["cached_input_tokens"], row["cache_read_tokens"], row["reasoning_tokens"]), (20, 20, 7))
            self.assertEqual(row["usage_source"], "provider_reported")
            self.assertEqual(row["finish_reason"], "tool_calls")
            self.assertTrue(row["request_succeeded"])
            self.assertTrue(row["response_was_sse"])
            self.assertIsNotNone(row["ttft_seconds"])
            self.assertGreater(row["observed_generation_window_seconds"], 0)
        await upstream_runner.cleanup()

    async def test_http_error_status_retry_after_and_body_are_not_rewritten(self):
        body = b'{"error":{"message":"private upstream detail"}}'

        async def upstream(request):
            return web.Response(status=429, body=body, headers={"Retry-After": "12", "Content-Type": "application/json"})

        app = web.Application()
        app.router.add_post("/v1/chat/completions", upstream)
        upstream_runner, upstream_port = await start(app)
        with tempfile.TemporaryDirectory() as directory:
            records = Path(directory) / "calls.jsonl"
            async with Meter(f"http://127.0.0.1:{upstream_port}/v1/chat/completions", records,
                             {"benchmark": "diagnostic"}) as meter:
                proxy_runner, proxy_port = await start(meter.application())
                try:
                    async with ClientSession() as client:
                        for _ in range(2):
                            async with client.post(f"http://127.0.0.1:{proxy_port}/v1/chat/completions",
                                                   json={"model": "fixture", "stream": True}) as response:
                                self.assertEqual(response.status, 429)
                                self.assertEqual(response.headers["Retry-After"], "12")
                                self.assertEqual(await response.read(), body)
                finally:
                    await proxy_runner.cleanup()
            raw = records.read_text(encoding="utf-8")
            self.assertNotIn("private upstream detail", raw)
            rows = [json.loads(line) for line in raw.splitlines()]
            self.assertEqual(len(rows), 2)  # The proxy makes no retries of its own.
            self.assertTrue(all(row["http_status"] == 429 for row in rows))
            self.assertTrue(all(row["usage_source"] == "unavailable" for row in rows))
            self.assertTrue(all(not row["request_succeeded"] for row in rows))
        await upstream_runner.cleanup()

    async def test_truncated_stream_is_not_marked_successful(self):
        body = b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'

        async def upstream(request):
            return web.Response(body=body, headers={"Content-Type": "text/event-stream"})

        app = web.Application()
        app.router.add_post("/v1/chat/completions", upstream)
        upstream_runner, upstream_port = await start(app)
        with tempfile.TemporaryDirectory() as directory:
            records = Path(directory) / "calls.jsonl"
            async with Meter(f"http://127.0.0.1:{upstream_port}/v1/chat/completions", records,
                             {"benchmark": "diagnostic"}) as meter:
                proxy_runner, proxy_port = await start(meter.application())
                try:
                    async with ClientSession() as client:
                        async with client.post(
                            f"http://127.0.0.1:{proxy_port}/v1/chat/completions",
                            json={"model": "fixture", "stream": True},
                        ) as response:
                            self.assertEqual(await response.read(), body)
                finally:
                    await proxy_runner.cleanup()
            row = json.loads(records.read_text(encoding="utf-8").strip())
            self.assertTrue(row["upstream_complete"])
            self.assertFalse(row["stream_done_marker"])
            self.assertFalse(row["request_succeeded"])
            self.assertEqual(row["usage_source"], "unavailable")
        await upstream_runner.cleanup()

    def test_non_streamed_usage_is_not_misrepresented_as_ttft(self):
        obs = Observation(10.0, {"model": "fixture", "stream": False}, "")
        obs.json_response(
            b'{"model":"fixture","choices":[{"message":{"content":"hi"},"finish_reason":"stop"}],'
            b'"usage":{"prompt_tokens":2,"completion_tokens":1}}', 12.0,
        )
        fields = obs.fields(12.0)
        self.assertEqual(fields["total_tokens"], 3)
        self.assertIsNone(fields["ttft_seconds"])
        self.assertIsNone(fields["observed_generation_window_seconds"])

    def test_responses_usage_and_fragmented_sse(self):
        obs = Observation(10.0, {"model": "fixture", "stream": True}, "")
        obs.response_was_sse = True
        obs.feed_sse(b'data: {"type":"response.output_text.delta","delta":"a"}\r', 11.0)
        obs.feed_sse(b'\n\r\ndata: {"type":"response.output_text.delta","delta":"b"}\n\n', 12.0)
        obs.feed_sse(b'data: {"type":"response.output_text.delta","delta":"c"}\n\n', 13.0)
        obs.feed_sse(
            b'data: {"type":"response.completed","response":{"model":"fixture",'
            b'"usage":{"input_tokens":9,"output_tokens":3,'
            b'"input_tokens_details":{"cached_tokens":2},'
            b'"output_tokens_details":{"reasoning_tokens":1}}}}\n\n', 14.0,
        )
        fields = obs.fields(14.0)
        self.assertEqual(fields["input_tokens"], 9)
        self.assertEqual(fields["output_tokens"], 3)
        self.assertEqual(fields["reasoning_tokens"], 1)
        self.assertEqual(fields["cached_input_tokens"], 2)
        self.assertEqual(fields["ttft_seconds"], 2.0)  # split frame arrives at t=12
        self.assertEqual(fields["observed_generation_window_seconds"], 1.0)


if __name__ == "__main__":
    unittest.main()
