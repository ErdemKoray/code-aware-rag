# One image for the API, the worker and the one-off commands (S22). No secret and no data goes
# into it: settings come from the environment at run time (see docker-compose.yml), and
# .dockerignore lets only the files of the package through.

FROM ghcr.io/astral-sh/uv:0.13.0 AS uv

FROM python:3.14-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
# The dependencies first: they change less often than the code.
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.14-slim
RUN useradd --system --uid 10001 --home-dir /app --no-create-home coderag \
    && mkdir -p /app/data/index /app/data/repos \
    && chown -R coderag /app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER coderag
EXPOSE 8000
# Inside a container "localhost" is the container: the port is limited to this machine where it is
# published (docker-compose.yml).
CMD ["rag", "serve", "--host", "0.0.0.0", "--allow-remote"]
