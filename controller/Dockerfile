FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/opt/common DATA_DIR=/data
WORKDIR /opt/controller
COPY controller/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY common /opt/common
COPY controller/app /opt/controller/app
VOLUME /data
EXPOSE 8080
# start-interval: in den ersten 60 s alle 2 s prüfen – Reverse-Proxys wie Traefik leiten erst an
# „healthy“ Container weiter, sonst wäre der Controller bis zur ersten Prüfung (30 s) nicht erreichbar
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --start-interval=2s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/healthz')"
# Nur EIN Worker-Prozess: Eventbus und Job-Vergabe laufen im Prozess.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
