FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV HOME=/root \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:${PATH}" \
    ULTRON_BROWSER_HEADLESS=true \
    ULTRON_LATEX_COMPILER=/usr/local/bin/tectonic

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY scripts ./scripts
COPY schemas ./schemas
COPY docker/entrypoint.sh /usr/local/bin/ultron-entrypoint

RUN chmod +x /usr/local/bin/ultron-entrypoint \
    && uv sync --frozen --no-dev \
    && uv run --frozen playwright install --with-deps chromium \
    && (uv run --frozen python -c "from scripts.init import install_tectonic; install_tectonic('/usr/local/bin')" || true)

EXPOSE 8000

ENTRYPOINT ["/usr/local/bin/ultron-entrypoint"]
CMD ["api"]