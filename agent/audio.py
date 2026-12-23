"""Get the sound out of a link or a file, and cut it where people pause."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


class AudioError(RuntimeError):
    pass


def _run(command: list[str], problem: str) -> subprocess.CompletedProcess:
    if not shutil.which(command[0]) and command[0] != sys.executable:
        raise AudioError(f"{command[0]} is not installed. See the README for the one line that installs it.")
    done = subprocess.run(command, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL)
    if done.returncode:
        lines = [line for line in done.stderr.splitlines() if line.strip()]
        raise AudioError(f"{problem} {lines[-1][:300] if lines else ''}".strip())
    return done


def download(url: str, folder: Path) -> tuple[Path, str]:
    """Download one video's sound with yt-dlp. Returns the file and its title."""
    if not re.match(r"https?://[^\s]+$", url):
        raise AudioError("That does not look like a web link.")
    done = _run([sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-progress", "-f", "bestaudio/best", "--print", "after_move:%(.{title,filepath})j",
                 "-o", str(folder / "source.%(ext)s"), "--", url], "The video could not be downloaded.")
    try:
        info = json.loads(done.stdout.strip().splitlines()[-1])
        return Path(info["filepath"]), str(info.get("title") or "Untitled")
    except (ValueError, KeyError, IndexError):
        raise AudioError("The video could not be downloaded.") from None


def seconds(path: Path) -> float:
    done = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], "This file could not be read as audio or video.")
    try:
        return float(done.stdout.strip())
    except ValueError:
        raise AudioError("This file has no readable length.") from None


def to_mp3(source: Path, target: Path) -> Path:
    """One small mono file. It is what gets transcribed and what the page plays."""
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(source), "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-b:a", "48k", str(target)], "No sound could be read from this file.")
    return target


def pauses(path: Path) -> list[float]:
    done = _run(["ffmpeg", "-v", "info", "-i", str(path), "-af", "silencedetect=noise=-32dB:d=0.35", "-f", "null", "-"], "The sound could not be read.")
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", done.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", done.stderr)]
    return [(max(0.0, a) + b) / 2 for a, b in zip(starts, ends)]


def cut_points(length: float, quiet: list[float], limit: float) -> list[tuple[float, float]]:
    """Pieces no longer than limit. Each cut falls on the last pause that fits, if there is one."""
    pieces, start = [], 0.0
    while length - start > limit:
        fits = [moment for moment in quiet if start + limit * 0.4 < moment <= start + limit]
        end = fits[-1] if fits else start + limit
        pieces.append((start, end))
        start = end
    if length - start > 0.05:
        pieces.append((start, length))
    return pieces


def cut(path: Path, folder: Path, limit: float) -> list[tuple[float, Path]]:
    length = seconds(path)
    if length <= limit:
        return [(0.0, path)]
    found = []
    for index, (start, end) in enumerate(cut_points(length, pauses(path), limit)):
        piece = folder / f"piece-{index:04}.mp3"
        _run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(path), "-t", f"{end - start:.3f}", "-c:a", "libmp3lame", "-b:a", "48k", str(piece)], "The sound could not be cut.")
        found.append((start, piece))
    return found
