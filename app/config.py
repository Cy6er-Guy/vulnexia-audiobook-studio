import os
from pathlib import Path

DATA = Path(os.getenv("DATA_DIR", "/data"))
MODELS = Path(os.getenv("MODELS_DIR", "/models"))
REDIS_URL = os.getenv("REDIS_URL", "redis://valkey:6379/0")
MAX_TEXT = int(os.getenv("MAX_TEXT_CHARS", "1000000"))
MAX_UPLOAD = int(os.getenv("MAX_UPLOAD_BYTES", "20000000"))
JOB_TIMEOUT = int(os.getenv("JOB_TIMEOUT", "86400"))
COMMAND_TIMEOUT = int(os.getenv("COMMAND_TIMEOUT", "900"))
THREADS = max(1, int(os.getenv("CPU_THREADS", "2")))
WIDTH, HEIGHT, FPS = 1920, 1080, 30
