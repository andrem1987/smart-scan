# Läuft auf Raspberry Pi (arm64/armv7) und x86. SANE aus Debian, kein pip nötig.
FROM debian:bookworm-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/opt/common:/opt/agent SPOOL_DIR=/spool
RUN apt-get update && apt-get install -y --no-install-recommends \
      sane-utils libsane1 python3 python3-sane python3-requests python3-pil fonts-dejavu-core usbutils ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# Zusätzliche Pakete, z. B. für Netzwerkscanner per eSCL/AirScan: --build-arg EXTRA_PACKAGES="sane-airscan"
ARG EXTRA_PACKAGES=""
RUN if [ -n "$EXTRA_PACKAGES" ]; then apt-get update && apt-get install -y --no-install-recommends $EXTRA_PACKAGES && rm -rf /var/lib/apt/lists/*; fi
COPY common /opt/common
COPY agent/smartscan_agent /opt/agent/smartscan_agent
VOLUME /spool
CMD ["python3", "-m", "smartscan_agent.main"]
