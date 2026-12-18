"""Only process validated, caller-supplied snapshots. No SQL or shell tools."""

from mcp.server.fastmcp import FastMCP

from policy import clean

server = FastMCP("IncidentLens")


@server.tool()
def logs(rows: list[dict]) -> str:
    """Read typed service events."""
    return clean("logs", rows)


@server.tool()
def metrics(rows: list[dict]) -> str:
    """Read numeric service measurements."""
    return clean("metrics", rows)


@server.tool()
def deployments(rows: list[dict]) -> str:
    """Read release markers."""
    return clean("deployments", rows)


if __name__ == "__main__":
    server.run(transport="stdio")
