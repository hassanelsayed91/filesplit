"""FileSplit core engine.

Split big files into parts and merge them back, safely:
  * split by size, by number of parts or by line count
  * writes a manifest with SHA-256 hashes so a merge can be verified
  * never overwrites an existing file
  * writes a journal so created parts can be removed again
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator

APP_NAME = "FileSplit"
VERSION = "1.0.0"
JOURNAL_VERSION = 1
MANIFEST_VERSION = 1
PROJECT_URL = "https://github.com/hassanelsayed91/filesplit"

SIZE_UNITS = {
    "": 1, "b": 1,
    "k": 1024, "kb": 1024,
    "m": 1024 ** 2, "mb": 1024 ** 2,
    "g": 1024 ** 3, "gb": 1024 ** 3,
    "t": 1024 ** 4, "tb": 1024 ** 4,
}

DEFAULT_PART_SIZE = 100 * 1024 * 1024   # 100 MiB
MANIFEST_SUFFIX = ".split.json"


# --------------------------------------------------------------------------- #
# paths
# --------------------------------------------------------------------------- #
def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_NAME


def journal_dir() -> Path:
    return data_dir() / "journal"


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def human_size(num_bytes: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num_bytes) < 1024 or unit == "TB":
            return f"{num_bytes:.0f} {unit}" if unit == "B" else f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024
    return f"{num_bytes:.1f} TB"


def parse_size(text: str | int) -> int:
    """'500mb' / '2 GB' / '1024' -> bytes."""
    if isinstance(text, int):
        return text
    raw = str(text).strip().lower().replace("_", "").replace(" ", "")
    number = "".join(ch for ch in raw if ch.isdigit() or ch == ".")
    unit = "".join(ch for ch in raw if ch.isalpha())
    if not number:
        raise ValueError(f"invalid size: {text}")
    if unit not in SIZE_UNITS:
        raise ValueError(f"unknown unit in {text!r} (use B, KB, MB, GB or TB)")
    return int(float(number) * SIZE_UNITS[unit])


def sha256_of(path: Path, chunk: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _norm(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def unique_path(path: Path, taken: set[str] | None = None) -> Path:
    """Return ``path`` or ``name (n).ext`` so nothing is ever overwritten."""
    taken = taken if taken is not None else set()
    if not path.exists() and _norm(path) not in taken:
        return path
    stem, suffix = path.stem, path.suffix
    index = 1
    while True:
        candidate = path.with_name(f"{stem} ({index}){suffix}")
        if not candidate.exists() and _norm(candidate) not in taken:
            return candidate
        index += 1


# --------------------------------------------------------------------------- #
# plans
# --------------------------------------------------------------------------- #
@dataclass
class Part:
    path: Path
    index: int
    size: int = 0
    sha256: str = ""
    status: str = "planned"   # planned | created | skipped | error
    error: str = ""

    def to_dict(self) -> dict:
        return {
            "path": str(self.path), "index": self.index, "size": self.size,
            "sha256": self.sha256, "status": self.status, "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Part":
        return cls(
            path=Path(data["path"]), index=int(data.get("index", 0)),
            size=int(data.get("size") or 0), sha256=data.get("sha256", ""),
            status=data.get("status", "planned"), error=data.get("error", ""),
        )


@dataclass
class SplitPlan:
    source: Path
    out_dir: Path
    mode: str                       # size | parts | lines
    parts: list[Part] = field(default_factory=list)
    manifest: Path | None = None
    source_size: int = 0
    source_sha256: str = ""
    unit_size: int = 0              # bytes per part (size mode) or lines per part

    @property
    def total_size(self) -> int:
        return sum(part.size for part in self.parts)

    def to_dict(self) -> dict:
        return {
            "source": str(self.source), "out_dir": str(self.out_dir),
            "mode": self.mode, "parts": [p.to_dict() for p in self.parts],
            "manifest": str(self.manifest) if self.manifest else "",
            "source_size": self.source_size, "source_sha256": self.source_sha256,
            "unit_size": self.unit_size,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SplitPlan":
        plan = cls(
            source=Path(data["source"]), out_dir=Path(data["out_dir"]),
            mode=data.get("mode", "size"),
            manifest=Path(data["manifest"]) if data.get("manifest") else None,
            source_size=int(data.get("source_size") or 0),
            source_sha256=data.get("source_sha256", ""),
            unit_size=int(data.get("unit_size") or 0),
        )
        plan.parts = [Part.from_dict(item) for item in data.get("parts", [])]
        return plan


@dataclass
class MergePlan:
    parts: list[Path]
    out_path: Path
    manifest: Path | None = None
    expected_size: int = 0
    expected_sha256: str = ""
    status: str = "planned"
    error: str = ""

    def to_dict(self) -> dict:
        return {
            "parts": [str(p) for p in self.parts], "out_path": str(self.out_path),
            "manifest": str(self.manifest) if self.manifest else "",
            "expected_size": self.expected_size, "expected_sha256": self.expected_sha256,
            "status": self.status, "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "MergePlan":
        plan = cls(
            parts=[Path(p) for p in data.get("parts", [])],
            out_path=Path(data["out_path"]),
            manifest=Path(data["manifest"]) if data.get("manifest") else None,
            expected_size=int(data.get("expected_size") or 0),
            expected_sha256=data.get("expected_sha256", ""),
            status=data.get("status", "planned"),
            error=data.get("error", ""),
        )
        return plan


# --------------------------------------------------------------------------- #
# planning a split
# --------------------------------------------------------------------------- #
def _part_name(source: Path, index: int, total: int) -> str:
    digits = max(3, len(str(total)))
    return f"{source.name}.{index:0{digits}d}"


def plan_split(
    source: str | os.PathLike,
    out_dir: str | os.PathLike | None = None,
    mode: str = "size",
    size: str | int | None = None,
    parts: int | None = None,
    lines: int | None = None,
) -> SplitPlan:
    """Work out where every part would go. Touches nothing on disk."""
    src = Path(source).expanduser()
    if not src.is_file():
        raise FileNotFoundError(f"no such file: {src}")
    if mode not in ("size", "parts", "lines"):
        raise ValueError(f"unknown mode: {mode}")

    target_dir = Path(out_dir).expanduser() if out_dir else src.parent
    total_size = src.stat().st_size

    unit_size = 0
    count = 0
    if mode == "size":
        unit_size = parse_size(size) if size is not None else DEFAULT_PART_SIZE
        if unit_size <= 0:
            raise ValueError("part size must be bigger than zero")
        count = max(1, -(-total_size // unit_size))
    elif mode == "parts":
        count = int(parts or 0)
        if count <= 0:
            raise ValueError("--parts must be at least 1")
        unit_size = max(1, -(-total_size // count))
    else:
        unit_size = int(lines or 0)
        if unit_size <= 0:
            raise ValueError("--lines must be at least 1")
        count = 0  # unknown until the file is read

    plan = SplitPlan(source=src, out_dir=target_dir, mode=mode, unit_size=unit_size)
    plan.source_size = total_size

    if mode != "lines":
        remaining = total_size
        for index in range(1, count + 1):
            chunk = min(unit_size, remaining) if mode == "size" else unit_size
            if mode == "parts":
                # balance the last parts
                left = count - index + 1
                chunk = -(-remaining // left)
            remaining -= chunk
            name = _part_name(src, index, count)
            plan.parts.append(Part(path=target_dir / name, index=index, size=chunk))

    plan.manifest = target_dir / f"{src.name}{MANIFEST_SUFFIX}"
    return plan


def plan_merge(
    parts: Iterable[str | os.PathLike],
    out_path: str | os.PathLike | None = None,
    manifest: str | os.PathLike | None = None,
) -> MergePlan:
    """Work out what merging would produce. Touches nothing on disk."""
    part_list = [Path(p).expanduser() for p in parts]
    if not part_list:
        raise ValueError("no parts given")
    for part in part_list:
        if not part.is_file():
            raise FileNotFoundError(f"no such part: {part}")

    manifest_path = Path(manifest).expanduser() if manifest else None
    if manifest_path is None:
        for candidate in part_list:
            if candidate.name.endswith(MANIFEST_SUFFIX):
                manifest_path = candidate
                break
    data = {}
    if manifest_path and manifest_path.is_file():
        data = json.loads(manifest_path.read_text(encoding="utf-8"))

    manifest_parts = [Path(item["path"]) for item in data.get("parts", [])]
    if manifest_parts:
        part_list = manifest_parts

    source_info = data.get("source", {})
    if out_path:
        target = Path(out_path).expanduser()
    elif source_info.get("name"):
        target = part_list[0].parent / str(source_info["name"])
    else:
        # rebuild the original name from the first part: "movie.mp4.001" -> "movie.mp4"
        first = part_list[0].name
        stem = first.split(".")[0] if "." in first else first
        suffix = ""
        pieces = first.split(".")
        if len(pieces) >= 3 and pieces[-1].isdigit():
            suffix = "." + pieces[-2]
        target = part_list[0].parent / f"{stem}{suffix}"

    return MergePlan(
        parts=part_list,
        out_path=target,
        manifest=manifest_path,
        expected_size=int(source_info.get("size") or 0),
        expected_sha256=str(source_info.get("sha256") or ""),
    )


# --------------------------------------------------------------------------- #
# executing a split
# --------------------------------------------------------------------------- #
def execute_split(plan: SplitPlan, dry_run: bool = False, record: bool = True):
    summary: Counter = Counter()
    if dry_run:
        for part in plan.parts:
            summary[part.status] += 1
        return summary, None

    plan.out_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []

    if plan.mode == "lines":
        _split_by_lines(plan, summary, created)
    else:
        _split_by_size(plan, summary, created)

    if summary.get("created", 0) == 0:
        return summary, None

    # manifest with hashes
    try:
        plan.source_sha256 = sha256_of(plan.source)
        manifest = {
            "app": APP_NAME,
            "version": VERSION,
            "manifest_version": MANIFEST_VERSION,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "source": {
                "path": str(plan.source),
                "name": plan.source.name,
                "size": plan.source_size,
                "sha256": plan.source_sha256,
            },
            "mode": plan.mode,
            "parts": [
                {"path": str(p.path), "name": p.path.name, "index": p.index,
                 "size": p.size, "sha256": p.sha256}
                for p in plan.parts if p.status == "created"
            ],
        }
        if plan.manifest:
            plan.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False),
                                     encoding="utf-8")
            created.append(plan.manifest)
    except OSError as exc:
        summary["error"] += 1

    journal = None
    if record:
        journal = _write_journal(plan, created)
    return summary, journal


def _split_by_size(plan: SplitPlan, summary: Counter, created: list[Path]) -> None:
    digest = hashlib.sha256()
    try:
        handle = plan.source.open("rb")
    except OSError as exc:
        summary["error"] += 1
        for part in plan.parts:
            part.status = "error"
            part.error = str(exc)
        return

    with handle:
        for part in plan.parts:
            target = unique_path(part.path)
            if target != part.path:
                part.error = "a file with that name already exists, using a new name"
            try:
                written = 0
                part_digest = hashlib.sha256()
                with target.open("wb") as out:
                    while written < part.size:
                        block = handle.read(min(1024 * 1024, part.size - written))
                        if not block:
                            break
                        out.write(block)
                        part_digest.update(block)
                        digest.update(block)
                        written += len(block)
                part.path = target
                part.size = written
                part.sha256 = part_digest.hexdigest()
                part.status = "created"
                created.append(target)
                summary["created"] += 1
            except OSError as exc:
                part.status = "error"
                part.error = f"{type(exc).__name__}: {exc}"
                summary["error"] += 1


def _split_by_lines(plan: SplitPlan, summary: Counter, created: list[Path]) -> None:
    try:
        handle = plan.source.open("r", encoding="utf-8", errors="replace", newline="")
    except OSError as exc:
        summary["error"] += 1
        return

    index = 0
    lines_in_part = 0
    out = None
    digest = hashlib.sha256()
    part_digest = hashlib.sha256()
    written = 0

    def open_next() -> Part:
        nonlocal index, lines_in_part, out, part_digest, written
        index += 1
        name = _part_name(plan.source, index, index)
        target = unique_path(plan.out_dir / name)
        part = Part(path=target, index=index)
        plan.parts.append(part)
        out = target.open("wb")
        part_digest = hashlib.sha256()
        lines_in_part = 0
        written = 0
        return part

    current = open_next()
    try:
        for line in handle:
            data = line.encode("utf-8", errors="replace")
            out.write(data)
            part_digest.update(data)
            digest.update(data)
            written += len(data)
            lines_in_part += 1
            if lines_in_part >= plan.unit_size:
                out.close()
                current.size = written
                current.sha256 = part_digest.hexdigest()
                current.status = "created"
                created.append(current.path)
                summary["created"] += 1
                current = open_next()
        out.close()
        if written:
            current.size = written
            current.sha256 = part_digest.hexdigest()
            current.status = "created"
            created.append(current.path)
            summary["created"] += 1
        else:
            # empty trailing part -> remove the file we just opened
            try:
                current.path.unlink()
            except OSError:
                pass
            plan.parts.pop()
    except OSError as exc:
        try:
            out.close()
        except Exception:  # noqa: BLE001
            pass
        current.status = "error"
        current.error = f"{type(exc).__name__}: {exc}"
        summary["error"] += 1


# --------------------------------------------------------------------------- #
# executing a merge
# --------------------------------------------------------------------------- #
def execute_merge(plan: MergePlan, dry_run: bool = False, record: bool = True):
    summary: Counter = Counter()
    if dry_run:
        summary["planned"] += 1
        return summary, None

    plan.out_path.parent.mkdir(parents=True, exist_ok=True)
    target = unique_path(plan.out_path)
    if target != plan.out_path:
        plan.error = "a file with that name already exists, using a new name"

    digest = hashlib.sha256()
    written = 0
    try:
        with target.open("wb") as out:
            for part in plan.parts:
                with part.open("rb") as handle:
                    while True:
                        block = handle.read(1024 * 1024)
                        if not block:
                            break
                        out.write(block)
                        digest.update(block)
                        written += len(block)
        plan.status = "created"
        summary["created"] += 1
    except OSError as exc:
        plan.status = "error"
        plan.error = f"{type(exc).__name__}: {exc}"
        summary["error"] += 1
        try:
            target.unlink()
        except OSError:
            pass
        return summary, None

    plan.expected_size = written
    actual = digest.hexdigest()
    if plan.expected_sha256:
        plan.expected_sha256 = plan.expected_sha256
        if actual != plan.expected_sha256:
            plan.error = "hash mismatch: the merged file does not match the original"
            plan.status = "mismatch"
            summary["mismatch"] += 1
        else:
            summary["verified"] += 1
    journal = None
    if record:
        journal = _write_merge_journal(plan)
    return summary, journal


# --------------------------------------------------------------------------- #
# verification
# --------------------------------------------------------------------------- #
def verify_manifest(manifest: str | os.PathLike) -> tuple[bool, list[str]]:
    """Check every part against the manifest. Returns (ok, problems)."""
    path = Path(manifest).expanduser()
    if not path.is_file():
        return False, [f"no manifest at {path}"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, [f"broken manifest: {exc}"]

    problems: list[str] = []
    for item in data.get("parts", []):
        part = Path(item.get("path") or (path.parent / str(item.get("name", ""))))
        if not part.is_file():
            problems.append(f"missing part: {part.name}")
            continue
        expected = item.get("sha256", "")
        if expected:
            actual = sha256_of(part)
            if actual != expected:
                problems.append(f"hash mismatch: {part.name}")
    return (not problems), problems


# --------------------------------------------------------------------------- #
# journals
# --------------------------------------------------------------------------- #
def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _write_journal(plan: SplitPlan, created: list[Path]) -> Path:
    journal_dir().mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    journal = journal_dir() / f"journal-{stamp}-{os.getpid()}.json"
    payload = {
        "app": APP_NAME, "version": VERSION, "journal_version": JOURNAL_VERSION,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "action": "split", "plan": plan.to_dict(),
        "created_files": [str(p) for p in created],
    }
    _write_json(journal, payload)
    return journal


def _write_merge_journal(plan: MergePlan) -> Path:
    journal_dir().mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    journal = journal_dir() / f"journal-{stamp}-{os.getpid()}.json"
    payload = {
        "app": APP_NAME, "version": VERSION, "journal_version": JOURNAL_VERSION,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "action": "merge", "plan": plan.to_dict(),
        "created_files": [str(plan.out_path)],
    }
    _write_json(journal, payload)
    return journal


def latest_journal() -> Path | None:
    folder = journal_dir()
    if not folder.is_dir():
        return None
    journals = sorted(folder.glob("journal-*.json"), key=lambda p: p.stat().st_mtime)
    return journals[-1] if journals else None


def list_journals() -> list[Path]:
    folder = journal_dir()
    if not folder.is_dir():
        return []
    return sorted(folder.glob("journal-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)


def undo(journal: str | os.PathLike | None = None, dry_run: bool = False):
    """Remove the files a run created (parts, manifest or merged file)."""
    path = Path(journal) if journal else latest_journal()
    if not path or not path.exists():
        return Counter({"missing": 1}), None
    data = json.loads(path.read_text(encoding="utf-8"))
    summary: Counter = Counter()
    removed: list[str] = []
    for item in data.get("created_files", []):
        target = Path(item)
        if not target.exists():
            summary["missing"] += 1
            continue
        if not dry_run:
            try:
                target.unlink()
            except OSError as exc:
                summary["error"] += 1
                print(f"[{APP_NAME}] could not remove {target}: {exc}", file=sys.stderr)
                continue
        removed.append(str(target))
        summary["removed"] += 1
    if not dry_run:
        data["undone_at"] = datetime.now().isoformat(timespec="seconds")
        data["removed_files"] = removed
        _write_json(path, data)
    return summary, path


# --------------------------------------------------------------------------- #
# helpers for the CLI/GUI
# --------------------------------------------------------------------------- #
def find_manifest(folder: str | os.PathLike) -> Path | None:
    directory = Path(folder).expanduser()
    if not directory.is_dir():
        return None
    manifests = sorted(directory.glob(f"*{MANIFEST_SUFFIX}"))
    return manifests[0] if manifests else None


def find_parts(folder: str | os.PathLike) -> list[Path]:
    directory = Path(folder).expanduser()
    if not directory.is_dir():
        return []
    parts: list[Path] = []
    for item in sorted(directory.iterdir()):
        if not item.is_file() or item.name.endswith(MANIFEST_SUFFIX):
            continue
        pieces = item.name.split(".")
        if len(pieces) >= 2 and pieces[-1].isdigit():
            parts.append(item)
    return parts


def summarize(parts: Iterable[Part]) -> dict:
    counts: Counter = Counter()
    sizes: Counter = Counter()
    for part in parts:
        counts[part.status] += 1
        sizes[part.status] += part.size
    return {
        "counts": dict(counts),
        "bytes": dict(sizes),
        "total": sum(sizes.values()),
    }
