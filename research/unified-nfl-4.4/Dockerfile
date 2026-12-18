# ForecastEdge Unified NFL Research 4.4 staging infrastructure repair
# Free Render Docker web service. Research only. NO BET.
# Build context is the repository root so the exact preserved engine,
# Select 2.4 rule, and Unified 4.0 scenario guard are included unchanged.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=10000 \
    RESEARCH44_STAGING_MODE=1 \
    RESEARCH42_SCHEMA=bfo_research26 \
    RESEARCH42_WORK_DIR=/tmp/research44 \
    RESEARCH42_CACHE_DIR=/tmp/research44/cache

# Node.js runs the exact unchanged research/bfo-select-2.4/select.mjs and
# research/unified-nfl-4.0/scenario.mjs. No npm dependency is installed.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates nodejs \
    && rm -rf /var/lib/apt/lists/* \
    && node --version

WORKDIR /app
COPY . /app

RUN groupadd --gid 10001 research44 \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin research44 \
    && mkdir -p /tmp/research44/cache \
    && chown -R research44:research44 /tmp/research44 \
    && chmod +x /app/research/unified-nfl-4.4/worker.py /app/research/unified-nfl-4.4/live_staging.py

USER research44
EXPOSE 10000

CMD ["python3", "research/unified-nfl-4.4/worker.py"]
