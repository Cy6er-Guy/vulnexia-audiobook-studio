# Public CI-only fixture, NOT the private Workspace application.
FROM python:3.12-slim-bookworm
WORKDIR /app
COPY server.py /app/server.py
USER 10001:10001
CMD ["python", "/app/server.py"]
