# syntax=docker/dockerfile:1

# ---- Stage 1 : builder — installe les dépendances dans un venv isolé ----
FROM python:3.12.16-slim-trixie AS builder
WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ---- Stage 2 : image finale — uniquement le venv et le code ----
FROM python:3.12.16-slim-trixie
ARG APP_VERSION=dev
LABEL org.opencontainers.image.title="pipeline-worker" \
      org.opencontainers.image.version="${APP_VERSION}"

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Utilisateur non-root d'UID fixe (compatible user: "10001" et read_only côté compose/stack)
RUN groupadd --gid 10001 app \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY worker.py .

USER 10001
EXPOSE 9100

# Pas de curl dans l'image slim : on interroge /metrics avec Python lui-même
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9100/metrics', timeout=3)"]

CMD ["python", "worker.py"]