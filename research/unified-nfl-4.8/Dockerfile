# ForecastEdge Unified NFL Research 4.8 staging worker
# Free Render Docker web service. Research only. NO BET. No deployment is made
# by adding this file. Build context is the repository root so the preserved
# engine, Select 2.4 rule and Unified 4.0 scenario guard stay unchanged.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=10000 \
    RESEARCH44_STAGING_MODE=0 \
    RESEARCH48_PROSPECTIVE_MODE=1 \
    RESEARCH42_SCHEMA=bfo_research26 \
    RESEARCH42_WORK_DIR=/tmp/research48 \
    RESEARCH42_CACHE_DIR=/tmp/research48/cache

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates nodejs \
    && rm -rf /var/lib/apt/lists/* \
    && node --version

WORKDIR /app
COPY . /app

RUN groupadd --gid 10002 research48 \
    && useradd --uid 10002 --gid 10002 --no-create-home --shell /usr/sbin/nologin research48 \
    && mkdir -p /tmp/research48/cache \
    && chown -R research48:research48 /tmp/research48 \
    && chmod +x /app/research/unified-nfl-4.8/worker48.py

USER research48
EXPOSE 10000

CMD ["python3", "research/unified-nfl-4.8/worker48.py"]
