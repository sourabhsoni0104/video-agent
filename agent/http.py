"""The two kinds of request this project makes, with errors a person can act on."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path


class ServiceError(RuntimeError):
    pass


def _send(service: str, request: urllib.request.Request, timeout: int, attempts: int = 4) -> dict:
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            detail = error.read(400).decode("utf-8", "replace")
            if error.code in (429, 500, 502, 503) and attempt + 1 < attempts:
                wait = error.headers.get("Retry-After", "")
                time.sleep(min(60, float(wait)) if wait.replace(".", "", 1).isdigit() else 2 ** (attempt + 1))
                continue
            if error.code in (401, 403):
                raise ServiceError(f"{service} did not accept the API key. Check it in your .env file.") from None
            if error.code == 429:
                raise ServiceError(f"{service} says the usage limit is reached. Try again later.") from None
            raise ServiceError(f"{service} returned an error ({error.code}): {detail}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if attempt + 1 < attempts:
                time.sleep(2 ** attempt)
                continue
            raise ServiceError(f"Could not reach {service}: {getattr(error, 'reason', error)}") from None
        except ValueError:
            raise ServiceError(f"{service} sent a reply that could not be read.") from None
    raise ServiceError(f"{service} did not answer.")


def post_json(service: str, url: str, headers: dict, body: dict, timeout: int = 180) -> dict:
    data = json.dumps(body).encode()
    return _send(service, urllib.request.Request(url, data, {**headers, "Content-Type": "application/json", "User-Agent": "video-agent"}), timeout)


def post_file(service: str, url: str, headers: dict, fields: list[tuple[str, str]], file: Path, timeout: int = 900) -> dict:
    mark = uuid.uuid4().hex
    parts = [f'--{mark}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode() for name, value in fields]
    kind = {"wav": "audio/wav", "mp3": "audio/mpeg", "flac": "audio/flac"}.get(file.suffix[1:], "application/octet-stream")
    parts.append(f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="audio{file.suffix}"\r\nContent-Type: {kind}\r\n\r\n'.encode())
    body = b"".join(parts) + file.read_bytes() + f"\r\n--{mark}--\r\n".encode()
    return _send(service, urllib.request.Request(url, body, {**headers, "Content-Type": f"multipart/form-data; boundary={mark}", "User-Agent": "video-agent"}), timeout)
