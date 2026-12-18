# IncidentLens

Investigate synthetic outages with a Spring Boot simulator, a LangGraph workflow and three read-only MCP tools. Each finding points back to specific measurements and log entries. Reviewers can approve a simulated response. No remediation commands run.

## Local staging

Use JDK 17, Maven, Docker Compose v2 and Python 3.12. Run these commands from the project root.

    python bootstrap.py
    mvn -B -f simulator/pom.xml package
    docker compose up --build -d --wait
    python -m pip install httpx
    python verify.py smoke
    python verify.py evaluate
    python verify.py load

Open [the API explorer](http://127.0.0.1:18117/docs). Use a role token from the local .env file. Keep that file private. Run docker compose down to stop the services and preserve the database.

The default investigation uses deterministic evidence rules. An optional local model checks diagnoses. This is a single-team demonstration using synthetic records, not an integration with a live production environment.
