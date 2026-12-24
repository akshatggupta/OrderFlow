# syntax=docker/dockerfile:1

# One recipe for every Python service. SERVICE is a folder name under services/:
#   docker build --build-arg SERVICE=ingestion -t orderflow-ingestion .

FROM python:3.12-slim-trixie AS base
WORKDIR /app

FROM base AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /bin/
ENV UV_FROZEN=1 UV_NO_DEV=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
ARG SERVICE

# Third-party packages change rarely, so they get their own cached layer.
COPY pyproject.toml uv.lock ./
COPY --parents packages/*/pyproject.toml services/*/pyproject.toml ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --no-install-workspace \
        --package orderflow-cli --package "orderflow-${SERVICE:?pass --build-arg SERVICE=<name>}"

COPY packages packages
COPY services/$SERVICE services/$SERVICE
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --no-editable --package orderflow-cli --package "orderflow-$SERVICE"

FROM base
RUN useradd --system --no-create-home orderflow
COPY --from=build /app/.venv .venv
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 METRICS_HOST=0.0.0.0
USER orderflow
ENTRYPOINT ["orderflow"]
