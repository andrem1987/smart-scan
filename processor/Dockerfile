# trixie: enthält den JBIG2-Encoder (Paket jbig2) – S/W-Seiten werden damit deutlich kleiner
FROM python:3.12-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/opt/common:/opt/processor WORK_DIR=/work
# Weitere OCR-Sprachen: Build-Argument EXTRA_LANGS="fra ita" o. ä.
ARG EXTRA_LANGS=""
RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng tesseract-ocr-osd \
      $(for l in $EXTRA_LANGS; do echo tesseract-ocr-$l; done) \
      ghostscript unpaper pngquant qpdf jbig2 libglib2.0-0t64 \
    && rm -rf /var/lib/apt/lists/*
COPY processor/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY common /opt/common
COPY processor/smartscan_processor /opt/processor/smartscan_processor
VOLUME /work
CMD ["python", "-m", "smartscan_processor.main"]
