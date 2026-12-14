import logging, threading
from PyQt6.QtCore import QObject, QRunnable, pyqtSignal
from .core import OparsenError

class Cancelled(Exception):
    pass

class Signals(QObject):
    progress = pyqtSignal(int)
    done = pyqtSignal(object)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

class Job(QRunnable):
    """Runs fn(job) off the UI thread. fn calls job.step() between chunks."""
    def __init__(self, fn):
        super().__init__()
        self.setAutoDelete(False)
        self.fn, self.signals, self.stop = fn, Signals(), threading.Event()
    def step(self, percent):
        if self.stop.is_set():
            raise Cancelled
        self.signals.progress.emit(int(percent))
    def run(self):
        try:
            self.signals.done.emit(self.fn(self))
        except Cancelled:
            pass
        except OparsenError as e:
            self.signals.failed.emit(str(e))
        except Exception as e:
            logging.exception("Job failed")
            self.signals.failed.emit(f"Something went wrong: {e}\nDetails are in the log file.")
        finally:
            self.signals.finished.emit()
