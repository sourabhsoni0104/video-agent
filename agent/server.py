"""The local web app. It listens on this computer only and refuses requests from other sites."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import config, library, notes

WEB = config.ROOT / "web"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".json": "application/json", ".svg": "image/svg+xml"}
MAX_UPLOAD = 4 * 1024 ** 3
JOBS: dict[str, dict] = {}


def start(source: str | Path, language: str, title: str = "", temporary: Path | None = None) -> str:
    job = uuid.uuid4().hex[:12]
    JOBS[job] = {"step": "Starting", "part": 0.0, "done": "", "error": ""}

    def work() -> None:
        try:
            item = library.process(source, language, title, lambda step, part: JOBS[job].update(step=step, part=part))
            JOBS[job].update(done=item["id"], part=1.0)
        except RuntimeError as error:
            JOBS[job]["error"] = str(error)
        except Exception as error:  # The page must hear about every failure.
            JOBS[job]["error"] = f"Something went wrong: {error}"
        finally:
            if temporary:
                shutil.rmtree(temporary, ignore_errors=True)

    threading.Thread(target=work, daemon=True).start()
    return job


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_: object) -> None:
        pass

    def reply(self, status: int, body: bytes | dict | list, kind: str = "application/json", **headers: str) -> None:
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        for name, value in {"Content-Type": kind, "Content-Length": str(len(data)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'", **{k.replace("_", "-"): v for k, v in headers.items()}}.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def allowed(self) -> bool:
        port = self.server.server_address[1]
        hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or origin.removeprefix("http://") in hosts)

    def handle_any(self) -> None:
        if not self.allowed():
            self.close_connection = True
            return self.reply(403, {"error": "This app only answers its own page."})
        url = urlparse(self.path)
        try:
            route = [unquote(part) for part in url.path.strip("/").split("/")]
            if route[0] == "api":
                self.api(route[1:], parse_qs(url.query))
            elif self.command in ("GET", "HEAD"):
                self.file(route)
            else:
                self.reply(404, {"error": "Not found."})
        except KeyError:
            self.reply(404, {"error": "That recording is no longer here."})
        except RuntimeError as error:
            self.reply(502, {"error": str(error)})
        except (ValueError, TypeError):
            self.close_connection = True
            self.reply(400, {"error": "That request could not be read."})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = do_PATCH = handle_any

    def body(self) -> dict:
        size = int(self.headers.get("Content-Length") or 0)
        if size > 100_000:
            raise ValueError
        found = json.loads(self.rfile.read(size) or b"{}")
        if not isinstance(found, dict):
            raise ValueError
        return found

    def file(self, route: list[str]) -> None:
        name = route[-1] if len(route) == 1 and route[-1] else "index.html"
        path = WEB / name
        if path.parent != WEB or not path.is_file():
            return self.reply(404, b"Not found", "text/plain")
        self.reply(200, path.read_bytes(), TYPES.get(path.suffix, "application/octet-stream"))

    def upload(self, query: dict) -> None:
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 < size <= MAX_UPLOAD:
            self.close_connection = True
            return self.reply(413, {"error": "That file is empty or larger than 4 GB."})
        name = Path(query.get("name", ["recording"])[0]).name
        place = Path(tempfile.mkdtemp(prefix="video-agent-"))
        target = place / ("upload" + (Path(name).suffix if re.fullmatch(r"\.\w{1,5}", Path(name).suffix) else ""))
        with target.open("wb") as file:
            while size > 0 and (data := self.rfile.read(min(size, 1 << 20))):
                file.write(data)
                size -= len(data)
        if size:
            shutil.rmtree(place, ignore_errors=True)
            raise ValueError
        self.reply(202, {"job": start(target, self.language(query.get("language", ["auto"])[0]), Path(name).stem[:160], place)})

    @staticmethod
    def language(value: object) -> str:
        return value if value in library.LANGUAGES else "auto"

    def sound(self, recording: str) -> None:
        path = library.folder(recording) / "audio.mp3"
        if not path.is_file():
            raise KeyError(recording)
        size, status = path.stat().st_size, 200
        first, last = 0, size - 1
        wanted = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if wanted and any(wanted.groups()):
            status = 206
            if wanted[1]:
                first, last = int(wanted[1]), min(int(wanted[2] or last), last)
            else:
                first = max(0, size - int(wanted[2]))
            if first > last:
                return self.reply(416, b"", "audio/mpeg", Content_Range=f"bytes */{size}")
        self.send_response(status)
        self.send_header("Content-Type", "audio/mpeg")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(last - first + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with path.open("rb") as file:
            file.seek(first)
            left = last - first + 1
            while left and (data := file.read(min(left, 1 << 18))):
                self.wfile.write(data)
                left -= len(data)

    def api(self, route: list[str], query: dict) -> None:
        match (self.command, route):
            case ("GET", ["status"]):
                self.reply(200, {"speech": config.speech_engine("auto"), "writing": config.writing_engine(), "hinglish": bool(config.key("sarvam")),
                                 "ffmpeg": bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))})
            case ("GET", ["recordings"]):
                self.reply(200, library.every())
            case ("POST", ["recordings"]):
                data = self.body()
                link = str(data.get("url") or "").strip()
                if not re.match(r"https?://\S+$", link):
                    return self.reply(400, {"error": "Paste a full link that starts with https://"})
                self.reply(202, {"job": start(link, self.language(data.get("language")))})
            case ("PUT", ["upload"]):
                self.upload(query)
            case ("GET", ["jobs", job]):
                self.reply(200, JOBS[job])
            case ("GET", ["recordings", recording]):
                self.reply(200, library.load(recording))
            case ("PATCH", ["recordings", recording]):
                self.reply(200, library.update(recording, self.body()))
            case ("DELETE", ["recordings", recording]):
                library.delete(recording)
                self.reply(200, {})
            case ("GET" | "HEAD", ["recordings", recording, "audio"]):
                self.sound(recording)
            case ("POST", ["recordings", recording, "ask"]):
                question = str(self.body().get("question") or "").strip()[:1000]
                if not question:
                    raise ValueError
                self.reply(200, notes.ask(library.load(recording)["lines"], question))
            case ("POST", ["recordings", recording, "notes"]):
                self.reply(200, library.rewrite(recording))
            case ("GET", ["recordings", recording, "notes.md"]):
                self.reply(200, library.markdown(library.load(recording)).encode(), "text/markdown; charset=utf-8", Content_Disposition='attachment; filename="notes.md"')
            case ("GET", ["recordings", recording, "subtitles.srt"]):
                self.reply(200, library.subtitles(library.load(recording)).encode(), "application/x-subrip; charset=utf-8", Content_Disposition='attachment; filename="subtitles.srt"')
            case _:
                self.close_connection = True
                self.reply(404, {"error": "Not found."})


def serve(port: int) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Open http://localhost:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
