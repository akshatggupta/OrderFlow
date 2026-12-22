# OrderFlow

Live market data from Deribit, published once to [NATS](https://nats.io) and shared by small independent services. The main goal is low latency inside the pipeline.

Built so far: the **ingestion** service. It reads quotes, trades and tickers from Deribit over WebSocket and publishes them as protobuf messages. A recorder, candles, a dashboard, alerts and paper trading come next.

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the design and the reasons behind it
- [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md): the build order

## Layout

One repository, one lock file, and one Python package per folder:

```
packages/contracts    protobuf messages shared by every service
packages/common       settings, NATS, streams, metrics, start and stop
packages/cli          the `orderflow` command
services/ingestion    Deribit to NATS
infra/                configuration of NATS
tests/integration/    tests against a real NATS
```

A service imports from `packages/` only, never from another service. Services talk through NATS.

## Quick start

You need Docker, [uv](https://docs.astral.sh/uv/) and [Task](https://taskfile.dev). On Windows, use WSL2.

```bash
cp .env.example .env              # then set the two NATS passwords, e.g. from: openssl rand -hex 24
docker compose up -d --build      # NATS, then the streams, then ingestion
docker compose logs -f ingestion
task probe                        # latency from ingestion to a subscriber
```

Metrics are at `http://127.0.0.1:9100/metrics`. `orderflow_ingestion_exchange_requests_total` counts every call made to Deribit.

A Deribit API key is optional. Without one, trades arrive in 100 ms batches. A key must belong to the host in `DERIBIT_WS_URL`: test and production accounts are separate.

If a host port is already in use, change it in `.env`.

To run ingestion outside Docker instead:

```bash
task infra
task setup
task run -- ingestion
```

## Commands

| Command | What it does |
|---|---|
| `task infra` | Start NATS and wait until it is healthy |
| `task setup` | Create or update the JetStream streams |
| `task run -- <service>` | Run one service on this machine |
| `task probe -- --count 1000` | Measure latency inside the Compose network. Ingestion must be running there. |
| `task stop` | Stop all containers and keep the stored data |
| `task proto` | Regenerate the Python code after changing the `.proto` file |
| `task lint` | Check style and formatting |
| `task test` | Unit tests |
| `task test:integration` | Integration tests. They start and remove their own NATS. |

## Add a service

1. Create `services/<name>/` with a `pyproject.toml` like the one in `services/ingestion`, and the code in `src/orderflow/<name>/`. Do not add `src/orderflow/__init__.py`: the packages share that namespace.
2. Give it a `service.py` with `async def main() -> None`, and register it:
   ```toml
   [project.entry-points."orderflow.services"]
   <name> = "orderflow.<name>.service:main"
   ```
3. Add `orderflow-<name>` to `dependencies` and `[tool.uv.sources]` in the root `pyproject.toml`, then run `uv sync`.
4. Add it to `docker-compose.yml` with the build argument `SERVICE: <name>`. The `Dockerfile` stays the same.
