import asyncio
import hmac
import json
import os
import sys
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from uuid import UUID, uuid4

import httpx
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from flow import build, duration, failures, runs, tracer
from policy import CHANNELS, clean

roles = ["READER", "ANALYST", "APPROVER"]
history = defaultdict(deque)
auth = HTTPBearer(auto_error=False)
limit = int(os.getenv("RATE_LIMIT", "120"))
slots = asyncio.Semaphore(4)


def authenticate(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(auth)],
):
    if credentials:
        for role in roles:
            if hmac.compare_digest(
                credentials.credentials.encode(), os.environ[role].encode()
            ):
                return role
    raise HTTPException(401, "Invalid credentials")


async def caller(role: str = Depends(authenticate)):
    window = history[role]
    now = time.monotonic()
    while window and now - window[0] >= 60:
        window.popleft()
    if len(window) >= limit:
        failures.labels("rate_limit").inc()
        raise HTTPException(429, "Retry after one minute")
    window.append(now)
    return role


Role = Annotated[str, Depends(caller)]


@asynccontextmanager
async def lifespan(app):
    keys = {os.environ[r] for r in roles}
    if len(keys) != 3 or min(map(len, keys)) < 32:
        raise RuntimeError("Use three distinct strong role keys")
    provider = TracerProvider()
    if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(timeout=3)))
    trace.set_tracer_provider(provider)
    async with AsyncConnectionPool(
        os.environ["DATABASE_URL"],
        min_size=2,
        max_size=12,
        kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row},
    ) as pool:
        app.state.pool = pool
        saver = AsyncPostgresSaver(pool)
        await saver.setup()
        async with pool.connection() as conn:
            await conn.execute("""CREATE TABLE IF NOT EXISTS incidents(
                id uuid primary key, service text not null, created timestamptz default now(),
                snapshot jsonb not null, report jsonb, approved_at timestamptz)""")
        server = StdioServerParameters(command=sys.executable, args=["tools_server.py"])
        async with stdio_client(server) as streams, ClientSession(*streams) as session:
            await session.initialize()
            app.state.graph = build(session, saver)
            yield
    provider.shutdown()


app = FastAPI(title="IncidentLens", version="1.0", lifespan=lifespan)


class Simulation(BaseModel, extra="forbid"):
    service: Literal["checkout", "catalog", "orders"] = "checkout"
    fault: Literal[
        "pool",
        "memory",
        "upstream",
        "rollout",
        "healthy",
        "ambiguous",
        "partial",
        "conflict",
    ]
    seed: int = Field(default=1, ge=0, le=2147483647)


@app.get("/health")
async def health():
    async with app.state.pool.connection() as conn:
        await conn.execute("SELECT 1")
    return {"status": "ready"}


@app.get("/metrics", include_in_schema=False)
async def metrics():
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


@app.post("/simulations", status_code=201)
async def simulate(body: Simulation, role: Role):
    if role != "ANALYST":
        raise HTTPException(403)
    try:
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            r = await client.get(
                os.environ["SIMULATOR_URL"] + "/snapshot",
                params={"fault": body.fault, "seed": body.seed},
            )
            r.raise_for_status()
            snapshot = r.json()
            validated = {k: json.loads(clean(k, snapshot[k])) for k in CHANNELS}
    except (ValueError, TypeError, KeyError, httpx.HTTPError):
        failures.labels("simulator").inc()
        raise HTTPException(502, "Snapshot unavailable or invalid")
    uid = uuid4()
    async with app.state.pool.connection() as conn:
        await conn.execute(
            "INSERT INTO incidents(id,service,snapshot) VALUES (%s,%s,%s)",
            (uid, body.service, Jsonb(validated)),
        )
    return {"id": uid, "service": body.service}


async def get(conn, uid):
    row = await (
        await conn.execute("SELECT * FROM incidents WHERE id=%s", (uid,))
    ).fetchone()
    if not row:
        raise HTTPException(404)
    return row


@app.get("/incidents/{uid}")
async def incident(uid: UUID, role: Role):
    async with app.state.pool.connection() as conn:
        return await get(conn, uid)


@app.post("/incidents/{uid}/investigate")
async def investigate(uid: UUID, role: Role):
    if role != "ANALYST":
        raise HTTPException(403)
    async with slots, app.state.pool.connection() as conn, conn.transaction():
        lock = await (
            await conn.execute(
                "SELECT pg_try_advisory_xact_lock(%s) AS ok", (uid.int % (2**63),)
            )
        ).fetchone()
        if not lock["ok"]:
            raise HTTPException(409, "Already running")
        row = await get(conn, uid)
        if row["report"] is not None:
            return row["report"]
        prior = await (
            await conn.execute(
                """SELECT id::text,report->>'cause' AS cause FROM incidents
            WHERE service=%s AND report IS NOT NULL AND created < %s ORDER BY created DESC LIMIT 10""",
                (row["service"], row["created"]),
            )
        ).fetchall()
        graph = app.state.graph
        cfg = {"configurable": {"thread_id": str(uid)}, "recursion_limit": 8}
        start = {
            "snapshot": row["snapshot"],
            "prior": prior,
            "evidence": [],
            "used": [],
            "failed": [],
        }
        with (
            tracer.start_as_current_span("investigate") as span,
            duration.labels("total").time(),
        ):
            span.set_attribute("incident.id", str(uid))
            try:
                state = await graph.aget_state(cfg)
                if state.values.get("report") and not state.next:
                    report = state.values["report"]
                else:
                    result = await asyncio.wait_for(
                        graph.ainvoke(None if state.next else start, cfg), timeout=85
                    )
                    report = result["report"]
            except Exception as exc:
                failures.labels("investigate").inc()
                span.set_attribute("error", True)
                raise HTTPException(
                    503, "Investigation interrupted. Retry this incident ID."
                ) from exc
        if report["failed"]:
            await graph.checkpointer.adelete_thread(str(uid))
            raise HTTPException(503, "Tool unavailable. Retry this incident ID.")
        await conn.execute(
            "UPDATE incidents SET report=%s WHERE id=%s", (Jsonb(report), uid)
        )
        runs.labels(report["cause"]).inc()
        return report


@app.post("/incidents/{uid}/approve")
async def approve(uid: UUID, role: Role):
    """Record approval for a simulation only. Never contacts a remediation system."""
    if role != "APPROVER":
        raise HTTPException(403)
    async with app.state.pool.connection() as conn:
        row = await get(conn, uid)
        if not row["report"] or row["report"]["cause"] in ("healthy", "unknown"):
            raise HTTPException(409, "No supported action")
        result = await (
            await conn.execute(
                """UPDATE incidents SET approved_at=coalesce(approved_at,now())
            WHERE id=%s RETURNING approved_at""",
                (uid,),
            )
        ).fetchone()
        return {"id": uid, "simulated": True, **result}


@app.get("/", include_in_schema=False)
async def console():
    return FileResponse(
        "console.html", headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"}
    )
