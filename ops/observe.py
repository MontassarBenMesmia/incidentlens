"""Verify actual scrape, trace and dashboard data after a smoke run."""

import time
from pathlib import Path

import httpx

password = dict(
    line.split("=", 1) for line in Path(".env").read_text().splitlines() if "=" in line
)["GRAFANA_PASSWORD"]
for attempt in range(30):
    try:
        dashboard = httpx.get(
            "http://127.0.0.1:13117/api/dashboards/uid/incident-lens",
            auth=("admin", password),
        )
        assert dashboard.status_code == 200, "Grafana dashboard"
        metrics = httpx.get(
            "http://127.0.0.1:19117/api/v1/query",
            params={"query": "sum(lens_runs_total)"},
        ).json()
        assert float(metrics["data"]["result"][0]["value"][1]) > 0, "Prometheus"
        traces = httpx.get(
            "http://127.0.0.1:16687/api/traces?service=incidentlens&limit=10"
        ).json()["data"]
        assert any(
            span["operationName"] == "investigate"
            for tr in traces
            for span in tr["spans"]
        ), "Jaeger traces"
        print("Dashboard, scrape, and trace verified")
        break
    except (httpx.HTTPError, AssertionError, ValueError, KeyError, IndexError):
        if attempt == 29:
            raise
        time.sleep(2)
