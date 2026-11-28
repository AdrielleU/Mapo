# gosom/google-maps-scraper, mapo's default scraping engine, tracked as a pinned
# upstream. This line is the one place its version is set: scripts/install_gosom.sh
# installs the same version locally, scripts/check_gosom.sh reports newer releases.
ARG GOSOM_VERSION=1.30.1
ARG GO_VERSION=1.27.4

# --- gosom: build the binary from the release tag, plus the Playwright driver
#     and Chromium its browser mode needs (same playwright-go version as gosom) ---
FROM golang:${GO_VERSION}-trixie AS gosom
ARG GOSOM_VERSION
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers \
    PLAYWRIGHT_DRIVER_PATH=/opt/ms-playwright-go
RUN git clone --depth 1 --branch "v${GOSOM_VERSION}" \
      https://github.com/gosom/google-maps-scraper.git /src
WORKDIR /src
RUN CGO_ENABLED=0 go build -ldflags="-w -s" -o /out/google-maps-scraper
RUN pw_version=$(go list -m -f '{{.Version}}' github.com/mxschmitt/playwright-go) \
 && go install "github.com/mxschmitt/playwright-go/cmd/playwright@${pw_version}" \
 && playwright install chromium

# --- mapo ---
FROM python:3.15-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1
ENV DEBIAN_FRONTEND=noninteractive

# Chromium libraries, for gosom's Chromium and CloakBrowser (also Chromium)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libatspi2.0-0 libcups2 \
    libdrm2 libdbus-1-3 libxkbcommon0 libxcomposite1 libxdamage1 libxfixes3 \
    libxrandr2 libgbm1 libpango-1.0-0 libcairo2 \
    libxcursor1 libasound2 libx11-6 libx11-xcb1 libxext6 libxi6 libxcb1 \
    fonts-liberation ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=gosom /out/google-maps-scraper /usr/local/bin/google-maps-scraper
COPY --from=gosom /opt/browsers /opt/browsers
COPY --from=gosom /opt/ms-playwright-go /opt/ms-playwright-go
# gosom reports usage to PostHog unless this is set (mapo also sets it per run).
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers \
    PLAYWRIGHT_DRIVER_PATH=/opt/ms-playwright-go \
    DISABLE_TELEMETRY=1

# CloakBrowser downloads its Chromium on first launch, which needs a licence key
# (CLOAKBROWSER_LICENSE_KEY). Keep the download in a volume: see docker-compose.yaml.
ENV CLOAKBROWSER_CACHE_DIR=/app/cloakbrowser

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy only what's needed (avoids .dockerignore pattern issues with backend/data/)
COPY backend/ ./backend/
COPY frontend/ ./frontend/
COPY scripts/ ./scripts/
COPY mapo.yaml run.py ./

RUN mkdir -p data
RUN python scripts/generate_frontend_data.py

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import httpx; httpx.get('http://localhost:8000/api/v1/health', timeout=5)"

CMD ["python", "run.py"]
