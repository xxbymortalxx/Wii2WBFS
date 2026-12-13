"""Backend conversion engine for converting Wii/GameCube disc images to .wbfs."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
BIN_DIR = BASE_DIR / "bin"
NKIT_EXE = BIN_DIR / "nkit" / "nkit.exe"
NODTOOL_EXE = BIN_DIR / "nodtool.exe"
WIT_EXE = BIN_DIR / "wit" / "bin" / "wit.exe"

FAT32_SPLIT_THRESHOLD = 4 * 1024 * 1024 * 1024 - 32 * 1024  # 4 GiB - 32 KiB

SUPPORTED_COMPOUND_EXTS = (".nkit.iso", ".nkit.gcz")
SUPPORTED_SINGLE_EXTS = {
    ".iso",
    ".rvz",
    ".wia",
    ".gcz",
    ".ciso",
    ".gcm",
    ".wbfs",
    ".tgc",
    ".zip",
    ".7z",
    ".rar",
    ".gz",
}

_INVALID_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_PROGRESS_DOT_RE = re.compile(r"\.(\d{1,2})(?!\d)")
_OUTFILE_RE = re.compile(r"^\s*OutFile\s*:\s*(.+?)\s*$", re.MULTILINE)
_FAILED_RE = re.compile(r"^\s*FAILED\s*:\s*(.+?)\s*$", re.MULTILINE)


@dataclass
class ConversionOptions:
    """Options controlling a single or batch conversion."""

    output_dir: Optional[Path] = None  # None = same folder as source file
    lossless_wbfs: bool = False  # False -> wbfs:n (standard scrubbed), True -> wbfs:y (NKit2 lossless)
    split_fat32: bool = False  # Split > 4 GiB into .wbfs + .wbf1 using wit
    usb_loader_layout: bool = False  # Save as "Title [GAMEID]/GAMEID.wbfs"


@dataclass
class ConversionResult:
    """Outcome of converting one input file."""

    source: Path
    output_files: list[Path]
    engine: str
    message: str


def is_supported_file(path: Path) -> bool:
    """Return True if path has a supported disc image or archive extension."""
    if not path.is_file():
        return False
    lower = path.name.lower()
    if any(lower.endswith(ext) for ext in SUPPORTED_COMPOUND_EXTS):
        return True
    return path.suffix.lower() in SUPPORTED_SINGLE_EXTS


def strip_image_stem(path: Path) -> str:
    """Return filename stem stripping compound extensions like .nkit.iso."""
    name = path.name
    lower = name.lower()
    for ext in SUPPORTED_COMPOUND_EXTS:
        if lower.endswith(ext):
            return name[: -len(ext)]
    return path.stem


def collect_supported_inputs(paths: list[Path]) -> list[Path]:
    """Expand dropped files and folders into a deduplicated list of supported files."""
    collected: list[Path] = []
    seen: set[Path] = set()

    def add_if_valid(file_path: Path) -> None:
        resolved = file_path.resolve()
        if resolved not in seen and is_supported_file(resolved):
            seen.add(resolved)
            collected.append(resolved)

    for p in paths:
        if p.is_file():
            add_if_valid(p)
        elif p.is_dir():
            for root, _, files in os.walk(p):
                for fname in sorted(files):
                    candidate = Path(root) / fname
                    # Avoid re-scanning already-split WBFS files when a folder is dropped
                    if candidate.suffix.lower() == ".wbfs":
                        continue
                    add_if_valid(candidate)
    return collected


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _sanitize_name(name: str) -> str:
    cleaned = _INVALID_WIN_CHARS.sub(" ", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().rstrip(".")
    return cleaned or "WiiGame"


def read_wbfs_disc_info(wbfs_path: Path) -> tuple[Optional[str], Optional[str]]:
    """Read (game_id, title) from a WBFS file's embedded disc header."""
    try:
        with wbfs_path.open("rb") as f:
            hdr = f.read(16)
            if len(hdr) < 16 or hdr[0:4] != b"WBFS":
                return None, None
            hd_sec_sz_s = hdr[8]
            disc_hdr_offset = 1 << hd_sec_sz_s if 9 <= hd_sec_sz_s <= 16 else 512
            f.seek(disc_hdr_offset)
            disc_hdr = f.read(0x60)
            if len(disc_hdr) < 0x60:
                return None, None
            game_id = disc_hdr[0:6].decode("ascii", errors="ignore").strip("\x00 ")
            raw_title = disc_hdr[0x20:0x60].split(b"\x00", 1)[0]
            title = raw_title.decode("utf-8", errors="ignore").strip()
            if len(game_id) == 6 and game_id.isalnum():
                return game_id, (title or game_id)
    except OSError:
        pass
    return None, None


def _unique_target_path(directory: Path, stem: str, ext: str = ".wbfs") -> Path:
    candidate = directory / f"{stem}{ext}"
    if not candidate.exists():
        return candidate
    idx = 1
    while True:
        candidate = directory / f"{stem} ({idx}){ext}"
        if not candidate.exists():
            return candidate
        idx += 1


def _run_streaming(
    cmd: list[str],
    on_progress: Callable[[int], None],
    on_log: Callable[[str], None],
    cancel_check: Callable[[], bool],
    cwd: Optional[Path] = None,
) -> tuple[int, str]:
    """Run a CLI tool, streaming chunked output so inline NKit progress is captured live."""
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=str(cwd) if cwd else None,
        creationflags=_creation_flags(),
    )
    assert proc.stdout is not None

    chunks: list[str] = []
    tail = ""
    last_pct = 0

    try:
        while True:
            if cancel_check():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise InterruptedError("Conversion cancelled by user.")

            raw = os.read(proc.stdout.fileno(), 64)
            if not raw:
                if proc.poll() is not None:
                    break
                continue

            text = raw.decode("utf-8", errors="replace")
            chunks.append(text)
            tail = (tail + text)[-128:]

            # Parse NKit inline progress markers: .1.2.3...10
            for m in _PROGRESS_DOT_RE.finditer(tail):
                step = int(m.group(1))
                if 1 <= step <= 10:
                    pct = min(95, step * 9)
                    if pct > last_pct:
                        last_pct = pct
                        on_progress(pct)

            # Parse nodtool / wit percentage if present (e.g. " 45%")
            for m in re.finditer(r"\b(\d{1,3})%", tail):
                pct_val = int(m.group(1))
                if 0 < pct_val <= 100:
                    mapped = min(95, int(pct_val * 0.95))
                    if mapped > last_pct:
                        last_pct = mapped
                        on_progress(mapped)

            for line in text.replace("\r", "\n").splitlines():
                stripped = line.strip()
                if stripped:
                    on_log(stripped)

        rc = proc.wait()
        return rc, "".join(chunks)
    finally:
        if proc.poll() is None:
            proc.kill()


def _convert_with_nkit(
    src: Path,
    work_dir: Path,
    lossless: bool,
    on_progress: Callable[[int], None],
    on_log: Callable[[str], None],
    cancel_check: Callable[[], bool],
) -> list[Path]:
    if not NKIT_EXE.exists():
        raise FileNotFoundError(f"nkit.exe not found at {NKIT_EXE}")

    fmt = "wbfs:y" if lossless else "wbfs:n"
    temp_dir = work_dir / "nkit_tmp"
    out_dir = work_dir / "nkit_out"
    temp_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        str(NKIT_EXE),
        "convert",
        str(src),
        "--output",
        str(out_dir),
        "--temp",
        str(temp_dir),
        "--format",
        fmt,
        "--verify",
        "n",
        "--no-config",
    ]
    rc, full_out = _run_streaming(cmd, on_progress, on_log, cancel_check, cwd=NKIT_EXE.parent)

    failed_matches = _FAILED_RE.findall(full_out)
    produced: list[Path] = []
    for match in _OUTFILE_RE.findall(full_out):
        p = Path(match.strip())
        if p.exists() and p.is_file() and p.stat().st_size > 0:
            produced.append(p)

    if not produced:
        # Fallback: scan out_dir for .wbfs files
        produced = [p for p in sorted(out_dir.rglob("*.wbfs")) if p.is_file() and p.stat().st_size > 0]

    if rc != 0 or failed_matches or not produced:
        err_detail = failed_matches[0] if failed_matches else f"exit code {rc}"
        raise RuntimeError(f"NKit failed to convert file ({err_detail}).")

    return produced


def _convert_with_nodtool(
    src: Path,
    work_dir: Path,
    on_progress: Callable[[int], None],
    on_log: Callable[[str], None],
    cancel_check: Callable[[], bool],
) -> list[Path]:
    if not NODTOOL_EXE.exists():
        raise FileNotFoundError(f"nodtool.exe not found at {NODTOOL_EXE}")

    out_file = work_dir / f"{strip_image_stem(src)}.wbfs"
    cmd = [str(NODTOOL_EXE), "convert", str(src), str(out_file)]
    rc, _ = _run_streaming(cmd, on_progress, on_log, cancel_check)
    if rc != 0 or not out_file.exists() or out_file.stat().st_size == 0:
        raise RuntimeError(f"nodtool failed with exit code {rc}.")
    return [out_file]


def _split_wbfs_fat32(
    wbfs_file: Path,
    split_work_dir: Path,
    on_log: Callable[[str], None],
    cancel_check: Callable[[], bool],
) -> list[Path]:
    if not WIT_EXE.exists():
        raise FileNotFoundError(f"wit.exe not found at {WIT_EXE}")

    split_work_dir.mkdir(parents=True, exist_ok=True)
    dest_base = split_work_dir / wbfs_file.name
    cmd = [
        str(WIT_EXE),
        "copy",
        str(wbfs_file),
        str(dest_base),
        "--wbfs",
        "--split",
    ]
    on_log("Splitting WBFS file (>4 GB) for FAT32 with wit...")
    rc, _ = _run_streaming(cmd, lambda _: None, on_log, cancel_check)
    parts = sorted(
        p
        for p in split_work_dir.iterdir()
        if p.is_file() and re.match(r"^\.wbf[s0-9]$", p.suffix.lower())
    )
    if rc != 0 or not parts:
        raise RuntimeError(f"wit failed to split file (exit code {rc}).")
    return parts


def _place_outputs(
    produced_files: list[Path],
    source: Path,
    options: ConversionOptions,
    work_dir: Path,
    on_log: Callable[[str], None],
    cancel_check: Callable[[], bool],
) -> list[Path]:
    base_out_dir = options.output_dir if options.output_dir else source.parent
    base_out_dir.mkdir(parents=True, exist_ok=True)

    final_paths: list[Path] = []
    multi = len(produced_files) > 1
    source_stem = strip_image_stem(source)

    for idx, temp_wbfs in enumerate(produced_files):
        files_to_move = [temp_wbfs]

        if options.split_fat32 and temp_wbfs.stat().st_size > FAT32_SPLIT_THRESHOLD:
            split_dir = work_dir / f"split_{idx}"
            files_to_move = _split_wbfs_fat32(temp_wbfs, split_dir, on_log, cancel_check)

        game_id, title = read_wbfs_disc_info(files_to_move[0])

        if options.usb_loader_layout and game_id:
            folder_name = f"{_sanitize_name(title or source_stem)} [{game_id}]"
            target_dir = base_out_dir / folder_name
            target_dir.mkdir(parents=True, exist_ok=True)
            target_stem = game_id
        else:
            target_dir = base_out_dir
            if multi:
                # Archive with multiple discs/games: preserve NKit's extracted stem minus .nkit
                raw_stem = temp_wbfs.stem
                target_stem = raw_stem[:-5] if raw_stem.lower().endswith(".nkit") else raw_stem
            else:
                target_stem = source_stem

        # Avoid overwriting existing files (e.g. if input itself was .wbfs in same dir)
        primary_target = _unique_target_path(target_dir, target_stem, ".wbfs")
        final_stem = primary_target.stem

        for part in files_to_move:
            dest = target_dir / f"{final_stem}{part.suffix.lower()}"
            on_log(f"Saving: {dest}")
            shutil.move(str(part), str(dest))
            final_paths.append(dest)

    return final_paths


def convert_file(
    source: Path,
    options: ConversionOptions,
    on_progress: Callable[[int], None],
    on_log: Callable[[str], None],
    cancel_check: Callable[[], bool],
) -> ConversionResult:
    """Convert a single supported disc image or archive into .wbfs."""
    if not source.exists() or not source.is_file():
        raise FileNotFoundError(f"File does not exist: {source}")

    target_base = options.output_dir if options.output_dir else source.parent
    target_base.mkdir(parents=True, exist_ok=True)

    # Create temporary workspace on the destination volume when possible for instant moves
    work_root = target_base
    work_dir = work_root / f".wii2wbfs_tmp_{uuid.uuid4().hex[:8]}"
    try:
        work_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        work_dir = Path(tempfile.mkdtemp(prefix="wii2wbfs_"))

    try:
        on_progress(2)
        ext = source.suffix.lower()
        engine_used = "nkit"
        produced: list[Path]

        if ext == ".tgc":
            engine_used = "nodtool"
            on_log(f"Converting {source.name} with nodtool...")
            produced = _convert_with_nodtool(source, work_dir, on_progress, on_log, cancel_check)
        else:
            on_log(f"Converting {source.name} with NKit...")
            try:
                produced = _convert_with_nkit(
                    source,
                    work_dir,
                    options.lossless_wbfs,
                    on_progress,
                    on_log,
                    cancel_check,
                )
            except InterruptedError:
                raise
            except Exception as nkit_err:
                if ext in {".iso", ".rvz", ".wia", ".gcz", ".ciso", ".gcm", ".wbfs"} and NODTOOL_EXE.exists():
                    on_log(f"NKit failed ({nkit_err}). Retrying with nodtool...")
                    engine_used = "nodtool"
                    produced = _convert_with_nodtool(source, work_dir, on_progress, on_log, cancel_check)
                else:
                    raise

        on_progress(96)
        final_files = _place_outputs(produced, source, options, work_dir, on_log, cancel_check)
        on_progress(100)
        return ConversionResult(
            source=source,
            output_files=final_files,
            engine=engine_used,
            message=f"Converted ({len(final_files)} file{'s' if len(final_files) != 1 else ''})",
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
