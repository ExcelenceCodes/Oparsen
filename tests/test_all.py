import tempfile, unittest, os
from pathlib import Path
import numpy as np
from oparsen import audio
from oparsen.core import Store
from oparsen.engines import Kokoro, chunks
from oparsen.jobs import Job

class Tests(unittest.TestCase):
    x = (0.3 * np.sin(np.linspace(0, 2000, 24000))).astype(np.float32)
    def test_edits(self):
        self.assertEqual(len(audio.cut(self.x, 0, 100)), 23900)
        self.assertEqual(len(audio.trim(self.x, 0, 100)), 100)
        self.assertEqual(len(audio.silence(self.x, 5, 10)), 24010)
    def test_export_all_formats(self):
        with tempfile.TemporaryDirectory() as d:
            for ext in ("wav", "flac", "ogg", "mp3", "m4a"):
                p = Path(d) / f"a.{ext}"
                audio.export(p, self.x, 24000, -16.0, "t")
                self.assertGreater(p.stat().st_size, 500, ext)
    def test_store_and_chunks(self):
        s = Store(":memory:"); s.set("a", 1); s.add("hi", "v")
        self.assertEqual((s.get("a"), s.recent()), ("1", [("hi", "v")]))
        self.assertTrue(all(len(c) <= 300 for c in chunks("word " * 500)))
    @unittest.skipUnless(os.getenv("OPARSEN_MODEL_TEST"), "downloads the model")
    def test_real_speech(self):
        x, sr = Kokoro().generate(Job(None), "Hello from Oparsen.", "af_heart", 1.0)
        self.assertGreater(len(x), sr // 2)
