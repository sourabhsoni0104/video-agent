"""python -m agent                 open the app
python -m agent meeting.mp4      print notes for one file or link"""
from __future__ import annotations

import argparse
import sys

from . import config, library


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m agent", description="Notes from meetings and videos.")
    parser.add_argument("source", nargs="?", help="a file or a video link; leave out to open the app")
    parser.add_argument("--language", choices=library.LANGUAGES, default="auto")
    parser.add_argument("--port", type=int, default=8020)
    options = parser.parse_args()
    config.load_env()
    if not options.source:
        from .server import serve
        serve(options.port)
        return 0
    try:
        item = library.process(options.source, options.language, report=lambda step, part: print(f"{part:4.0%} {step}", file=sys.stderr))
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 1
    print(library.markdown(item))
    if item["problem"]:
        print(f"The transcript is saved, but the notes failed: {item['problem']}", file=sys.stderr)
    return 1 if item["problem"] else 0


sys.exit(main())
