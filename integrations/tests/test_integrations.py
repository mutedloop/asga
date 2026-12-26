"""Run with the integration package and both extras installed."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from asga import audit
from asga_integrations.telemetry import export


class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_tools_and_cli_parity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "asga.policy.json").write_text("{}", encoding="utf-8")
            plan = root / "plan.json"
            plan.write_text('{"service":"checkout"}', encoding="utf-8")
            result = subprocess.run([sys.executable, "-m", "asga", "preflight", "--plan", str(plan), "--json"],
                                    cwd=root, text=True, capture_output=True)
            self.assertEqual(result.returncode, 1)
            server = shutil.which("asga-mcp") or str(Path(sys.executable).with_name("asga-mcp"))
            params = StdioServerParameters(command=server, args=["--root", tmp, "--plan", plan.name], cwd=tmp)
            async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
                await session.initialize()
                self.assertEqual({tool.name for tool in (await session.list_tools()).tools},
                                 {"asga_check_governance", "asga_explain_violation", "asga_get_policy",
                                  "asga_preflight"})
                response = await session.call_tool("asga_preflight", {})
                self.assertEqual(response.structuredContent["error"], json.loads(result.stdout)["error"])
                plan.unlink()
                plan.symlink_to(Path(__file__).resolve())
                response = await session.call_tool("asga_preflight", {})
                self.assertFalse(response.structuredContent["ok"])
                self.assertIn("configured repository", response.structuredContent["error"])

    def test_otlp_replay_and_failure_isolation(self):
        received = {}

        class Collector(BaseHTTPRequestHandler):
            def do_POST(self):
                received[self.path] = self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(self.server.result)
                self.end_headers()

        with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Collector) as server:
            log = Path(tmp) / "events"
            with patch.dict(os.environ, ASGA_AUDIT_LOG=str(log), ASGA_RUN_ID="private-id"):
                audit.record("preflight", "deny", None)
                audit.record("preflight", "deny", None)
            original = log.read_bytes()
            server.result = 200
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                endpoint = f"http://127.0.0.1:{server.server_port}"
                export(log, endpoint)
                self.assertNotIn(b"private-id", b"".join(received.values()))
                metrics = ExportMetricsServiceRequest.FromString(received["/v1/metrics"])
                points = metrics.resource_metrics[0].scope_metrics[0].metrics[0].sum.data_points
                self.assertEqual([point.as_int for point in points], [2])
                traces = ExportTraceServiceRequest.FromString(received["/v1/traces"])
                self.assertEqual(len(traces.resource_spans[0].scope_spans[0].spans), 2)
                server.result = 503
                with self.assertRaisesRegex(ValueError, "503"):
                    export(log, endpoint)
                self.assertEqual(original, log.read_bytes())
            finally:
                server.shutdown()
                worker.join()
