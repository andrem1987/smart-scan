# Läuft auf Raspberry Pi (arm64/armv7) und x86. SANE aus Debian, kein pip nötig.
FROM debian:bookworm-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/opt/common:/opt/agent SPOOL_DIR=/spool
RUN apt-get update && apt-get install -y --no-install-recommends \
      sane-utils libsane1 python3 python3-sane python3-requests usbutils ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# Für den Simulator (SMARTSCAN_SIMULATE=1) werden zusätzlich OpenCV/Numpy benötigt:
ARG WITH_SIMULATOR=false
RUN if [ "$WITH_SIMULATOR" = "true" ]; then apt-get update && apt-get install -y --no-install-recommends python3-opencv python3-numpy && rm -rf /var/lib/apt/lists/*; fi
COPY common /opt/common
COPY agent/smartscan_agent /opt/agent/smartscan_agent
VOLUME /spool
CMD ["python3", "-m", "smartscan_agent.main"]
