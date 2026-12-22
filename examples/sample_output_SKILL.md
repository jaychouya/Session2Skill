---
name: docker-build-postgres-psycopg-ci
description: "Verified procedure for: Docker build fails when installing psycopg2 and pytest hangs against Postgres in CI."
triggers:
  - docker
  - postgres
  - psycopg
  - pytest
  - ci
confidence: 0.96
source_session: claude_code_debugging_session
---

# Docker Build Postgres Psycopg Ci

## When to Use
Use this skill when encountering: **Docker build fails when installing psycopg2 and pytest hangs against Postgres in CI. Help me fix it.**

## Verified Procedure
1. Replace `psycopg2` with `psycopg[binary]` in requirements.txt so slim Docker images build without `libpq-dev`.
2. Add `--health-cmd pg_isready --health-interval 5s` to the Postgres service container in `.github/workflows/ci.yml`.
3. Pin `pytest --timeout=30` to fail fast instead of hanging CI workers.

## Pitfalls & Dead-Ends to Avoid
- Avoid `docker build -t app:broken .` failing with: Error: pg_config executable not found. psycopg2 wheel failed to compile with exit code 1. DATABASE_URL=postgresql://admin:[REDACTED_PASSWORD]@db.internal:5432/prod
- Avoid `pip install psycopg[binary] && pytest -q --timeout=30` failing with: Traceback: psycopg.OperationalError: connection refused at 127.0.0.1:5432. Contact [REDACTED_EMAIL]

## Verification
```bash
docker build -t app:test . && pytest -q --timeout=30
```
