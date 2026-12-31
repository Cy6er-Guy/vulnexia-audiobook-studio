"""Opt-in CPU inference using a trusted, locally provisioned sd-cli and SD 1.5."""
import hashlib
import os
import re
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageStat
from .common import key
from .. import config

MODEL_SHA256 = "6ce0161689b3853acaa03779ec93eafe75a02f4ced659bee03f50797806fa2fa"
STYLES = {
    "cinematic": "cinematic illustration, rich detailed environment, atmospheric lighting",
    "noir": "black and white noir film still, dramatic chiaroscuro",
    "watercolor": "hand-painted watercolor, soft pigment, detailed illustration",
    "minimal": "minimalist editorial illustration, elegant composition, restrained palette",
}
NEGATIVE = "text, lettering, watermark, logo, low resolution, blurry, malformed anatomy, cropped subject"

def settings(scene):
    binary = Path(os.getenv("SD_CLI", str(config.MODELS / "visual/sd-cli")))
    model = Path(os.getenv("SD_MODEL", str(config.MODELS / "visual/v1-5-pruned-emaonly.safetensors")))
    digest = os.getenv("SD_MODEL_SHA256", MODEL_SHA256).lower()
    binary_digest = os.getenv("SD_CLI_SHA256", "").lower()
    steps = int(os.getenv("SD_STEPS", "16"))
    threads = int(os.getenv("SD_THREADS", str(min(4, config.THREADS))))
    timeout = int(os.getenv("IMAGE_TIMEOUT", "1800"))
    if not re.fullmatch(r"[a-f0-9]{64}", digest) or (binary_digest and not re.fullmatch(r"[a-f0-9]{64}", binary_digest)):
        raise ValueError("Empreinte SHA-256 Stable Diffusion invalide.")
    if not (4 <= steps <= 30 and 1 <= threads <= 8 and 30 <= timeout <= 7200):
        raise ValueError("Paramètres Stable Diffusion hors limites.")
    orientation = scene.get("visual_orientation", "landscape")
    if orientation not in ("landscape", "portrait"):
        raise ValueError("Orientation image inconnue.")
    width, height = (768, 448) if orientation == "landscape" else (448, 768)
    description = scene["visual_prompt"].strip()
    if not description:
        raise ValueError("Description visuelle vide.")
    prompt = ", ".join((description[:700], STYLES.get(scene.get("visual_style"), STYLES["cinematic"]), "full scene, no lettering, no logo"))
    seed = int(key(scene["id"], scene.get("image_revision", ""), prompt, orientation), 16) % 2147483647
    return binary, model, digest, binary_digest, steps, threads, timeout, width, height, prompt, seed

def identity(path):
    try:
        s = path.stat()
        return (str(path), s.st_size, s.st_mtime_ns, s.st_ino, s.st_dev)
    except OSError:
        return (str(path), "missing")

@lru_cache(maxsize=8)
def sha256(file_identity):
    with open(file_identity[0], "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def verified_resources(params):
    binary, model, digest, binary_digest = params[:4]
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise RuntimeError("Stable Diffusion : exécutable CPU absent ou non exécutable.")
    if not model.is_file():
        raise RuntimeError("Stable Diffusion : modèle absent.")
    if not binary_digest:
        raise RuntimeError("Stable Diffusion : SD_CLI_SHA256 doit être configuré.")
    if sha256(identity(binary)) != binary_digest or sha256(identity(model)) != digest:
        raise RuntimeError("Stable Diffusion : empreinte du moteur ou du modèle incorrecte.")

def neural_key(scene):
    p = settings(scene)
    return key("sd-cpu-v1", identity(p[0]), identity(p[1]), *p[2:], NEGATIVE,
               os.getenv("IMAGE_CACHE_VERSION", "1"))

def validate_png(path, width, height):
    with Image.open(path) as image:
        if image.format != "PNG" or image.size != (width, height):
            raise ValueError("Stable Diffusion : format ou dimensions invalides.")
        image.load()
        rgb = image.convert("RGB")
        if max(ImageStat.Stat(rgb).stddev) < 3:
            raise ValueError("Stable Diffusion : image uniforme ou vide.")

class StableDiffusion:
    def generate(self, scene, output):
        p = settings(scene)
        verified_resources(p)
        binary, model, _, _, steps, threads, timeout, width, height, prompt, seed = p
        with tempfile.TemporaryDirectory(prefix="sd-", dir=Path(output).parent) as tmp:
            candidate = Path(tmp) / "image.png"
            argv = [str(binary.resolve()), "-m", str(model.resolve()), "-p", prompt,
                    "-n", NEGATIVE, "-W", str(width), "-H", str(height),
                    "--steps", str(steps), "-s", str(seed), "-t", str(threads), "-o", str(candidate)]
            # Do not inherit credentials, GPU visibility or user-controlled shell commands.
            env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "LD_LIBRARY_PATH") if k in os.environ}
            env.update(HOME=tmp, CUDA_VISIBLE_DEVICES="")
            try:
                subprocess.run(argv, cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               check=True, timeout=timeout)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
                raise RuntimeError("Échec du moteur Stable Diffusion CPU : "+type(exc).__name__) from exc
            validate_png(candidate, width, height)
            # Normalize metadata and format; generated files cannot be arbitrary external assets.
            with Image.open(candidate) as image:
                image.convert("RGB").save(output, "PNG")
