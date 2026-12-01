ARG BASE_IMAGE=localhost/astra-web-base:py314
FROM ghcr.io/astral-sh/uv:0.12.21 AS uv
FROM ${BASE_IMAGE} AS dependencies

WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock /app/
# No BuildKit RUN mounts: supported by the older Buildah on Ubuntu 22.04.
RUN uv sync --locked --no-dev --no-cache

FROM ${BASE_IMAGE} AS api
WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"
COPY --from=dependencies /app/.venv /app/.venv
COPY astra_web /app/astra_web
COPY start.sh /app/start.sh
RUN chmod 755 /app/start.sh \
    && mkdir -p /app/data/generator /app/data/simulation
ENTRYPOINT ["/app/start.sh"]
