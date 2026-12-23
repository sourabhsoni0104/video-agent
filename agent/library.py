"""Recordings on disk: one folder each, holding audio.mp3 and notes.json."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from . import audio, config, notes, speech

LOCK = threading.RLock()
LANGUAGES = ("auto", "en", "hi", "hinglish")


def folder(recording: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", recording):
        raise KeyError(recording)
    return config.LIBRARY / recording


def load(recording: str) -> dict:
    try:
        return json.loads((folder(recording) / "notes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise KeyError(recording) from None


def save(item: dict) -> None:
    with LOCK:
        target = folder(item["id"]) / "notes.json"
        handle, name = tempfile.mkstemp(dir=target.parent)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(item, file, ensure_ascii=False)
        os.replace(name, target)


def every() -> list[dict]:
    found = []
    for path in config.LIBRARY.glob("*/notes.json"):
        try:
            item = load(path.parent.name)
        except KeyError:
            continue
        found.append({"id": item["id"], "title": item["title"], "made": item["made"], "seconds": item["seconds"],
                      "counts": {kind: len(item["notes"].get(kind, [])) for kind in notes.KINDS}})
    return sorted(found, key=lambda item: -item["made"])


def delete(recording: str) -> None:
    load(recording)
    shutil.rmtree(folder(recording))


def update(recording: str, change: dict) -> dict:
    with LOCK:
        item = load(recording)
        if isinstance(change.get("title"), str) and change["title"].strip():
            item["title"] = change["title"].strip()[:160]
        if isinstance(change.get("task"), int) and 0 <= change["task"] < len(item["notes"]["tasks"]):
            item["notes"]["tasks"][change["task"]]["done"] = bool(change.get("done"))
        save(item)
        return item


def process(source: str | Path, language: str = "auto", title: str = "", report: Callable[[str, float], None] = lambda step, part: None) -> dict:
    """Run everything. If only the notes fail, the transcript is kept and the notes can be written again."""
    if not config.speech_engine(language) or not config.writing_engine():
        raise audio.AudioError("Add a Mistral or Groq API key to the .env file first.")
    recording = uuid.uuid4().hex[:12]
    place = folder(recording)
    place.mkdir(parents=True)
    try:
        if isinstance(source, str) and re.match(r"https?://", source):
            report("Downloading the sound", 0.05)
            original, title = audio.download(source, place)
        else:
            original = Path(source)
            if not original.is_file():
                raise audio.AudioError("That file does not exist.")
        report("Preparing the sound", 0.15)
        sound = audio.to_mp3(original, place / "audio.mp3")
        if original.parent == place:
            original.unlink()
        report("Writing the transcript", 0.2)
        lines, engine = speech.transcribe(sound, language, lambda part: report("Writing the transcript", 0.2 + part * 0.6))
        item = {"id": recording, "title": title or "Untitled recording", "source": source if isinstance(source, str) and source.startswith("http") else "",
                "made": time.time(), "seconds": audio.seconds(sound), "speech": engine, "lines": lines,
                "notes": {"title": "", "summary": [], "decisions": [], "tasks": [], "questions": []}, "problem": ""}
        save(item)
    except BaseException:
        shutil.rmtree(place, ignore_errors=True)
        raise
    report("Writing the notes", 0.85)
    return rewrite(recording, keep_title=bool(item["source"]))


def rewrite(recording: str, keep_title: bool = True) -> dict:
    item = load(recording)
    try:
        written, problem = notes.write_notes(item["lines"]), ""
    except RuntimeError as error:
        written, problem = item["notes"], str(error)
    with LOCK:
        item = load(recording)
        item["notes"], item["problem"] = written, problem
        if written["title"] and not keep_title:
            item["title"] = written["title"]
        save(item)
    return item


def clock(value: float, comma: bool = False) -> str:
    if comma:
        whole, thousandths = divmod(round(value * 1000), 1000)
        return f"{whole // 3600:02}:{whole // 60 % 60:02}:{whole % 60:02},{thousandths:03}"
    whole = int(value)
    return f"{whole // 3600}:{whole // 60 % 60:02}:{whole % 60:02}" if whole >= 3600 else f"{whole // 60}:{whole % 60:02}"


def markdown(item: dict) -> str:
    def at(entry: dict) -> str:
        return f"({clock(item['lines'][entry['line']]['start'])})"

    written, out = item["notes"], [f"# {item['title']}", ""]
    if item["source"]:
        out += [item["source"], ""]
    out += [f"- {point}" for point in written["summary"]] + [""]
    for kind, heading in (("decisions", "Decisions"), ("tasks", "Tasks"), ("questions", "Open questions")):
        if written[kind]:
            out += [f"## {heading}", ""]
            for entry in written[kind]:
                box = f"[{'x' if entry['done'] else ' '}] " if kind == "tasks" else ""
                extra = "".join(f", {label}{entry[name]}" for name, label in (("owner", ""), ("due", "due ")) if entry.get(name))
                out.append(f"- {box}{entry['text']}{extra} {at(entry)}")
            out.append("")
    out += ["## Transcript", ""] + [f"{clock(line['start'])} {'Speaker ' + line['speaker'] + ': ' if line.get('speaker') else ''}{line['text']}  " for line in item["lines"]]
    return "\n".join(out) + "\n"


def subtitles(item: dict) -> str:
    return "\n".join(f"{n}\n{clock(line['start'], True)} --> {clock(line['end'], True)}\n{line['text']}\n" for n, line in enumerate(item["lines"], 1))
