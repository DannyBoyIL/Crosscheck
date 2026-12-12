# One image: the API, which also serves the built page on the same port. Built for arm64 in CI (the
# server is a t4g.micro, shared with Tally).

FROM node:24-alpine AS web
RUN npm install --global pnpm@12.16.1
WORKDIR /web
COPY web/package.json web/pnpm-lock.yaml ./
RUN --mount=type=cache,target=/pnpm-store pnpm install --frozen-lockfile --store-dir /pnpm-store
COPY web/ ./
RUN pnpm build

FROM python:3.12-slim AS app
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
# copy: on Linux uv hardlinks from its cache, and NLTK 3.10 refuses to open a hardlinked data file.
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# The dependencies first, so a code change doesn't reinstall them. No dev or report groups.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY src src
COPY data data
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev
COPY --from=web /web/dist web/dist
ENV PATH=/app/.venv/bin:$PATH
# The demo database is seeded, so it is built once here and is the same in every container. The
# vector index needs the API key, so it is built on the first live question and kept in a volume.
RUN python -m crosscheck.database >/dev/null \
    && useradd --system --uid 1001 app \
    && mkdir -p var/index && chown app var/index
USER app
ENV CROSSCHECK_DEMO=true \
    CROSSCHECK_TRUST_PROXY=true
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["uvicorn", "crosscheck.api:app", "--host", "0.0.0.0", "--port", "8000"]
