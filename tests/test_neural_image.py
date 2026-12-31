import hashlib
import os
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from app.providers.image import make_image, image_key
from app.providers.neural_image import settings, validate_png

class NeuralImageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.binary = self.root / "sd-cli"
        self.binary.write_text("#!/bin/sh\nexit 0\n")
        self.binary.chmod(0o700)
        self.model = self.root / "model"
        self.model.write_bytes(b"fixture model")
        self.env = patch.dict(os.environ, {
            "IMAGE_PROVIDER":"stable_diffusion", "SD_CLI":str(self.binary),
            "SD_MODEL":str(self.model), "SD_CLI_SHA256":hashlib.sha256(self.binary.read_bytes()).hexdigest(),
            "SD_MODEL_SHA256":hashlib.sha256(self.model.read_bytes()).hexdigest(),
            "SD_STEPS":"16", "SD_THREADS":"2", "IMAGE_TIMEOUT":"1800",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.out = self.root / "out"
        self.scene = {"id":1, "emotion":"neutre", "visual_prompt":"Moonlit garden", "visual_style":"cinematic"}

    def fake_inference(self, argv, **kwargs):
        self.assertNotIn("POSTIZ_API_KEY", kwargs["env"])
        self.assertEqual(kwargs["env"]["CUDA_VISIBLE_DEVICES"], "")
        w,h = int(argv[argv.index("-W")+1]),int(argv[argv.index("-H")+1])
        im = Image.new("RGB",(w,h),"black")
        im.paste("white",(0,0,w//2,h))
        im.save(argv[argv.index("-o")+1],"PNG")

    def test_cache_and_style_and_seed(self):
        with patch("app.providers.neural_image.subprocess.run", side_effect=self.fake_inference) as run:
            p = make_image(self.scene,self.out)
            self.assertEqual(make_image(self.scene,self.out),p)
            self.assertEqual(run.call_count,1)
            p.write_bytes(b"broken")
            self.assertEqual(make_image(self.scene,self.out),p)
            self.assertEqual(run.call_count,2)
            other=dict(self.scene,visual_style="noir",visual_orientation="portrait")
            q=make_image(other,self.out)
            self.assertNotEqual(p,q)
            validate_png(q,448,768)
            self.assertNotEqual(settings(self.scene)[-1],settings(other)[-1])

    def test_wrong_hash_and_missing_engine_fail_closed(self):
        with patch.dict(os.environ,{"SD_MODEL_SHA256":"0"*64}):
            with self.assertRaises(RuntimeError): make_image(self.scene,self.out)
        self.binary.unlink()
        with self.assertRaises(RuntimeError): make_image(self.scene,self.out)
        self.assertFalse(list(self.out.glob("*.png")))

    def test_blank_output_blocked(self):
        def blank(argv, **kwargs):
            Image.new("RGB",(768,448),"black").save(argv[argv.index("-o")+1])
        with patch("app.providers.neural_image.subprocess.run", side_effect=blank):
            with self.assertRaises(ValueError): make_image(self.scene,self.out)
        self.assertFalse(list(self.out.glob("*.png")))

    def test_engine_error_is_not_a_placeholder(self):
        with patch("app.providers.neural_image.subprocess.run", side_effect=subprocess.CalledProcessError(1, ["sd-cli"])):
            with self.assertRaises(RuntimeError): make_image(self.scene,self.out)
        self.assertFalse(list(self.out.glob("*.png")))

    def test_existing_procedural_provider(self):
        with patch.dict(os.environ, {"IMAGE_PROVIDER":"procedural"}):
            result=make_image(self.scene,self.out)
            with Image.open(result) as im:
                self.assertEqual(im.size,(1280,720))
                im.verify()
            self.assertEqual(result,make_image(self.scene,self.out))

    def test_cache_identity_changes(self):
        k=image_key(self.scene)
        with patch.dict(os.environ,{"SD_STEPS":"20"}):
            self.assertNotEqual(k,image_key(self.scene))
        self.model.write_bytes(b"changed")
        self.assertNotEqual(k,image_key(self.scene))

if __name__ == "__main__":
    unittest.main()
