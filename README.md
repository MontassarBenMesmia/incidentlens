# IncidentLens

[![Verify and stage](https://github.com/MontassarBenMesmia/incidentlens/actions/workflows/check.yml/badge.svg)](https://github.com/MontassarBenMesmia/incidentlens/actions/workflows/check.yml) · [Watch the walkthrough](https://raw.githubusercontent.com/MontassarBenMesmia/incidentlens/main/docs/demo.mp4) · [Evaluation and failures](docs/validation.md)

Investigate a simulated service failure, inspect the evidence behind a diagnosis and record a review decision. Try a configuration error after a release, then a case where the symptoms disagree. The second investigation should ask for more telemetry before recommending a change.

![IncidentLens console with the evidence timeline and a recorded approval](docs/console.png)

**Verified on synthetic data.** All 24 fresh-seed cases matched the expected outcome, tool selection and cited signals. Qwen reviewed 12 of them. The other 12 tested healthy or insufficient evidence paths. The [report](docs/validation.md) includes failures from earlier prompts.

## Run locally

Install JDK 17, Maven, Docker Compose v2 and Python 3.12. In a fresh checkout, run the following from the repository root. Bootstrap creates private credentials once. Keep the same .env for subsequent starts.

    python bootstrap.py
    mvn -B -f simulator/pom.xml package
    docker compose up --build -d --wait
    python -m pip install httpx
    python verify.py smoke

Open the [console](http://127.0.0.1:18117/), paste the ANALYST key from .env, select a scenario and start an investigation. Compare cited IDs with the timeline. A reviewer can use the separate APPROVER key to record a simulated approval. No commands run against infrastructure. Stop with `docker compose down` to preserve PostgreSQL data.

## How a finding is made

```mermaid
flowchart LR
  U[Console or REST client] --> A[FastAPI]
  A --> S[Spring Boot simulator]
  A --> P[(PostgreSQL)]
  A --> G[LangGraph planner]
  G --> T[MCP client and stdio server]
  T --> L[Logs]
  T --> M[Metrics]
  T --> D[Deployment history]
  T --> G
  G --> R[Evidence rules]
  R --> Q[Optional Ollama review]
  Q --> F[Cited report or abstention]
  F --> P
  A --> O[Prometheus and Jaeger]
```

1. Spring Boot generates timestamped records from a scenario and seed. FastAPI validates their shape and discards free text. The investigation receives a snapshot without the scenario label.
2. LangGraph requests logs and metrics concurrently. An invalid configuration event triggers a second pass for deployment history. Three read-only MCP tools process the captured record sets. They do not query live infrastructure.
3. The policy checks the latest values. For example, a rollout diagnosis requires at least 5% errors and a configuration failure within ten minutes after a release. Missing evidence, failed tools or multiple matching causes yield `unknown`.
4. Optional Qwen review independently classifies the cited observations. Disagreement suppresses the recommendation. If inference fails or exceeds the configured budget, the report shows the fallback status and retains the rule result. The model cannot choose commands or write recommendations.
5. PostgreSQL checkpoints track each incident by ID. Retrying an interrupted investigation resumes available state. A transaction lock prevents concurrent work on the same incident. Related IDs come from matching causes among the ten most recent earlier reports for that service.

## API

Use `Authorization: Bearer <role key>` in the [interactive API reference](http://127.0.0.1:18117/docs).

| Route | Role | Behaviour |
|---|---|---|
| POST /simulations | Analyst | Send `{"fault":"rollout","seed":41,"service":"checkout"}` to get an ID |
| POST /incidents/{id}/investigate | Analyst | Return a report, reusing a completed result |
| GET /incidents/{id} | Any authenticated role | Inspect the investigation |
| POST /incidents/{id}/approve | Approver | Record one approval timestamp for an actionable report |
| GET /health and /metrics | Local access | Database readiness and Prometheus metrics |

Services include checkout, catalog and orders. Scenarios include pool, memory, upstream, rollout, healthy, partial, conflict and ambiguous. A 409 may indicate work in progress or an ineligible approval. Retry a 503 with the same ID. Wait a minute after a 429.

## Optional local inference and monitoring

To enable review, make an Ollama instance with `qwen3:4b-instruct` reachable from the API container at `host.docker.internal:11555` over a private interface. Set `MODEL=qwen3:4b-instruct` in .env and recreate the API. The default stack needs no model or paid inference. Check the report status before counting a run as model-assisted.

To start monitoring, add these lines to .env and rerun Compose.

    COMPOSE_PROFILES=observe
    TRACE_ENDPOINT=http://traces:4318

Run `python verify.py smoke` and `python ops/observe.py`. Inspect [Grafana](http://127.0.0.1:13117) with admin and GRAFANA_PASSWORD, [Prometheus](http://127.0.0.1:19117) and [Jaeger](http://127.0.0.1:16687). Trace spans distinguish tool calls and model review. Counters track runs, errors, token use and estimated cost.

## Operating limits

- Four investigation slots, 120 authenticated requests per role per minute per process, eight graph steps and an 85-second graph timeout. Tool calls have a three-second deadline and at most one retry for transient errors.
- A conservative prompt byte check reserves room in a 2,144-token context. Generation is capped at 96 tokens. USD_PER_MILLION sets a blended estimated price. BUDGET_USD defaults to 0.01 per review. The default zero rate excludes electricity and hardware.
- This is a single-team simulator with shared role credentials. For a real deployment, add individual identities, tenant isolation, secret rotation, TLS, distributed limits, telemetry adapters and retention controls. Keep the console and monitoring endpoints private.

## Test and release

Run `docker compose run --rm --no-deps api python -m pytest -q`, then `python verify.py evaluate` and `python verify.py load` against the running default stack. See [validation](docs/validation.md) for model checks.

[GitHub Actions](.github/workflows/check.yml) builds both applications, provisions temporary staging, tests the stack and archives measurements before teardown. To promote two locally available image pairs, run `bash ops/release.sh candidate-tag previous-tag`. Health or smoke failure triggers restoration of both previous images and a nonzero exit. Database migrations require a separate recovery plan.
