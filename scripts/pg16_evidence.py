"""Reproduce the PostgreSQL 16 evidence run: migrations first, then the suite.

The order asks for one log that shows `alembic upgrade head` succeeding on
PostgreSQL 16 followed by the full pytest run, so this script performs exactly
those two steps against an empty target database and writes a single redacted
log. The connection string is never written to the log or the repository: point
`DATABASE_URL` (or `SOP_TEST_DATABASE_URL`) at your PostgreSQL 16 instance.

    DATABASE_URL='postgresql+psycopg://<user>:<password>@<host>:5432/<db>' \
        python scripts/pg16_evidence.py

Exit code 0 only when the migration and every pytest run succeeded.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from datetime import datetime
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "docs" / "evidence" / "pg16-pytest.log"

URL_PATTERN = re.compile(r"postgresql[+a-z0-9]*://[^\s\"']+")
PATH_PATTERN = re.compile(r"[A-Za-z]:\\[^\s\"']+")
INDEX_NAME = "uq_sop_step_template_seq_active"


def redact(text: str) -> str:
    """Replace connection strings and absolute host paths so the log is safe to commit."""
    return PATH_PATTERN.sub("<local path>", URL_PATTERN.sub("<DATABASE_URL redacted>", text))


def versions() -> str:
    parts = [f"python {sys.version.split()[0]}"]
    for package in ("SQLAlchemy", "alembic", "psycopg", "pytest", "fastapi"):
        try:
            parts.append(f"{package.lower()} {metadata.version(package)}")
        except metadata.PackageNotFoundError:  # pragma: no cover - optional
            parts.append(f"{package.lower()} (missing)")
    return " | ".join(parts)


def run(argv: list[str], url: str) -> tuple[int, str]:
    env = dict(os.environ)
    env["DATABASE_URL"] = url
    env["SOP_TEST_DATABASE_URL"] = url
    env.setdefault("PYTHONIOENCODING", "utf-8")
    process = subprocess.run(
        argv,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = (process.stdout or "") + (process.stderr or "")
    return process.returncode, redact(output).strip()


def probe(url: str) -> str:
    """Read-back of the migrated schema: version, head revision, index definition."""
    from sqlalchemy import create_engine, text

    lines: list[str] = []
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            lines.append(
                "sql> SELECT version();\n     "
                + connection.execute(text("SELECT version()")).scalar_one()
            )
            lines.append(
                "sql> SELECT version_num FROM alembic_version;\n     "
                + connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            )
            indexdef = connection.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE schemaname = current_schema() AND indexname = :name"
                ),
                {"name": INDEX_NAME},
            ).scalar_one()
            lines.append(
                "sql> SELECT indexdef FROM pg_indexes WHERE indexname = "
                f"'{INDEX_NAME}';\n     {indexdef}"
            )
    finally:
        engine.dispose()
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="log path")
    args = parser.parse_args()

    url = os.environ.get("SOP_TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url or not url.startswith("postgresql"):
        print("set DATABASE_URL (or SOP_TEST_DATABASE_URL) to a PostgreSQL 16 database", file=sys.stderr)
        return 2

    sections: list[str] = []
    ok = True

    sections.append(
        "# PostgreSQL 16 evidence for the SOP template draft API\n"
        f"# generated: {datetime.now().astimezone().isoformat(timespec='seconds')}\n"
        f"# {versions()}\n"
        "# connection: postgresql+psycopg://<DATABASE_URL redacted> (read from the environment)\n"
    )

    code, output = run([sys.executable, "-m", "alembic", "upgrade", "head"], url)
    ok = ok and code == 0
    sections.append(
        "## 1) alembic upgrade head\n$ python -m alembic upgrade head\n"
        f"{output}\nexit code: {code}\n"
    )

    try:
        schema = probe(url)
    except Exception as exc:  # noqa: BLE001 - the probe is evidence, not control flow
        ok = False
        schema = f"probe failed: {exc}"
    sections.append(f"## 2) schema read-back after the migration\n{schema}\n")

    code, output = run(
        [sys.executable, "-m", "pytest", "--color=no", "--disable-warnings", "-rN"], url
    )
    ok = ok and code == 0
    sections.append(
        "## 3) full pytest suite on PostgreSQL 16\n"
        "$ python -m pytest --color=no --disable-warnings -rN\n"
        f"{output}\nexit code: {code}\n"
    )

    code, output = run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--color=no",
            "--disable-warnings",
            "--no-header",
            "-v",
            "-o",
            "addopts=",
            "tests/test_ac3_reorder_reseq.py",
            "tests/test_pg16_partial_index.py",
        ],
        url,
    )
    ok = ok and code == 0
    sections.append(
        "## 4) named evidence: seq resequencing and the partial unique index\n"
        "$ python -m pytest --color=no --disable-warnings --no-header -v -o addopts= "
        "tests/test_ac3_reorder_reseq.py tests/test_pg16_partial_index.py\n"
        f"{output}\nexit code: {code}\n"
    )

    sections.append(
        "# RESULT: alembic upgrade head OK, pytest exit 0, 0 failed\n"
        if ok
        else "# RESULT: FAILED - see the exit codes above\n"
    )

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(sections), encoding="utf-8")
    print(f"wrote {out} ({'ok' if ok else 'FAILED'})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
