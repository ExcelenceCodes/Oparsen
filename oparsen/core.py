import logging, sqlite3, time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from PyQt6.QtCore import QStandardPaths

class OparsenError(Exception):
    """An error whose message is safe to show to the user."""

def home() -> Path:
    docs = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    root = Path(docs or Path.home() / "Documents") / "Oparsen"
    for name in ("models", "exports", "voices", "logs"):
        (root / name).mkdir(parents=True, exist_ok=True)
    return root

def setup_logging():
    handler = RotatingFileHandler(home() / "logs/oparsen.log", maxBytes=1_000_000,
                                  backupCount=3, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

class Store:
    """Settings and history. Used from the UI thread only."""
    def __init__(self, path=None):
        self.db = sqlite3.connect(path or home() / "oparsen.db")
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);"
            "CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, at REAL, text TEXT, voice TEXT);")
    def get(self, key, default=""):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default
    def set(self, key, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, str(value)))
    def add(self, text, voice):
        with self.db:
            self.db.execute("INSERT INTO history(at,text,voice) VALUES(?,?,?)", (time.time(), text, voice))
    def recent(self, limit=100):
        return self.db.execute("SELECT text,voice FROM history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    def delete_recent(self, offset):
        with self.db:
            self.db.execute("DELETE FROM history WHERE id=(SELECT id FROM history ORDER BY id DESC LIMIT 1 OFFSET ?)", (offset,))
