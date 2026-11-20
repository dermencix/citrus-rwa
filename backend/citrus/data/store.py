"""Raw file cache: `data/raw/<source>/<name>[.gz]` plus an append-only `manifest.jsonl` per source
recording when and from where each file was fetched, its sha256, and days the source had no file.
Bulky sources are stored gzip-compressed; callers use the logical name and `read()`."""

import gzip
import hashlib
import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class RawStore:
    root: Path  # .../data/raw

    def dir(self, source: str) -> Path:
        return self.root / source

    def path(self, source: str, name: str) -> Path:
        return self.dir(source) / name

    def has(self, source: str, name: str) -> bool:
        p = self.path(source, name)
        return p.is_file() or p.with_name(p.name + ".gz").is_file()

    def load(self, source: str, name: str) -> bytes | None:
        """The cached content under its logical name, or None if it is not cached."""
        p = self.path(source, name)
        for stored in (p, p.with_name(p.name + ".gz")):
            if stored.is_file():
                return self.read(stored)
        return None

    @staticmethod
    def logical_name(stored: Path) -> str:
        return stored.name.removesuffix(".gz")

    @staticmethod
    def read(stored: Path) -> bytes:
        data = stored.read_bytes()
        return gzip.decompress(data) if stored.suffix == ".gz" else data

    def write(self, source: str, name: str, data: bytes, *, compress: bool = False, **meta: Any) -> Path:
        """Atomically writes the file (as `<name>.gz` if `compress`) and records it in the manifest.
        The manifest sha256 is of the uncompressed content."""
        target = self.path(source, name + ".gz" if compress else name)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")
        tmp.write_bytes(gzip.compress(data, mtime=0) if compress else data)
        os.replace(tmp, target)
        self._log(
            source, {"name": name, "status": "saved", "sha256": sha256(data), "bytes": len(data), **meta}
        )
        return target

    def mark_missing(self, source: str, name: str, **meta: Any) -> None:
        """The source had nothing for this key (e.g. no bulletin that day)."""
        self._log(source, {"name": name, "status": "missing", **meta})

    def manifest(self, source: str) -> Iterator[dict[str, Any]]:
        path = self.dir(source) / "manifest.jsonl"
        if not path.is_file():
            return
        with path.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)

    def missing(self, source: str) -> dict[str, str]:
        """name -> fetched_at of the latest "missing" entry, for names that were never saved since."""
        state: dict[str, dict[str, Any]] = {}
        for entry in self.manifest(source):
            state[entry["name"]] = entry
        return {n: e["fetched_at"] for n, e in state.items() if e["status"] == "missing"}

    def files(self, source: str, pattern: str = "*") -> list[Path]:
        d = self.dir(source)
        if not d.is_dir():
            return []
        found = set(d.glob(pattern)) | set(d.glob(pattern + ".gz"))
        return sorted(p for p in found if p.is_file() and p.name != "manifest.jsonl")

    def _log(self, source: str, entry: dict[str, Any]) -> None:
        d = self.dir(source)
        d.mkdir(parents=True, exist_ok=True)
        entry = {"fetched_at": datetime.now(UTC).isoformat(timespec="seconds"), **entry}
        with (d / "manifest.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
