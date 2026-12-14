from pathlib import Path
from PyInstaller.utils.hooks import collect_all

datas, binaries, hidden = [("oparsen/assets", "oparsen/assets")], [], []
models_dir = Path.home() / "Documents" / "Oparsen" / "models"
if models_dir.exists():
    datas.append((str(models_dir), "models"))

for pkg in ("onnxruntime", "kokoro_onnx", "espeakng_loader", "phonemizer", "language_tags",
            "soundfile", "_soundfile_data", "sounddevice", "_sounddevice_data",
            "imageio_ffmpeg", "qtawesome"):
    d, b, h = collect_all(pkg); datas += d; binaries += b; hidden += h

a = Analysis(["run.py"], datas=datas, binaries=binaries, hiddenimports=hidden, excludes=["torch"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Oparsen",
          icon="oparsen/assets/icon.ico", console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="Oparsen", upx=False)
