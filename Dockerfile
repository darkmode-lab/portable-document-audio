# syntax=docker/dockerfile:1
# PDA (Portable Document Audio) — reads documents aloud with the Kokoro voice. AGPL-3.0.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PDA_DATA=/data PDA_BOOKS=/books PDA_MODELS=/app/models PORT=8520 \
    PDA_MODEL=full PDA_NICE=10 PDA_CONVERT=ahead ORT_DISABLE_TELEMETRY=1

WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
# An optional build secret "ca" lets the image build behind a TLS-inspecting proxy; it is not kept in the image.
RUN --mount=type=secret,id=ca \
    if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

# Voice model files are baked into the image (fetched once at build time and checked against
# known hashes), so PDA itself never needs the internet.
ARG MODEL_URL=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
ADD --checksum=sha256:7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5 ${MODEL_URL}/kokoro-v1.0.onnx /app/models/kokoro-v1.0.onnx
ADD --checksum=sha256:6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb ${MODEL_URL}/kokoro-v1.0.int8.onnx /app/models/kokoro-v1.0.int8.onnx
ADD --checksum=sha256:bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d ${MODEL_URL}/voices-v1.0.bin /app/models/voices-v1.0.bin
RUN chmod 644 /app/models/*
COPY app/ /app/
COPY LICENSE NOTICE.md README.md /app/
# Build files ship inside the image too, so the source download is complete (AGPL).
COPY Dockerfile requirements.txt install.sh /app/build/

RUN useradd --uid 1000 --create-home pda && mkdir -p /data && chown pda:pda /data
VOLUME ["/data"]
EXPOSE 8520
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request,os; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8520'), timeout=4)"
CMD ["/app/entrypoint.sh"]
