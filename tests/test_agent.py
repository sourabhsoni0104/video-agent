from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from agent import audio, config, library, notes, speech
from agent.http import ServiceError
from agent.server import Handler

LINES = [{"start": i * 5.0, "end": i * 5.0 + 4, "text": text, "speaker": None} for i, text in enumerate(
    ["Shall we ship on Friday?", "Yes, Friday it is.", "Asha will write the release notes by Thursday.", "What about the price?"])]


class Fake(BaseHTTPRequestHandler):
    """Stands in for the speech and writing services and records what it was sent."""
    seen: list = []
    fail_notes = False

    def log_message(self, *_): pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        Fake.seen.append((self.path, body))
        status = 200
        if self.path == "/groq":
            reply = {"segments": [{"start": 0, "end": 1.5, "text": " Shall we ship on Friday? "}, {"start": 1.5, "end": 3, "text": "thank you", "no_speech_prob": 0.9, "avg_logprob": -1.4},
                                  {"start": 3, "end": 500, "text": "Yes."}]}
        elif self.path == "/sarvam":
            reply = {"transcript": "Theek hai, Friday ko ship karte hain."}
        elif self.fail_notes:
            status, reply = 400, {"error": "no"}
        else:
            user = json.loads(body)["messages"][1]["content"]
            reply = {"answer": "Friday.", "lines": [2, 99]} if user.startswith("Question") else {
                "title": "Release plan", "summary": ["Ship on Friday."], "decisions": [{"text": "Ship on Friday", "line": 2}, {"text": "Invented", "line": 77}],
                "tasks": [{"text": "Write notes", "owner": "Asha", "due": "null", "line": "[1]"}], "questions": "none"}
            reply = {"choices": [{"message": {"content": json.dumps(reply)}}]}
        data = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class NotesTests(unittest.TestCase):
    def test_items_without_a_real_line_are_dropped(self):
        found = notes.clean({"title": "T", "summary": "One", "decisions": [{"text": "Yes", "line": 2}, {"text": "No", "line": 9}, "junk"],
                             "tasks": [{"text": "Do", "owner": "Not Specified", "due": "Friday", "line": 1}]}, [0, 1])
        self.assertEqual(found["decisions"], [{"text": "Yes", "line": 1}])
        self.assertEqual(found["tasks"], [{"text": "Do", "line": 0, "owner": "", "due": "Friday", "done": False}])
        self.assertEqual((found["summary"], found["questions"]), (["One"], []))

    def test_long_transcripts_are_split_without_losing_lines(self):
        lines = [{"text": "word " * 100} for _ in range(90)]
        split = notes.parts(lines)
        self.assertGreater(len(split), 1)
        self.assertEqual([i for part in split for i in part], list(range(90)))

    def test_find_reaches_the_right_place_in_a_long_recording(self):
        lines = [{"text": f"General talk about topic number {i} and other matters of the day"} for i in range(600)]
        lines[431]["text"] = "The refund deadline is the ninth of March"
        found = notes.find(lines, "When is the refund deadline?")
        self.assertIn(431, found)
        self.assertLess(len(found), 200)

    def test_find_works_for_hindi(self):
        lines = [{"text": "यह एक सामान्य बात है जो हम रोज़ करते हैं"} for _ in range(500)]
        lines[77]["text"] = "बजट पाँच लाख रुपये है"
        self.assertIn(77, notes.find(lines, "बजट कितना है"))


class CutTests(unittest.TestCase):
    def test_cuts_land_on_pauses_and_cover_everything(self):
        pieces = audio.cut_points(70, [5, 26, 27.5, 40], 28)
        self.assertEqual(pieces, [(0.0, 27.5), (27.5, 40), (40, 68), (68, 70)])

    def test_exports(self):
        item = {"title": "T", "source": "", "lines": LINES, "notes": {"summary": ["S"], "decisions": [{"text": "Go", "line": 1}],
                "tasks": [{"text": "Write", "owner": "Asha", "due": "", "line": 2, "done": True}], "questions": []}}
        self.assertIn("- [x] Write, Asha (0:10)", library.markdown(item))
        self.assertIn("00:00:05,000 --> 00:00:09,000", library.subtitles(item))
        self.assertEqual(library.clock(1.9996, True), "00:00:02,000")
        self.assertEqual(library.clock(3599.9999, True), "01:00:00,000")


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not installed")
class WholeRunTests(unittest.TestCase):
    def setUp(self):
        self.fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        self.app = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        for server in (self.fake, self.app):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        Fake.seen, Fake.fail_notes = [], False
        self.place = Path(tempfile.mkdtemp())
        base = f"http://127.0.0.1:{self.fake.server_address[1]}"
        self.patches = [patch.object(config, "LIBRARY", self.place / "library"), patch.dict(speech.URLS, {name: f"{base}/{name}" for name in speech.URLS}),
                        patch.dict(notes.CHAT, {"groq": ("Groq", f"{base}/chat", "GROQ_MODEL", "test")}),
                        patch.dict(os.environ, {"GROQ_API_KEY": "test", "MISTRAL_API_KEY": "", "SARVAM_API_KEY": "test"})]
        for item in self.patches:
            item.start()
        self.sound = self.place / "Team call.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=40", str(self.sound)], check=True)

    def tearDown(self):
        for item in self.patches:
            item.stop()
        for server in (self.fake, self.app):
            server.shutdown()
            server.server_close()
        shutil.rmtree(self.place)

    def call(self, method, path, body=None, headers=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.app.server_address[1]}{path}", body if isinstance(body, bytes) or body is None else json.dumps(body).encode(), headers or {}, method=method)
        with urllib.request.urlopen(request) as response:
            data = response.read()
            return response.status, json.loads(data) if response.headers["Content-Type"] == "application/json" else data

    def wait(self, job):
        for _ in range(200):
            state = self.call("GET", f"/api/jobs/{job}")[1]
            if state["done"] or state["error"]:
                return state
            time.sleep(0.05)
        self.fail("The job did not finish")

    def test_upload_to_notes_to_answer(self):
        job = self.call("PUT", "/api/upload?name=Team%20call.wav&language=en", self.sound.read_bytes())[1]["job"]
        state = self.wait(job)
        self.assertEqual(state["error"], "")
        item = self.call("GET", f"/api/recordings/{state['done']}")[1]
        self.assertEqual([line["text"] for line in item["lines"]], ["Shall we ship on Friday?", "Yes."])
        self.assertLessEqual(item["lines"][-1]["end"], item["seconds"])
        self.assertEqual((item["title"], len(item["notes"]["decisions"]), item["notes"]["tasks"][0]["due"]), ("Release plan", 1, ""))
        path = f"/api/recordings/{item['id']}"
        self.assertEqual(self.call("POST", path + "/ask", {"question": "When?"})[1], {"answer": "Friday.", "lines": [1]})
        self.assertTrue(self.call("PATCH", path, {"task": 0, "done": True})[1]["notes"]["tasks"][0]["done"])
        status, data = self.call("GET", path + "/audio", headers={"Range": "bytes=10-19"})
        self.assertEqual((status, len(data)), (206, 10))
        self.assertIn(b"# Release plan", self.call("GET", path + "/notes.md")[1])
        self.call("DELETE", path)
        self.assertEqual(self.call("GET", "/api/recordings")[1], [])

    def test_hinglish_uses_short_pieces_and_keeps_the_words(self):
        item = library.process(self.sound, "hinglish")
        self.assertEqual(len(item["lines"]), 2)
        self.assertEqual(item["lines"][0]["text"], "Theek hai, Friday ko ship karte hain.")
        self.assertEqual(item["lines"][1]["start"], 28)
        self.assertIn(b"codemix", Fake.seen[0][1])
        self.assertTrue(self.sound.is_file())

    def test_a_notes_failure_keeps_the_transcript_and_can_be_retried(self):
        Fake.fail_notes = True
        item = library.process(self.sound)
        self.assertIn("Groq returned an error", item["problem"])
        self.assertEqual(len(item["lines"]), 2)
        Fake.fail_notes = False
        self.assertEqual(library.rewrite(item["id"])["problem"], "")

    def test_a_file_without_sound_explains_itself_and_leaves_nothing(self):
        bad = self.place / "bad.mp4"
        bad.write_text("not a video")
        state = self.wait(self.call("PUT", "/api/upload?name=bad.mp4", bad.read_bytes())[1]["job"])
        self.assertIn("No sound could be read", state["error"])
        self.assertEqual(list((self.place / "library").iterdir()), [])

    def test_other_sites_and_odd_paths_are_refused(self):
        for path, headers, code in (("/api/recordings", {"Origin": "https://example.com"}, 403), ("/api/recordings", {"Host": "example.com"}, 403),
                                    ("/api/recordings/..%2F..%2Fetc", {}, 404), ("/..%2FREADME.md", {}, 404)):
            with self.subTest(path=path, headers=headers), self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("GET", path, headers=headers)
            self.assertEqual(caught.exception.code, code)
            caught.exception.close()

    def test_no_key_is_said_plainly(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "", "SARVAM_API_KEY": ""}):
            with self.assertRaisesRegex(audio.AudioError, "Add a Mistral or Groq API key"):
                library.process(self.sound)
            with self.assertRaises(ServiceError):
                notes.chat("a", "b")


if __name__ == "__main__":
    unittest.main()
