import subprocess
import numpy as np
import soundfile as sf
from .core import OparsenError

def cut(x, a, b):      return np.concatenate([x[:a], x[b:]])
def trim(x, a, b):     return x[a:b].copy()
def silence(x, at, n): return np.concatenate([x[:at], np.zeros(n, np.float32), x[at:]])

def fade(x, a, b, out=False):
    y = x.copy()
    ramp = np.linspace(0, 1, b - a, dtype=np.float32)
    y[a:b] *= ramp[::-1] if out else ramp
    return y

def normalize(x, peak=0.95):
    top = np.abs(x).max(initial=0)
    return x * (peak / top) if top else x

def loudness(x, sr, lufs=-16.0):
    import pyloudnorm as pyln
    if len(x) < sr // 2:
        return x
    level = pyln.Meter(sr).integrated_loudness(x)
    if not np.isfinite(level):
        return x
    y = x * 10 ** ((lufs - level) / 20)
    peak = np.abs(y).max()
    return (y * min(1.0, 0.99 / peak)).astype(np.float32)

def export(path, x, sr, lufs=None, title=""):
    """Write wav/flac/ogg/mp3/m4a. ffmpeg does the encoding for the last two."""
    if not len(x):
        raise OparsenError("There is no audio to export.")
    if lufs is not None:
        x = loudness(x, sr, lufs)
    ext = str(path).rsplit(".", 1)[-1].lower()
    if ext in ("wav", "flac", "ogg"):
        with sf.SoundFile(str(path), "w", sr, 1) as f:
            f.title = title
            for i in range(0, len(x), sr):
                f.write(x[i:i + sr])
        return path
    if ext not in ("mp3", "m4a"):
        raise OparsenError(f"Unsupported format: {ext}")
    import imageio_ffmpeg
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "f32le",
           "-ar", str(sr), "-ac", "1", "-i", "pipe:0", "-b:a", "192k",
           "-metadata", f"title={title}", str(path)]
    run = subprocess.run(cmd, input=x.astype("<f4").tobytes(), capture_output=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if run.returncode:
        raise OparsenError("Export failed: " + run.stderr.decode(errors="replace")[-300:])
    return path
