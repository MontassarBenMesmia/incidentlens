import json
import re
from datetime import datetime

CHANNELS = {
    "logs": (
        "L",
        {
            "health_ok",
            "request_failed",
            "connection_wait_timeout",
            "gateway_timeout",
            "gc_stall",
            "invalid_config",
        },
    ),
    "metrics": ("M", {"pool_pct", "heap_pct", "error_pct", "dependency_ms"}),
    "deployments": ("D", {"release"}),
}
ACTIONS = {
    "pool": "Inspect long transactions and connection leaks before changing pool limits.",
    "memory": "Compare heap profiles and GC pauses with the last healthy interval.",
    "upstream": "Check dependency health and isolate slow calls with a circuit breaker.",
    "rollout": "Compare the release configuration with the previous revision and review a rollback.",
    "healthy": "Continue monitoring.",
    "unknown": "Collect additional telemetry before making changes.",
}


def clean(name, rows):
    prefix, allowed = CHANNELS[name]
    result = []
    seen = set()
    for row in rows:
        key = row["id"]
        value = row["value"]
        at = datetime.fromisoformat(row["at"])
        if (
            not re.fullmatch(prefix + r"[0-9]{1,5}", key)
            or key in seen
            or row["signal"] not in allowed
            or at.tzinfo is None
            or type(value) is not int
            or not 0 <= value <= 10**7
        ):
            raise ValueError("Invalid telemetry")
        seen.add(key)
        result.append(
            {"id": key, "signal": row["signal"], "value": value, "at": at.isoformat()}
        )
    return json.dumps(result)


def diagnose(evidence):
    latest = {}
    for row in sorted(evidence, key=lambda r: datetime.fromisoformat(r["at"])):
        latest[row["signal"]] = row

    def value(k):
        return latest.get(k, {}).get("value", -1)

    def finding(cause, *signals):
        return {
            "cause": cause,
            "citations": [latest[s]["id"] for s in signals],
            "recommendation": ACTIONS[cause],
        }

    if (
        value("error_pct") == 0
        and "health_ok" in latest
        and not any(k in latest for k in CHANNELS["logs"][1] - {"health_ok"})
    ):
        return finding("healthy", "error_pct", "health_ok")
    if value("error_pct") < 5:
        return finding("unknown")
    matches = []
    for cause, event, metric, threshold in [
        ("pool", "connection_wait_timeout", "pool_pct", 90),
        ("memory", "gc_stall", "heap_pct", 90),
        ("upstream", "gateway_timeout", "dependency_ms", 1000),
    ]:
        if event in latest and value(metric) >= threshold:
            matches.append(finding(cause, event, metric, "error_pct"))
    if "invalid_config" in latest and "release" in latest:
        delta = datetime.fromisoformat(
            latest["invalid_config"]["at"]
        ) - datetime.fromisoformat(latest["release"]["at"])
        if 0 <= delta.total_seconds() <= 600:
            matches.append(finding("rollout", "invalid_config", "release", "error_pct"))
    return matches[0] if len(matches) == 1 else finding("unknown")
