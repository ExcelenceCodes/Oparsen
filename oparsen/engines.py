import hashlib, os, re, sys, tempfile, urllib.request
from pathlib import Path
import numpy as np
import soundfile as sf
import concurrent.futures
import re
import numpy as np
from .core import OparsenError, home

BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = ("kokoro-v1.0.int8.onnx", "voices-v1.0.bin")
LANGS = {"a": "en-us", "b": "en-gb", "e": "es", "f": "fr-fr", "h": "hi", "i": "it", "p": "pt-br"}

REGION_SHORT = {"a": "US", "b": "UK", "j": "JP", "z": "CN", "e": "ES", "f": "FR", "h": "IN", "i": "IT", "p": "PT"}

def pretty_voice(code):
    if not code or "_" not in code:
        return code
    prefix, name = code.split("_", 1)
    reg = REGION_SHORT.get(prefix[0], prefix[0].upper())
    gen = "F" if len(prefix) > 1 and prefix[1] == "f" else ("M" if len(prefix) > 1 and prefix[1] == "m" else "")
    return f"{name.replace('_', ' ').title()} ({reg} · {gen})" if gen else f"{name.replace('_', ' ').title()} ({reg})"

TAG_RE = re.compile(r"\[([^\[\]]+)\]")

def parse_markup(text, base_speed=1.0, base_voice="af_heart"):
    """Parse ElevenLabs-style [tag] and [voice: name, speed: 1.2x] markup."""
    segments = []
    voice, speed, gain = base_voice, base_speed, 1.0
    pos = 0
    for m in TAG_RE.finditer(text):
        chunk = text[pos:m.start()].strip()
        if chunk:
            segments.append(("text", chunk, voice, speed, gain))
        raw_tag = m.group(1).strip()
        tag = raw_tag.lower()
        if tag.startswith("end:voice") or tag == "end":
            voice, speed, gain = base_voice, base_speed, 1.0
        elif tag.startswith("voice:") or "speed:" in tag:
            vm = re.search(r"voice:\s*([a-z0-9_]+)", tag)
            sm = re.search(r"speed:\s*([\d.]+)", tag)
            if vm: voice = vm.group(1)
            if sm: speed = min(2.0, max(0.5, float(sm.group(1))))
        elif tag.startswith(("pause", "break")):
            nums = re.findall(r"[\d.]+", tag)
            sec = float(nums[0]) if nums else 0.5
            segments.append(("pause", min(max(sec, 0.1), 10.0), voice, speed, gain))
        elif tag in ("sigh", "gasp"):
            segments.append(("pause", 0.35, voice, speed, gain))
        elif tag in ("excited", "happy", "cheerful", "fast", "laugh", "chuckle", "giggle"):
            speed, gain = min(2.0, base_speed * 1.12), 1.06
        elif tag in ("sad", "melancholy", "calm", "serene", "slow"):
            speed, gain = max(0.5, base_speed * 0.90), 0.95
        elif tag in ("whisper", "soft", "intimate"):
            speed, gain = max(0.5, base_speed * 0.94), 0.65
        elif tag in ("angry", "intense", "dramatic", "serious"):
            speed, gain = min(2.0, base_speed * 1.08), 1.15
        elif tag in ("sarcastic", "playful", "humorous"):
            speed, gain = max(0.5, base_speed * 0.96), 1.02
        elif tag in ("normal", "reset"):
            voice, speed, gain = base_voice, base_speed, 1.0
        pos = m.end()
    tail = text[pos:].strip()
    if tail:
        segments.append(("text", tail, voice, speed, gain))
    return segments or [("text", text, base_voice, base_speed, 1.0)]

def chunks(text, limit=300):
    out, cur = [], ""
    out, cur = [], ""
    for part in re.split(r"(?<=[.!?;:])\s+|\n+", text.strip()):
        for word in part.split():
            if len(cur) + len(word) >= limit:
                out.append(cur); cur = ""
            cur = f"{cur} {word}".strip()
        if cur:
            out.append(cur); cur = ""
    return out

def download(job):
    for n, name in enumerate(FILES):
        target = home() / "models" / name
        if target.exists():
            continue
        part = target.with_suffix(".part")
        try:
            with urllib.request.urlopen(BASE + name, timeout=60) as r, open(part, "wb") as f:
                total, got = int(r.headers.get("Content-Length", 0)), 0
                while block := r.read(1 << 18):
                    f.write(block); got += len(block)
                    job.step((n + got / max(total, got)) * 50)
        except OSError as e:
            raise OparsenError(f"Download failed. Check your connection and try again. ({e})")
        if total and got != total:
            raise OparsenError("Download was incomplete. Try again.")
        part.replace(target)

class Kokoro:
    model = None
    def load(self, job):
        if self.model is None:
            download(job)
            import onnxruntime as ort
            from kokoro_onnx import Kokoro as K
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = max(1, (os.cpu_count() or 2) // 2)
            model, voices = (str(home() / "models" / f) for f in FILES)
            session = ort.InferenceSession(model, opts, providers=["CPUExecutionProvider"])
            self.model = K.from_session(session, voices)
        return self.model
    def voices(self, job):
        return [v for v in self.load(job).get_voices() if v[0] in LANGS]
    def generate(self, job, text, voice, speed):
        segments = parse_markup(text, speed, voice)
        if not any(k == "text" and c.strip() for k, c, _, _, _ in segments):
            raise OparsenError("Type some text first.")
        model, sr = self.load(job), 24000
        tasks = []
        for kind, content, seg_voice, seg_speed, gain in segments:
            if kind == "pause":
                tasks.append(("pause", content, seg_voice, seg_speed, gain))
            else:
                for part in chunks(content):
                    tasks.append(("text", part, seg_voice, seg_speed, gain))

        results = [None] * len(tasks)
        total = max(1, len(tasks))
        done_count = 0

        def run_one(idx, t):
            kind, content, sv, ss, gain = t
            if kind == "pause":
                return idx, np.zeros(int(sr * content), np.float32), sr
            if job and job.stop.is_set():
                return idx, np.zeros(0, np.float32), sr
            audio, out_sr = model.create(content, voice=sv, speed=ss, lang=LANGS.get(sv[0], "en-us"))
            return idx, np.concatenate([audio.astype(np.float32) * gain, np.zeros(out_sr // 6, np.float32)]), out_sr

        workers = min(4, max(1, os.cpu_count() or 2), len(tasks))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(run_one, i, t) for i, t in enumerate(tasks)]
            for fut in concurrent.futures.as_completed(futs):
                idx, arr, out_sr = fut.result()
                results[idx] = arr
                sr = out_sr
                done_count += 1
                if job:
                    job.step(done_count / total * 100)

        out = [r for r in results if r is not None and len(r)]
        if not out:
            return np.zeros(0, np.float32), sr
        if len(out) > 1 and out[-1].size == sr // 6:
            out = out[:-1]
        return np.concatenate(out), sr

class Cloner:
    """Optional second engine. Needs the KokoClone folder and its requirements (source runs only)."""
    model = None
    def clone(self, job, text, lang, reference, folder):
        if getattr(sys, "frozen", False):
            raise OparsenError("Cloning is not included in the .exe yet. Run Oparsen from source.")
        if not (Path(folder) / "core" / "cloner.py").exists():
            raise OparsenError("Choose the KokoClone folder (the one that contains 'core').")
        if not text.strip():
            raise OparsenError("Type some text first.")
        job.step(10)
        if self.model is None:
            sys.path.insert(0, str(folder))
            try:
                from core.cloner import KokoClone
            except ImportError as e:
                raise OparsenError(f"KokoClone requirements are missing: {e}")
            self.model = KokoClone()
        job.step(40)
        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / "clone.wav")
            self.model.generate(text=text, lang=lang, reference_audio=reference, output_path=out)
            audio, sr = sf.read(out, dtype="float32", always_2d=True)
        job.step(100)
        return audio.mean(axis=1), sr
