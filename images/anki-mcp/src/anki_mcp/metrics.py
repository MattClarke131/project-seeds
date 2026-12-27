"""Prometheus metrics. Never label them with anything from the collection or a caller's arguments."""

import time
from collections.abc import Callable

from anki.collection import Collection
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram


class Metrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.tool_calls = Histogram(
            "anki_mcp_tool_call_duration_seconds",
            "Tool calls by result, including their syncs",
            ["tool", "result"],
            buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60),
            registry=self.registry,
        )
        self.syncs = Counter(
            "anki_mcp_syncs", "Syncs with the sync server, by result", ["result"], registry=self.registry
        )
        self.last_success = Gauge(
            "anki_mcp_last_sync_success_timestamp_seconds", "Last successful sync, or 0", registry=self.registry
        )
        self.last_failure = Gauge(
            "anki_mcp_last_sync_failure_timestamp_seconds", "Last failed sync, or 0", registry=self.registry
        )
        # Start both at 0, so the first failure counts as an increase.
        for result in ("ok", "error"):
            self.syncs.labels(result)

    def count_syncs(self, sync: Callable[[Collection], None]) -> Callable[[Collection], None]:
        """Wrap a sync or push to record its result."""

        def counted(col: Collection) -> None:
            try:
                sync(col)
            except BaseException:
                self.syncs.labels("error").inc()
                self.last_failure.set(time.time())
                raise
            self.syncs.labels("ok").inc()
            self.last_success.set(time.time())

        return counted
