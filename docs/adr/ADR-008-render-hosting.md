# ADR-008: Hosting on Render

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** Abderrahmane Benfatah, Omar Ramadhan
- **Related:** ADR-001 (modular monolith), ADR-007 (accounts)

## Context and problem

The project must be reachable online. The team chose Render. ReqGuard is one FastAPI process with SQLite (ADR-001), and in development its agents run in DevAI Desktop on the developer's machine, which a cloud server cannot reach.

## Decision

- **Render Blueprint** (`render.yaml`): one Python web service.
  - build: `pip install -r requirements.txt`
  - start: `uvicorn reqguard.api:app --host 0.0.0.0 --port $PORT`
  - health check `/api/health`, Python 3.12, region Frankfurt (closest to Saudi Arabia)
- **HTTPS and cookies:** Render terminates TLS at its proxy. `FORWARDED_ALLOW_IPS=*` lets uvicorn trust `X-Forwarded-Proto`, so session cookies are marked Secure (ADR-007).
- **Model:** the default is `REQGUARD_LLM=mock`, so the service starts with no secrets. For real AI agents, the OpenAI-compatible client (for example DeepSeek) is configured through Render environment variables (`sync: false`, never committed).
- **Database:** SQLite at `REQGUARD_DB`. On the free plan it lives on the ephemeral file system. The Blueprint documents switching to a paid instance with a 1 GB disk at `/var/data` to keep data.
- The long-running review endpoints run in worker threads, so one review does not block other users' requests.

## Consequences

- **Positive:** a one-click, reproducible deployment from the repository, with no code changes between local and hosted runs and no secrets in git.
- **Accepted downside:** on the free plan, accounts and projects are lost on each deploy, restart or spin-down, and a cold start takes about a minute. SQLite limits the service to one instance. DevAI cannot be used online.
- **Rejected for now:** managed Postgres. It would keep data on the free tier only for a limited time, and it needs a new driver dependency and a second SQL dialect in `store.py`. The `Store` class is the only database writer, so this stays a contained change if needed later.

## Y-statement

In the context of putting ReqGuard online, facing a single-process SQLite app and a local-only DevAI, we decided to deploy one Render web service from a Blueprint with the mock or an OpenAI-compatible model and optional disk-backed SQLite, accepting data loss on the free plan and a single instance.
