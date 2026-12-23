# Video Agent

Give it a meeting, talk or video. You get a transcript, a short summary, and every decision, task and open question linked to the moment it was said. Click one and the recording plays from there.

![An example recording with its decisions, tasks and questions marked on the timeline](docs/example.png)

- Takes a video link (anything [yt-dlp](https://github.com/yt-dlp/yt-dlp) supports) or a video or audio file.
- English, Hindi, and recordings that mix the two.
- Answers questions about a recording and shows the lines the answer came from.
- Saves notes as Markdown and the transcript as subtitles.
- Drops any decision, task or question that does not point to a real line of the transcript.
- Keeps recordings and notes in `library/` on your computer.

## Start

You need Python 3.10 or newer and ffmpeg (`brew install ffmpeg` or `sudo apt install ffmpeg`).

```bash
git clone https://github.com/sourabhsoni0104/video-agent.git
cd video-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env     # then put one key in it
python -m agent
```

Open http://localhost:8020. The example works without a key.

To print notes in the terminal instead:

```bash
python -m agent meeting.mp4
python -m agent "https://www.youtube.com/watch?v=..." --language hinglish
```

## Keys

One key is enough. If you have more than one, this is the order they are used in:

| Key | Writes the transcript | Writes the notes |
| --- | --- | --- |
| `MISTRAL_API_KEY` | first choice, and tells speakers apart | first choice |
| `GROQ_API_KEY` | second choice | second choice |
| `SARVAM_API_KEY` | first choice for mixed Hindi and English | no |

The sound goes to the service that writes the transcript, and the text goes to the one that writes the notes. Do not use it for recordings you may not share with them. Model names can be changed with `MISTRAL_SPEECH_MODEL`, `GROQ_SPEECH_MODEL`, `SARVAM_SPEECH_MODEL`, `MISTRAL_MODEL` and `GROQ_MODEL`.

## How it works

1. `agent/audio.py` gets the sound and cuts it at pauses, so words are not split.
2. `agent/speech.py` turns each piece into lines with start and end times.
3. `agent/notes.py` asks for notes that name a line number for every item, and checks each one.
4. `agent/server.py` serves the page in `web/`. It listens on your computer only and refuses requests from other sites.

If writing the notes fails, the transcript is kept and you can try the notes again.

## Tests

```bash
python -m unittest discover -s tests
```

The tests run the whole path, from upload to answer, against stand-in services, so they need ffmpeg but no key. Transcripts and notes can contain mistakes. Check anything important by playing it.
