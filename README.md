# Oparsen

**Free, open-source text to speech that runs on your own PC.**
Built with Kokoro TTS, Python and PyQt6.

> Early release. Not yet tested on Windows.

## Features
- Text to speech with selectable voices and speed
- Waveform editing: delete, trim, fade, pause, normalize, undo and redo
- Export to MP3, WAV, FLAC, OGG and M4A with loudness normalization
- History stored locally in SQLite
- Offline speech generation after a one-time model download (about 120 MB)
- Experimental voice cloning with KokoClone (source only)

## Install
Requires Python 3.12 and Git.

```
git clone https://github.com/ExcelenceCodes/oparsen.git
cd oparsen
py -3.12 -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

## Use
1. Type or paste your text.
2. Click **Load voices** and pick one.
3. Click **Generate** (Ctrl+Enter).
4. Drag the highlighted region to edit part of the audio.
5. Click **Export** (Ctrl+E).

Your files are in `Documents/Oparsen`.

## Voice cloning (optional)
Clone [KokoClone](https://github.com/Ashish-Patnaik/kokoclone), run
`pip install -r kokoclone/requirements.txt`, then click **Clone voice**
and select that folder.

Only clone a voice with the speaker's permission.

## Build
```
pyinstaller --noconfirm oparsen.spec
```
Then compile `installer.iss` with Inno Setup.

## Contributing
Bug reports and pull requests are welcome. Run the tests first:

```
python -m unittest discover -s tests
```

## License
[GPL-3.0](LICENSE). See [third-party licenses](THIRD_PARTY_LICENSES.md).
