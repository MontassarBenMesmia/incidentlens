"""Generate local demo secrets exactly once."""

import secrets
from pathlib import Path

if __name__ == "__main__":
    with Path(".env").open("x") as out:
        for name in [
            "POSTGRES_PASSWORD",
            "ANALYST",
            "APPROVER",
            "READER",
            "GRAFANA_PASSWORD",
        ]:
            print(name + "=" + secrets.token_hex(24), file=out)
    Path(".env").chmod(0o600)
