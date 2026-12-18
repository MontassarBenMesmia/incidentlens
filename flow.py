import asyncio
import json
import os
from typing import TypedDict

import httpx
from anyio import BrokenResourceError, ClosedResourceError, EndOfStream
from langgraph.graph import END, START, StateGraph
from mcp.shared.exceptions import McpError
from opentelemetry import trace
from prometheus_client import Counter, Histogram

from policy import CHANNELS, clean, diagnose

tracer = trace.get_tracer("incidentlens")
duration = Histogram(
    "lens_seconds",
    "Wall time",
    ["stage"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120),
)
failures = Counter("lens_failures", "Errors", ["stage"])
tokens = Counter("lens_tokens", "Model tokens", ["direction"])
cost = Counter("lens_cost_usd", "Estimated inference cost")
runs = Counter("lens_runs", "Completed investigations", ["cause"])
MODEL = os.getenv("MODEL", "")
MAX_INPUT, MAX_OUTPUT = 2048, 96
PRICE = float(os.getenv("USD_PER_MILLION", "0"))
BUDGET = float(os.getenv("BUDGET_USD", "0.01"))


class State(TypedDict, total=False):
    snapshot: dict
    evidence: list
    plan: list
    used: list
    failed: list
    prior: list
    report: dict


def plan(s):
    if not s.get("used"):
        return {"plan": ["logs", "metrics"]}
    if "deployments" not in s["used"] and any(
        r["signal"] == "invalid_config" for r in s["evidence"]
    ):
        return {"plan": ["deployments"]}
    return {"plan": []}


async def read(client, name, rows):
    if name not in CHANNELS:
        raise ValueError("Forbidden tool")
    with tracer.start_as_current_span("tool." + name), duration.labels(name).time():
        for attempt in range(2):
            try:
                res = await asyncio.wait_for(client.call_tool(name, {"rows": rows}), 3)
                if res.isError:
                    break
                parsed = json.loads(res.content[0].text)
                if parsed != json.loads(clean(name, rows)):
                    break
                return parsed
            except (TimeoutError, OSError):
                if not attempt:
                    await asyncio.sleep(0.1)
            except (
                BrokenResourceError,
                ClosedResourceError,
                EndOfStream,
                McpError,
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                AttributeError,
            ) as exc:
                trace.get_current_span().set_attribute(
                    "tool.failure", type(exc).__name__
                )
                break
        failures.labels(name).inc()
        return None


LABELS = {
    "pool": "connection_wait_timeout with high pool_pct",
    "memory": "gc_stall with high heap_pct",
    "upstream": "gateway_timeout with high dependency_ms",
    "rollout": "release followed by invalid_config",
    "unknown": "no match",
}


def matches(raw, expected):
    try:
        return json.loads(raw) in (
            {"cause": expected},
            {"cause": f"{expected}: {LABELS[expected]}"},
        )
    except (ValueError, TypeError):
        return False


async def review(s):
    verdict = diagnose(s["evidence"])
    if s["failed"]:
        verdict = diagnose([])
    usage = {"input": 0, "output": 0, "estimated_usd": 0.0}
    status = "disabled"
    if MODEL and verdict["cause"] not in ("unknown", "healthy"):
        status = "budget_skipped"
        # Review only the proposed citations. Never send the verdict or scenario label.
        facts = [
            [r["signal"], r["value"]]
            for r in sorted(s["evidence"], key=lambda r: r["at"])
            if r["id"] in verdict["citations"]
        ]
        prompt = (
            "Classify this incident by matching its observed signals to one of the labels below.\n"
            "Signals (chronological): "
            + ", ".join(f"{k}={v}" for k, v in facts)
            + "\nLabels:\n"
            + "".join(f"{k}: {v}\n" for k, v in LABELS.items())
            + 'Respond only with {"cause":"<matching label>"}.'
        )
        if (
            len(prompt.encode()) + 256 <= MAX_INPUT
            and 0 <= PRICE * (MAX_INPUT + MAX_OUTPUT) / 1e6 <= BUDGET
        ):
            with (
                tracer.start_as_current_span("llm.review") as span,
                duration.labels("llm").time(),
            ):
                span.set_attribute("gen_ai.request.model", MODEL)
                try:
                    async with httpx.AsyncClient(timeout=55, trust_env=False) as client:
                        response = await asyncio.wait_for(
                            client.post(
                                os.environ["OLLAMA_URL"] + "/api/generate",
                                json={
                                    "model": MODEL,
                                    "prompt": prompt,
                                    "stream": False,
                                    "options": {
                                        "temperature": 0,
                                        "num_ctx": MAX_INPUT + MAX_OUTPUT,
                                        "num_predict": MAX_OUTPUT,
                                    },
                                },
                            ),
                            60,
                        )
                        response.raise_for_status()
                        data = response.json()
                    usage.update(
                        input=data["prompt_eval_count"], output=data["eval_count"]
                    )
                    for k in ("input", "output"):
                        tokens.labels(k).inc(usage[k])
                        span.set_attribute("gen_ai.usage." + k + "_tokens", usage[k])
                    usage["estimated_usd"] = (
                        (usage["input"] + usage["output"]) * PRICE / 1e6
                    )
                    cost.inc(usage["estimated_usd"])
                    status = (
                        "agreed"
                        if matches(data["response"], verdict["cause"])
                        else "disagreed"
                    )
                    if status == "disagreed":
                        verdict = diagnose([])
                except (
                    httpx.HTTPError,
                    TimeoutError,
                    ValueError,
                    KeyError,
                    TypeError,
                ) as exc:
                    span.set_attribute("review.failure", type(exc).__name__)
                    failures.labels("model").inc()
                    status = "unavailable"
    related = [
        r["id"]
        for r in s["prior"]
        if r["cause"] == verdict["cause"] and r["cause"] != "unknown"
    ]
    return {
        "report": {
            **verdict,
            "model_review": status,
            "usage": usage,
            "related": related,
            "tools": s["used"],
            "failed": s["failed"],
            "timeline": sorted(s["evidence"], key=lambda r: r["at"]),
        }
    }


def build(client, saver):
    async def collect(s):
        names = s["plan"]
        results = await asyncio.gather(
            *(read(client, n, s["snapshot"][n]) for n in names)
        )
        return {
            "evidence": s["evidence"]
            + [row for batch in results if batch for row in batch],
            "used": s["used"] + names,
            "failed": s["failed"]
            + [n for n, batch in zip(names, results) if batch is None],
        }

    graph = StateGraph(State)
    graph.add_node("plan", plan)
    graph.add_node("collect", collect)
    graph.add_node("review", review)
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", lambda s: "collect" if s["plan"] else "review")
    graph.add_edge("collect", "plan")
    graph.add_edge("review", END)
    return graph.compile(checkpointer=saver)
