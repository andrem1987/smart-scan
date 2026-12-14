FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/opt/common:/opt/agent DATA_DIR=/data
WORKDIR /opt/controller
# Schrift für die Testseiten des eingebauten Scanner-Simulators (Umlaute, €)
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
COPY controller/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY common /opt/common
COPY controller/app /opt/controller/app
# Agent-Code für den eingebauten Scanner-Simulator (läuft im Controller-Prozess, ohne SANE)
COPY agent/smartscan_agent /opt/agent/smartscan_agent
VOLUME /data
EXPOSE 8080
# start-interval: in den ersten 60 s alle 2 s prüfen – Reverse-Proxys wie Traefik leiten erst an
# „healthy“ Container weiter, sonst wäre der Controller bis zur ersten Prüfung (30 s) nicht erreichbar
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --start-interval=2s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/healthz')"
# Nur EIN Worker-Prozess: Eventbus und Job-Vergabe laufen im Prozess.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
