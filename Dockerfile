# Review app. linux/arm64, runtime dependencies only.
FROM --platform=linux/arm64 python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Dependency layer. Application source is not in this layer, so it
# stays cached when the code changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-group dev --no-install-project

# .dockerignore drops secrets, the host virtualenv, and local data.
# A new package is picked up here without editing this file.
COPY . .
RUN uv sync --frozen --no-group dev

# After the dependency layers, so a different uid does not rebuild them.
# Default 1000. macOS bind mounts may need APP_UID=501.
ARG APP_UID=1000
RUN groupadd --gid "${APP_UID}" app \
    && useradd --uid "${APP_UID}" --gid app --create-home --no-log-init app \
    && chown -R app:app /app

USER app

EXPOSE 8000

CMD ["uvicorn", "review.asgi:app", "--host", "0.0.0.0", "--port", "8000"]
