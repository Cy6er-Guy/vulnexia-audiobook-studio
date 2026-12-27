FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg espeak-ng ca-certificates fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
WORKDIR /studio
COPY requirements.txt .
RUN pip install -r requirements.txt
RUN groupadd -g 10001 studio && useradd -u 10001 -g studio -m studio && mkdir /data /models && chown -R studio:studio /data /models
COPY --chown=studio:studio app app
COPY --chown=studio:studio scripts scripts
COPY --chown=studio:studio tests tests
USER studio
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8080"]
