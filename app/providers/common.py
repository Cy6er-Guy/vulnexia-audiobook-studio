import hashlib
import json
import subprocess
import os
from .. import config

def key(*parts):
    return hashlib.sha256(json.dumps(parts,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:24]

def run(args, timeout=None, **kw):
    """No shell interpolation; process output bounded by callers and timeouts."""
    try:
        return subprocess.run([str(x) for x in args],check=True,timeout=timeout or config.COMMAND_TIMEOUT,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
    except subprocess.CalledProcessError as e:
        raise RuntimeError(e.stderr.decode(errors="replace")[-1800:]) from e

def ffmpeg(*args):
    return run(["ffmpeg","-hide_banner","-loglevel","error","-nostdin","-y","-filter_threads",str(config.THREADS),*args])

def atomic_text(path, value):
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(value,encoding="utf-8")
    os.replace(tmp,path)
