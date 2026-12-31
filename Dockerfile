FROM node:22-bookworm-slim AS node-runtime
FROM python:3.12-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg espeak-ng ca-certificates fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
WORKDIR /studio
COPY requirements.txt .
RUN pip install -r requirements.txt
RUN groupadd -g 10001 studio && useradd -u 10001 -g studio -m studio && mkdir /data /models && chown -R studio:studio /data /models
USER studio
# Fresh named volumes inherit the preinstalled model; worker.sh also repairs older volumes.
RUN python -m piper_tts.download_voices --data-dir /models ar_JO-kareem-medium
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8080"]

FROM base AS worker
USER root
ARG INSTALL_GOOGLE_AI=1
ARG INSTALL_KOKORO=0
RUN if [ "$INSTALL_KOKORO" = 1 ]; then pip install "kokoro-onnx==0.4.9"; fi
# Node 22 is required by recent Camoufox packages; use the matching Debian base.
COPY --from=node-runtime /usr/local/bin/node /usr/local/bin/node
COPY --from=node-runtime /usr/local/lib/node_modules/ /usr/local/lib/node_modules/
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
ENV HOME=/home/studio XDG_CACHE_HOME=/home/studio/.cache
# Fetch the upstream script at a fixed commit, not a mutable branch. No source vendored.
RUN if [ "$INSTALL_GOOGLE_AI" = 1 ]; then \
      apt-get update && apt-get install -y --no-install-recommends curl unzip libgtk-3-0 libdbus-glib-1-2 libasound2 libx11-xcb1 libxt6 libnss3 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 libdrm2 fonts-liberation && \
      rm -rf /var/lib/apt/lists/* && \
      mkdir -p /opt/google-ai && chown studio:studio /opt/google-ai && \
      curl -fsSL --retry 3 --max-time 60 https://raw.githubusercontent.com/KevCui/google-ai-search-cli/28db72a9ea661fc09ebf4001894e9f602c6e60c6/gai.js -o /opt/google-ai/gai.js && \
      echo '67a323507580d5d4a6874e8677a27fda0d71400a9bc3d10a87b76991e429e70e  /opt/google-ai/gai.js' | sha256sum -c - && \
      chmod 755 /opt/google-ai/gai.js && ln -s /opt/google-ai/gai.js /usr/local/bin/gai; \
    fi
USER studio
WORKDIR /opt
RUN if [ "$INSTALL_GOOGLE_AI" = 1 ]; then cd /opt/google-ai && npm install --no-audit --no-fund --save-exact 'playwright-core@<1.63' camoufox node-html-markdown diff && npx --no-install camoufox fetch && node --check gai.js; fi
WORKDIR /studio
COPY --chown=studio:studio app app
COPY --chown=studio:studio scripts scripts
COPY --chown=studio:studio tests tests
CMD ["sh","scripts/worker.sh"]

FROM base AS web
COPY --chown=studio:studio app app
COPY --chown=studio:studio scripts scripts
COPY --chown=studio:studio tests tests

