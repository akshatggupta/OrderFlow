# OrderFlow

Live market data from Deribit, published once to [NATS](https://nats.io) and shared by small independent services. The main goal is low latency inside the pipeline.

```
Deribit ─ ingestion ─ NATS ─┬─ recorder ── TimescaleDB ── history
                            ├─ candles
                            ├─ alerts ──── notifier ── Telegram
                            ├─ strategy ── paper trading
                            └─ website (straight from the browser)
```

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the design and the reasons behind it
- [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md): the build order

## Layout

One repository, one lock file, and one Python package per folder:

```
packages/contracts    protobuf messages shared by every service
packages/common       settings, NATS, streams, metrics, start and stop
packages/database     connection and SQL migrations
packages/cli          the `orderflow` command
services/ingestion    Deribit to NATS
services/recorder     saves everything to the database
services/candles      1s, 1m, 5m and 1h candles from trades
services/history      answers the website's requests for stored data
services/alerts       price rules
services/notifier     sends fired alerts to Telegram
services/strategy     buy and sell signals
services/paper        simulated trading of those signals
web/                  the website
infra/                configuration of NATS, Prometheus and Grafana
tests/integration/    tests with a real NATS and database
```

A service imports from `packages/` only, never from another service. Services talk through NATS.

## Quick start

You need Docker, [uv](https://docs.astral.sh/uv/) and [Task](https://taskfile.dev). On Windows, use WSL2.

```bash
cp .env.example .env     # then set the three passwords, e.g. from: openssl rand -hex 24
task up                  # builds and starts everything
```

Then open <http://localhost:5173>. No real orders are ever sent: trading is simulated.

- `docker compose logs -f strategy` shows what one service is doing.
- `task monitoring` starts Prometheus and Grafana, at <http://localhost:3000>.
- `task probe` measures the latency from ingestion to a subscriber.
- Metrics of ingestion are at `http://127.0.0.1:9100/metrics`. `orderflow_ingestion_exchange_requests_total` counts every call it makes to Deribit. Paper trading makes one more per symbol, ever.

A Deribit API key is optional. Without one, trades arrive in 100 ms batches. A key must belong to the host in `DERIBIT_WS_URL`: test and production accounts are separate. Give it read-only rights.

Alerts go to the notifier's log until `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` are set.

If a host port is already in use, change it in `.env`.

Coming from a version before 24 December 2026: prices stored in the old `nats-data` volume are no longer visible to the services, because NATS now uses accounts. New ones are stored as usual. The old files stay in the volume and do no harm. To free the space: `docker compose exec nats rm -r '/data/jetstream/$G'`.

To run ingestion outside Docker instead:

```bash
task infra
task setup
task run -- ingestion
```

## Commands

| Command | What it does |
|---|---|
| `task up` | Build and start everything |
| `task monitoring` | Start Prometheus and Grafana |
| `task web` | Run the website on this machine and reload it on every change |
| `task infra` | Start NATS and wait until it is healthy |
| `task setup` | Create or update the JetStream streams |
| `task run -- <service>` | Run one service on this machine |
| `task probe -- --count 1000` | Measure latency inside the Compose network. Ingestion must be running there. |
| `task stop` | Stop all containers and keep the stored data |
| `task proto` | Regenerate the Python and TypeScript code after changing the `.proto` file |
| `task lint` | Check style and formatting |
| `task test` | Unit tests |
| `task test:integration` | Integration tests. They start and remove their own NATS and database. |

## Add a service

1. Create `services/<name>/` with a `pyproject.toml` like the one in `services/ingestion`, and the code in `src/orderflow/<name>/`. Do not add `src/orderflow/__init__.py`: the packages share that namespace.
2. Give it a `service.py` with `async def main() -> None`, and register it:
   ```toml
   [project.entry-points."orderflow.services"]
   <name> = "orderflow.<name>.service:main"
   ```
3. Add `orderflow-<name>` to `dependencies` and `[tool.uv.sources]` in the root `pyproject.toml`, then run `uv sync`.
4. Add it to `docker-compose.yml` with the build argument `SERVICE: <name>`. The `Dockerfile` stays the same.
