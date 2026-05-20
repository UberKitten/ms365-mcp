# =============================================================
# ms365-mcp container — Python 3.12 slim, uv-managed install
# =============================================================
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

# Install uv for fast, deterministic dependency resolution.
RUN pip install --no-cache-dir uv

WORKDIR /app

# Install dependencies first for better layer caching.
COPY pyproject.toml README.md ./
COPY src ./src

# `uv pip install --system` installs into the container's site-packages.
RUN uv pip install --system --no-cache .

EXPOSE 8000

# Healthcheck: confirm the streamable-HTTP listener is bound.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import socket,sys; s=socket.socket(); s.settimeout(3); s.connect(('localhost',8000)); s.close()" || exit 1

CMD ["python", "-m", "ms365_mcp"]
