FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ARG CHROME_PROVIDER=chrome-for-testing
ENV ULTRON_BROWSER_PROVIDER=${CHROME_PROVIDER}

ENV HOME=/root \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:${PATH}" \
    ULTRON_BROWSER_HEADLESS=true \
    ULTRON_LATEX_COMPILER=/usr/local/bin/tectonic

WORKDIR /app

COPY pyproject.toml uv.lock ./

RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 unzip \
    && uv sync --frozen --no-dev --no-install-project \
    && playwright install-deps chromium \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

COPY scripts/install_browser.py ./scripts/
ARG CHROME_FOR_TESTING_VERSION

RUN case "$CHROME_PROVIDER" in \
        chrome-for-testing|playwright) ;; \
        *) echo "Unknown CHROME_PROVIDER: $CHROME_PROVIDER" >&2; exit 1 ;; \
    esac \
    && playwright install --no-shell chromium \
    && python scripts/install_browser.py --destination /opt/chrome-for-testing --version "${CHROME_FOR_TESTING_VERSION:-}"

COPY README.md ./
COPY src ./src
COPY scripts ./scripts
COPY schemas ./schemas
COPY docker/entrypoint.sh /usr/local/bin/ultron-entrypoint

RUN chmod +x /usr/local/bin/ultron-entrypoint \
    && uv sync --frozen --no-dev \
    && (uv run --frozen python -c "from scripts.init import install_tectonic; install_tectonic('/usr/local/bin')" || true)

EXPOSE 8000

ENTRYPOINT ["/usr/local/bin/ultron-entrypoint"]
CMD ["api"]
