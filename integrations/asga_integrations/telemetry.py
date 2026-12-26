"""Explicit, offline-by-default audit replay to an OTLP/HTTP collector."""

import argparse
from collections import Counter
from datetime import datetime
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from secrets import token_bytes
from urllib.parse import urlsplit

from google.protobuf.message import DecodeError
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
    ExportMetricsServiceRequest, ExportMetricsServiceResponse,
)
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest, ExportTraceServiceResponse,
)
from opentelemetry.proto.metrics.v1.metrics_pb2 import AGGREGATION_TEMPORALITY_DELTA

from asga.audit import events


def export(log: Path, endpoint: str) -> None:
    url = urlsplit(endpoint)
    if (not url.hostname or url.username is not None or url.query or url.fragment
            or url.path not in ("", "/") or url.scheme not in ("https", "http")):
        raise ValueError("Supply the collector origin only, without credentials or path")
    if url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Non-loopback collectors require HTTPS")
    connection = HTTPSConnection if url.scheme == "https" else HTTPConnection
    traces = ExportTraceServiceRequest()
    metrics = ExportMetricsServiceRequest()
    spans = traces.resource_spans.add().scope_spans.add()
    scope = metrics.resource_metrics.add().scope_metrics.add()
    spans.scope.name = scope.scope.name = "asga"
    counts: Counter[tuple[str, ...]] = Counter()
    labels = ("rule", "harness", "decision")
    start = end = None
    for event in events(log):
        timestamp = datetime.fromisoformat(event["timestamp"])
        if timestamp.tzinfo is None:
            raise ValueError("Audit timestamps require a timezone")
        ns = int(timestamp.timestamp() * 1_000_000_000)
        start = ns if start is None else min(start, ns)
        end = ns if end is None else max(end, ns)
        values = tuple(event[key] for key in labels)
        counts[values] += 1
        span = spans.spans.add(name="asga.decision", trace_id=token_bytes(16), span_id=token_bytes(8),
                               start_time_unix_nano=ns, end_time_unix_nano=ns)
        for key, value in zip(labels, values):
            span.attributes.add(key=f"asga.{key}").value.string_value = value
    if start is None or end is None:
        raise ValueError("Empty audit log")
    metric = scope.metrics.add(name="asga.decisions", unit="{decision}")
    metric.sum.aggregation_temporality = AGGREGATION_TEMPORALITY_DELTA
    metric.sum.is_monotonic = True
    for keys, count in counts.items():
        point = metric.sum.data_points.add(as_int=count, start_time_unix_nano=start, time_unix_nano=end + 1)
        for key, value in zip(labels, keys):
            point.attributes.add(key=f"asga.{key}").value.string_value = value
    for kind, data, response_type in (("metrics", metrics, ExportMetricsServiceResponse),
                                      ("traces", traces, ExportTraceServiceResponse)):
        client = connection(url.hostname, url.port, timeout=10)
        try:
            client.request("POST", f"/v1/{kind}", data.SerializeToString(),
                           {"Content-Type": "application/x-protobuf"})
            response = client.getresponse()
            if response.status != 200:
                raise ValueError(f"OTLP {kind} failed: HTTP {response.status}")
            result = response_type.FromString(response.read())
            if result.partial_success.ListFields():
                raise ValueError(f"OTLP {kind}: partial success reported")
        finally:
            client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--endpoint", required=True)
    args = parser.parse_args()
    try:
        export(args.log, args.endpoint)
    except (OSError, HTTPException, DecodeError, ValueError) as exc:
        parser.error(str(exc))
