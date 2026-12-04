r"""Files on disk: staging (checked, waiting for Send), the pipeline folder and archive\.

    staging\<check_id>.<ext>          the checked file        (deleted after send, or after 1 hour)
    staging\<check_id>.json           its check result + who/when
    input_data\<source>.xlsx          the file the pipeline reads
    input_data\archive\<ts>_<source>.xlsx         previous version, moved away on Send

A REFUSED file is not kept: its check result is stored in UPLOAD_LOG (STATUS=REFUSED, RESULT_JSON).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

CHECK_ID = re.compile(r"^[0-9a-f]{32}$")
SAFE_EXT = re.compile(r"^\.[a-z0-9]{1,10}$")
CHUNK = 1024 * 1024

# one Send at a time, so two people sending at once cannot mix up archive/replace
send_lock = threading.Lock()


class TooBig(Exception):
    pass


def timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def unique_path(folder: Path, name: str) -> Path:
    path = folder / name
    n = 2
    while path.exists() or Path(str(path) + ".json").exists():
        stem, ext = os.path.splitext(name)
        path = folder / f"{stem}_{n}{ext}"
        n += 1
    return path


def extension_of(file_name: str) -> str:
    ext = os.path.splitext(file_name)[1].lower()
    return ext if SAFE_EXT.match(ext) else ".bin"


class Staging:
    def __init__(self, settings):
        self.settings = settings

    @property
    def dir(self) -> Path:
        return Path(self.settings.staging_dir)

    def new_check(self, fileobj, file_name: str) -> tuple[str, Path, int]:
        """Stream the upload into staging\\<check_id>.<ext>; raises TooBig over the size limit."""
        self.dir.mkdir(parents=True, exist_ok=True)
        check_id = uuid.uuid4().hex
        path = self.dir / f"{check_id}{extension_of(file_name)}"
        size = 0
        try:
            with open(path, "wb") as out:
                while chunk := fileobj.read(CHUNK):
                    size += len(chunk)
                    if size > self.settings.max_upload_bytes:
                        raise TooBig()
                    out.write(chunk)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return check_id, path, size

    def meta_path(self, check_id: str) -> Path:
        return self.dir / f"{check_id}.json"

    def save_meta(self, check_id: str, meta: dict) -> None:
        self.meta_path(check_id).write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    def load_meta(self, check_id: str) -> dict | None:
        """The check's metadata, or None if unknown or older than the time limit (then it is removed)."""
        if not CHECK_ID.match(check_id or ""):
            return None
        path = self.meta_path(check_id)
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if time.time() - meta.get("created_at", 0) >= self.settings.check_ttl_seconds:
            self.delete(check_id)
            return None
        return meta

    def file_path(self, meta: dict) -> Path:
        return self.dir / f"{meta['check_id']}{meta['ext']}"

    def delete(self, check_id: str) -> None:
        for p in self.dir.glob(f"{check_id}.*"):
            p.unlink(missing_ok=True)

    def cleanup(self) -> int:
        """Remove staging files older than the time limit. Returns how many files were removed."""
        if not self.dir.exists():
            return 0
        limit = time.time() - self.settings.check_ttl_seconds
        removed = 0
        for p in self.dir.iterdir():
            if p.is_file() and p.name != ".gitkeep" and p.stat().st_mtime < limit:
                try:
                    p.unlink()
                    removed += 1
                except OSError:
                    pass
        return removed


def plan_send(settings, source_id: str) -> tuple[Path, str | None]:
    """Where the file goes and the archive name the current file will get (None if there is none)."""
    target = Path(settings.input_dir) / f"{source_id}.xlsx"
    archived_as = None
    if target.exists():
        archived_as = unique_path(Path(settings.archive_dir), f"{timestamp()}_{source_id}.xlsx").name
    return target, archived_as


def do_send(settings, staged: Path, target: Path, archived_as: str | None) -> None:
    """Archive the current pipeline file (if any) and put the checked file in its place."""
    target.parent.mkdir(parents=True, exist_ok=True)
    incoming = target.with_name(target.name + ".incoming")
    shutil.copyfile(staged, incoming)           # copy first: the old file stays until the new one is ready
    if archived_as and target.exists():
        archive = Path(settings.archive_dir)
        archive.mkdir(parents=True, exist_ok=True)
        os.replace(target, archive / archived_as)
    os.replace(incoming, target)
