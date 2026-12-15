# Single deployable image: API + web UI + JDK 21 + Maven.
# In this image SANDBOX=local: builds run inside the container, which is the isolation boundary.
# For local development with stricter isolation (no network for tests), run the app on the host with SANDBOX=docker.
FROM maven:3.9-eclipse-temurin-21

LABEL org.opencontainers.image.title="Jakartify" \
      org.opencontainers.image.description="Agentic migration of Java 8 Maven projects to Spring Boot 3 / Java 21"

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv git \
 && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 10001 app
WORKDIR /app

COPY requirements.txt .
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    SANDBOX=local \
    METRICS_ENABLED=true \
    JAKARTIFY_DATA_DIR=/data \
    MAVEN_OPTS="-Xmx512m"

COPY jakartify ./jakartify
COPY web ./web
COPY samples ./samples

RUN mkdir -p /data /home/app/.m2 && chown -R app:app /data /app /home/app/.m2
USER app

# Warm the Maven cache with Spring Boot's test dependencies so the first job is fast.
RUN python3 -m jakartify migrate samples/bank-ledger --provider rules --sandbox local --out /tmp/warm >/dev/null 2>&1; rm -rf /tmp/warm; true

# 8000 serves the UI, the REST API and Prometheus metrics at /metrics
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1
CMD ["sh", "-c", "uvicorn jakartify.api.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
