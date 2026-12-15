FROM python:3.12.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.12.16 /uv /usr/local/bin/uv


WORKDIR /app


COPY pyproject.toml uv.lock ./

RUN uv sync --locked

ENV PATH="/app/.venv/bin:$PATH"


COPY nimbus/ nimbus/
COPY prompts/ prompts/
COPY conf/ conf/