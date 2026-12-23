"""Sound to timed lines. Every engine returns the same shape: start, end, text, speaker."""
from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

from . import audio, config
from .http import post_file

Line = dict
URLS = {
    "mistral": "https://api.mistral.ai/v1/audio/transcriptions",
    "groq": "https://api.groq.com/openai/v1/audio/transcriptions",
    "sarvam": "https://api.sarvam.ai/speech-to-text",
}
LIMITS = {"mistral": 3 * 3600.0, "groq": 20 * 60.0, "sarvam": 28.0}
NAMES = {"mistral": "Mistral", "groq": "Groq", "sarvam": "Sarvam"}


def _mistral(piece: Path, language: str) -> list[Line]:
    fields = [("model", config.model("MISTRAL_SPEECH_MODEL", "voxtral-mini-transcribe-3")), ("timestamp_granularities", "segment"), ("diarize", "true")]
    if language in ("en", "hi"):
        fields.append(("language", language))
    reply = post_file("Mistral", URLS["mistral"], {"Authorization": f"Bearer {config.key('mistral')}"}, fields, piece)
    return [{**item, "speaker": item.get("speaker_id")} for item in reply.get("segments") or []] or [{"text": reply.get("text", "")}]


def _groq(piece: Path, language: str) -> list[Line]:
    fields = [("model", config.model("GROQ_SPEECH_MODEL", "whisper-large-v3-turbo")), ("response_format", "verbose_json"), ("timestamp_granularities[]", "segment")]
    if language in ("en", "hi"):
        fields.append(("language", language))
    reply = post_file("Groq", URLS["groq"], {"Authorization": f"Bearer {config.key('groq')}"}, fields, piece)
    # Whisper invents text over silence. It says so itself in these two scores.
    spoken = [item for item in reply.get("segments") or [] if not (item.get("no_speech_prob", 0) > 0.6 and item.get("avg_logprob", 0) < -1)]
    return spoken if reply.get("segments") else [{"text": reply.get("text", "")}]


def _sarvam(piece: Path, language: str) -> list[Line]:
    fields = [("model", config.model("SARVAM_SPEECH_MODEL", "saaras:v4")), ("mode", "codemix" if language == "hinglish" else "transcribe"),
              ("language_code", {"en": "en-IN", "hi": "hi-IN", "hinglish": "hi-IN"}.get(language, "unknown")), ("timestamp_granularity", "segment")]
    reply = post_file("Sarvam", URLS["sarvam"], {"api-subscription-key": config.key("sarvam")}, fields, piece)
    return reply.get("segments") or [{"text": reply.get("transcript", "")}]


ENGINES = {"mistral": _mistral, "groq": _groq, "sarvam": _sarvam}


def transcribe(path: Path, language: str = "auto", progress: Callable[[float], None] = lambda part: None) -> tuple[list[Line], str]:
    engine = config.speech_engine(language)
    if not engine:
        raise audio.AudioError("Add a Mistral or Groq API key to the .env file first.")
    total, lines = audio.seconds(path), []
    with tempfile.TemporaryDirectory() as folder:
        pieces = audio.cut(path, Path(folder), LIMITS[engine])
        ends = [start for start, _ in pieces[1:]] + [total]
        for (offset, piece), end in zip(pieces, ends):
            for item in ENGINES[engine](piece, language):
                text = " ".join(str(item.get("text") or "").split())
                if not text:
                    continue
                begin = offset + float(item.get("start") or 0)
                stop = offset + float(item["end"]) if item.get("end") is not None else end
                speaker = item.get("speaker")
                lines.append({"start": round(min(begin, total), 2), "end": round(min(max(stop, begin), total), 2), "text": text,
                              "speaker": None if speaker is None or len(pieces) > 1 else str(speaker)})
            progress(end / total)
    if not lines:
        raise audio.AudioError("No speech was found in this recording.")
    return lines, NAMES[engine]
