FROM python:3.11-slim-bookworm

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PATH="/root/.local/bin:/app/.venv/bin:${PATH}"

RUN set -euo pipefail; \
    apt-get -o Acquire::Retries=3 update; \
    for attempt in 1 2 3; do \
      if apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
        ca-certificates \
        curl \
        libasound2 \
        libatk-bridge2.0-0 \
        libatk1.0-0 \
        libcairo2 \
        libgbm1 \
        libglib2.0-0 \
        libgtk-3-0 \
        libnss3 \
        libpango-1.0-0 \
        libx11-xcb1 \
        libxcb1 \
        libxcomposite1 \
        libxdamage1 \
        libxext6 \
        libxfixes3 \
        libxi6 \
        libxkbcommon0 \
        libxrandr2 \
        libxshmfence1 \
        libxtst6 \
        nodejs \
        x11vnc \
        xvfb; then \
        break; \
      fi; \
      if [[ "$attempt" == "3" ]]; then exit 1; fi; \
      sleep 3; \
    done; \
    apt-get clean; \
    rm -rf /var/lib/apt/lists/*

RUN curl -LsSf --retry 3 --retry-delay 2 https://astral.sh/uv/install.sh | sh

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

RUN uv run playwright install chromium

RUN mkdir -p /opt && \
    curl -LsSf --retry 3 --retry-delay 2 \
      https://github.com/novnc/noVNC/archive/refs/tags/v1.5.0.tar.gz \
      | tar -xz -C /opt && \
    mv /opt/noVNC-1.5.0 /opt/novnc

RUN browser_path="$(find /ms-playwright -type f -path '*/chrome-linux/chrome' -print -quit)"; \
    test -n "$browser_path"; \
    ln -sf "$browser_path" /usr/local/bin/chromium

COPY . .

RUN mkdir -p data browser_data /ms-playwright && \
    chmod +x docker/entrypoint-ui.sh

CMD ["uv", "run", "python", "main.py", "--help"]
