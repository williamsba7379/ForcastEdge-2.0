# ForecastEdge Unified NFL Research Integration 4.2
# Free Render Docker web service. Research only. NO BET.
# Build context is the repository root so the exact preserved engine,
# Select 2.4 rule, and Unified 4.0 scenario guard are included unchanged.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=10000 \
    RESEARCH42_SCHEMA=bfo_research26 \
    RESEARCH42_WORK_DIR=/tmp/research42 \
    RESEARCH42_CACHE_DIR=/tmp/research42/cache

# Node.js runs the exact unchanged research/bfo-select-2.4/select.mjs and
# research/unified-nfl-4.0/scenario.mjs. No npm dependency is installed.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates nodejs \
    && rm -rf /var/lib/apt/lists/* \
    && node --version

WORKDIR /app
COPY . /app

RUN groupadd --gid 10001 research42 \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin research42 \
    && mkdir -p /tmp/research42/cache \
    && chown -R research42:research42 /tmp/research42 \
    && chmod +x /app/research/unified-nfl-4.2/worker.py /app/research/unified-nfl-4.2/rehearsal.py /app/research/unified-nfl-4.2/run_offline.py

USER research42
EXPOSE 10000

CMD ["python3", "research/unified-nfl-4.2/worker.py"]
