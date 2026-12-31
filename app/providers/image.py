"""Original seeded illustrations, local stock assets, and optional CPU diffusion adapter."""
from abc import ABC, abstractmethod
from pathlib import Path
import math
import os
import random
import re
import shlex
from PIL import Image, ImageDraw, ImageFont, ImageOps
from .common import key, run
from .. import config
from .neural_image import StableDiffusion, neural_key, settings as neural_settings, verified_resources, validate_png

PALETTES={
 "neutre":("#172c40","#7badae","#e8bb7d"),"heureux":("#24465a","#ecb76c","#fff1ac"),
 "nerveux":("#392539","#a06a66","#efb278"),"triste":("#18253c","#657891","#a1b9ca"),
 "en_colere":("#2f1b29","#ad4a3e","#ffb368"),"tendu":("#0d2032","#456a6a","#f1a86b"),
 "sarcastique":("#2a2449","#846eac","#e3bb9a")}
def rgb(s): return tuple(bytes.fromhex(s.lstrip("#")))
def blend(a,b,t): return tuple(round(x+(y-x)*t) for x,y in zip(a,b))

class ImageProvider(ABC):
    @abstractmethod
    def generate(self,scene,output): ...

class Procedural(ImageProvider):
    def generate(self,scene,output):
        w,h=1280,720; seed=int(key(scene["visual_prompt"],scene["id"],scene.get("image_revision","")),16); rng=random.Random(seed)
        dark,mid,light=map(rgb,PALETTES[scene["emotion"]])
        im=Image.new("RGB",(w,h)); d=ImageDraw.Draw(im)
        for y in range(h): d.line((0,y,w,y),fill=blend(dark,mid,y/h))
        cx=rng.randint(300,1000); cy=rng.randint(100,260)
        for radius in range(120,20,-4):
            color=blend(mid,light,(120-radius)/110*.8)
            d.ellipse((cx-radius,cy-radius,cx+radius,cy+radius),fill=color)
        for layer in range(5):
            base=380+layer*70; color=blend(mid,dark,.24+layer*.15)
            pts=[(0,h)]+[(x,base+rng.randint(-90,35)) for x in range(0,w+130,130)]+[(w,h)]
            d.polygon(pts,fill=color)
        prompt=scene["visual_prompt"].lower()
        if re.search(r"ville|maison|city|house|building|village|street|rue",prompt):
            for x in range(20,w,100):
                y=rng.randint(390,590); bw=rng.randint(35,90)
                d.rectangle((x,y,x+bw,h),fill=dark)
                for yy in range(y+16,h-20,25):
                    d.rectangle((x+12,yy,x+19,yy+9),fill=light)
        else:
            for x in range(20,w,75):
                y=rng.randint(430,680); tall=rng.randint(35,170)
                d.polygon([(x,y-tall),(x-tall*.3,y),(x+tall*.3,y)],fill=dark)
        # Fine original paper texture.
        for _ in range(10000):
            x,y=rng.randrange(w),rng.randrange(h)
            d.point((x,y),fill=blend(im.getpixel((x,y)),light,.09))
        style=scene.get("visual_style")
        if style=="noir":
            im=ImageOps.autocontrast(ImageOps.grayscale(im)).convert("RGB")
        elif style=="watercolor":
            from PIL import ImageFilter
            im=Image.blend(im.filter(ImageFilter.GaussianBlur(2)),Image.new("RGB",im.size,"#f5e6d1"),.30)
        elif style=="minimal":
            im=ImageOps.posterize(im,3)
        im.save(output,"PNG")

class Assets(ImageProvider):
    def generate(self,scene,output):
        paths=sorted(p for p in (config.DATA/"assets").glob("*") if p.is_file() and p.suffix.lower() in {".jpg",".jpeg",".png",".webp"})
        if not paths: return Procedural().generate(scene,output)
        tokens=set(re.findall(r"\w+",scene["visual_prompt"].lower()))
        paths.sort(key=lambda p:len(tokens & set(re.findall(r"\w+",p.stem.lower()))),reverse=True)
        with Image.open(paths[0]) as im:
            ImageOps.fit(im.convert("RGB"),(1280,720)).save(output,"PNG")

class CommandImage(ImageProvider):
    def generate(self,scene,output):
        # Administrator supplies a trusted local wrapper (e.g. stable-diffusion.cpp).
        values={"prompt":scene["visual_prompt"],"output":str(output),"seed":str(int(key(scene["visual_prompt"]),16)%2147483647)}
        run([x.format(**values) for x in shlex.split(os.environ["IMAGE_COMMAND"])],timeout=int(os.getenv("IMAGE_TIMEOUT","1800")))
        with Image.open(output) as im: im.verify()

def image_key(scene):
    if os.getenv("IMAGE_PROVIDER","procedural")=="stable_diffusion":
        return neural_key(scene)
    return key("image-v2",os.getenv("IMAGE_PROVIDER","procedural"),os.getenv("IMAGE_CACHE_VERSION","1"),scene["id"],scene["emotion"],scene["visual_prompt"],scene.get("image_revision",""))

def make_image(scene,folder):
    folder.mkdir(parents=True,exist_ok=True)
    tag=image_key(scene); out=folder/f"{tag}.png"
    neural=os.getenv("IMAGE_PROVIDER","procedural")=="stable_diffusion"
    if neural:
        params=neural_settings(scene)
        verified_resources(params)
        if out.exists():
            try:
                validate_png(out,params[7],params[8])
                return out
            except (OSError,ValueError):
                pass
    elif out.exists(): return out
    import tempfile
    fd,name=tempfile.mkstemp(prefix=tag+"-",suffix=".tmp.png",dir=folder)
    os.close(fd)
    tmp=Path(name)
    try:
        provider={"procedural":Procedural,"assets":Assets,"command":CommandImage,"stable_diffusion":StableDiffusion}[os.getenv("IMAGE_PROVIDER","procedural")]()
        provider.generate(scene,tmp)
        with Image.open(tmp) as im: im.verify()
        os.replace(tmp,out)
    finally: tmp.unlink(missing_ok=True)
    return out

