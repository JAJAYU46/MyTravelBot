"""Persistent render artifacts for playback previews only."""

import errno
import hashlib
import json
import os
import re
import time
from contextlib import contextmanager, suppress
from pathlib import Path

from .core import atomic_json

SHOT_BUDGET = 1024 * 1024 * 1024
PREVIEW_BUDGET = 512 * 1024 * 1024
ARTIFACT = re.compile(r"(?:[0-9a-f]{24}|[0-9a-f]{64})\.(mp4|wav)")


def digest(path, checkpoint):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            checkpoint()
            checksum.update(block)
    return checksum.hexdigest()


@contextmanager
def preview_lock(root, checkpoint):
    """Serialize builds and eviction for a cache, including other app instances."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".preview-render.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            def acquire():
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            def acquire():
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

        while True:
            checkpoint()
            try:
                acquire()
                break
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                time.sleep(.1)
        # Closing the descriptor releases the lock even after cancellation.
        yield


class PreviewCache:
    def __init__(self, root: Path):
        self.shots = root / "preview-shots"
        self.previews = root / "previews"
        self.stats = {"full_cache_hit": False, "reused_shots": 0, "rendered_shots": 0,
                      "reused_ambient": 0, "rendered_ambient": 0}

    @staticmethod
    def receipt(path):
        return path.with_suffix(path.suffix + ".json")

    def valid(self, path, checkpoint):
        receipt = self.receipt(path)
        try:
            expected = json.loads(receipt.read_text(encoding="utf-8"))
            if not isinstance(expected, dict) or not expected.get("size") or expected["size"] != path.stat().st_size:
                return False
            if expected.get("sha256") != digest(path, checkpoint):
                return False
        except (ValueError, OSError):
            return False
        with suppress(OSError):
            os.utime(receipt)
        return True

    def publish(self, scratch, destination, checkpoint):
        size = scratch.stat().st_size
        if not size:
            raise ValueError("FFmpeg produced an empty preview artifact.")
        stamp = {"size": size, "sha256": digest(scratch, checkpoint)}
        checkpoint()
        destination.parent.mkdir(parents=True, exist_ok=True)
        scratch.replace(destination)
        atomic_json(self.receipt(destination), stamp)

    def prune(self, keep=None):
        for directory, budget in ((self.shots, SHOT_BUDGET), (self.previews, PREVIEW_BUDGET)):
            entries = []
            for path in directory.glob("*"):
                if not ARTIFACT.fullmatch(path.name) or not path.is_file():
                    continue
                receipt = self.receipt(path)
                with suppress(OSError):
                    modified = receipt.stat().st_mtime_ns if receipt.is_file() else path.stat().st_mtime_ns
                    entries.append((modified, path.stat().st_size, path))
            used = sum(size for _, size, _ in entries)
            for _, size, path in sorted(entries):
                if used <= budget:
                    break
                if path == keep:
                    continue
                try:
                    path.unlink(missing_ok=True)
                    used -= size
                    self.receipt(path).unlink(missing_ok=True)
                except OSError:
                    # A player may still have this preview open on Windows.
                    continue

