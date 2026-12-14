"""Read aloud add-on: replies become sentences, the reader highlights and has an opacity slider, keys."""
import json
import os
import re
import subprocess
import sys
import threading
import time
import types

import pytest
from importlib import util
from pathlib import Path

from hisho import addons

HERE = Path(__file__).resolve().parents[1]


def _load(name, path):
    spec = util.spec_from_file_location(name, path)
    mod = util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ra = _load("read_aloud", HERE / "read_aloud.py")
LOWER_PRIORITY = ra.lower_priority   # the real one (the fake voice replaces it)

CONF = dict(ra.DEFAULTS)
SINKS = ra.sinks   # the real one; tests never ask this machine's PipeWire
SAMPLE = json.loads((HERE / "tests" / "pw-dump-sample.json").read_text())   # Souko with Dante broken


class _Session:
    """Stands in for onnxruntime: records how the voice's session is set up."""
    made = []
    available = ["AzureExecutionProvider", "CPUExecutionProvider"]
    __version__ = "1.31.0"

    class SessionOptions:
        def __init__(self):
            self.config = {}

        def add_session_config_entry(self, key, value):
            self.config[key] = value

    def InferenceSession(path, sess_options=None, providers=None):
        _Session.made.append((path, sess_options, providers))
        return types.SimpleNamespace(opts=sess_options)

    def get_available_providers():
        return list(_Session.available)


def _fake_voice(monkeypatch, voice):
    """kokoro_onnx (and onnxruntime) with Kokoro.from_session giving `voice`; priority left alone,
    the voice already measured at 4 threads."""
    _Session.made, _Session.available = [], ["AzureExecutionProvider", "CPUExecutionProvider"]
    monkeypatch.setitem(sys.modules, "onnxruntime", _Session)
    monkeypatch.setitem(sys.modules, "kokoro_onnx", types.SimpleNamespace(
        Kokoro=types.SimpleNamespace(from_session=lambda session, voices: voice)))
    monkeypatch.setattr(ra, "lower_priority", lambda: None)
    monkeypatch.setattr(ra, "calibration", lambda conf, measure=None: {
        "threads": 4, "speed": 8.0, "providers": ["CPUExecutionProvider"]})


REAL_STATE, REAL_CONFIG = ra.STATE, ra.CONFIG


@pytest.fixture(autouse=True)
def _never_the_real_reader(tmp_path_factory, monkeypatch):
    """Every state file in a scratch folder. Hisho's hourly code sync runs these tests on Souko while
    it reads: a test that found the real worker.pid paused (SIGUSR1) or stopped the real reading."""
    scratch = tmp_path_factory.mktemp("state")
    for name, value in list(vars(ra).items()):
        if isinstance(value, str) and (value == REAL_CONFIG or value == REAL_STATE or value.startswith(REAL_STATE + os.sep)):
            monkeypatch.setattr(ra, name, str(scratch / os.path.relpath(value, os.path.dirname(REAL_STATE))))
    monkeypatch.setattr(ra, "CONFIG", str(scratch / "config.json"))
    monkeypatch.setattr(ra, "HELD", str(scratch / "read-aloud-held.jsonl"))   # Hisho's, next to the state folder
    os.makedirs(ra.QUEUE, exist_ok=True)


def test_no_test_can_touch_the_real_reading():
    for name, value in vars(ra).items():
        if isinstance(value, str) and os.path.isabs(value):
            assert not value.startswith(REAL_STATE) and value != REAL_CONFIG, name


@pytest.fixture(autouse=True)
def _no_pipewire(monkeypatch):
    monkeypatch.setattr(ra, "sinks", lambda dump=None: [])   # no pw-dump: the default output


def _hand_over_at_once(monkeypatch):
    """The fake players below have no pipe: hand each sentence over in one write."""
    monkeypatch.setattr(ra.Speaker, "feed", lambda self, data: self.proc.stdin.write(data))


def test_markdown_becomes_sentences_with_a_pause_per_line():
    segs = ra.segments("Done. It works **well**, see [docs](https://x.y).\n\n"
                       "**What changed:**\n1. Full replies\n- Repeat works!\n\n"
                       "| Key | Does |\n|---|---|\n```bash\necho hi\n```")
    assert [s["s"] for s in segs] == ["Done.", "It works well, see docs.", "What changed:",
                                      "Full replies.", "Repeat works!", "Key Does.", "(code block)."]
    assert [s["nl"] for s in segs] == [True, False, True, True, True, True, True]


def test_the_manifest_is_valid_and_goes_to_the_workstation(addon):
    a = addon
    assert a.manifest["host"] == "workstation" and not addons.validate_manifest(a.manifest)
    assert {"repeat", "stop", "mute", "test", "opacity"} <= set(a.actions())


def test_the_question_comes_out_of_a_remote_control_wrapper(tmp_path):
    wrapped = ('<wake reason="mention"><project><message from="human" id="m1">first ask</message></project></wake>')
    lines = [{"type": "user", "message": {"content": [{"type": "text", "text": wrapped}]}},
             {"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}},
             {"type": "user", "message": {"content": "<wake><message id='m2'>lets add it to Hisho</message></wake>"}}]
    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(json.dumps(l) for l in lines))
    assert ra.asked({"transcript_path": str(path)}) == "lets add it to Hisho"


def test_the_slider_maps_clicks_to_20_to_100_percent():
    line, first, last = ra.slider(60, 60)
    assert line.startswith("Opacity ") and line.endswith(" 60%")
    assert ra.slider_value(first, first, last) == 20
    assert ra.slider_value(last, first, last) == 100
    assert ra.slider_value(last + 10, first, last) == 100
    assert ra.slider_value((first + last) // 2, first, last) in range(58, 63)
    # the knob sits where a click would put that value
    for value in (20, 55, 100):
        line, first, last = ra.slider(80, value)
        assert ra.slider_value(first + line[len("Opacity "):].index("●"), first, last) in range(value - 2, value + 3)


def test_the_reader_highlights_the_sentence_being_read_and_shows_the_slider():
    now = {"source": "Remote Control session", "asked": "add a slider", "number": 2, "waiting": 1, "current": 1,
           "segments": [{"s": "One.", "nl": True}, {"s": "Two is read.", "nl": False}, {"s": "Three.", "nl": True}]}
    screen = ra.render(now, [], 60, 12, CONF, 70)
    assert "Remote Control session" in screen and "You asked: add a slider" in screen
    assert "reply 2 of this run  ·  1 waiting" in screen
    assert f"{ra.REV}Two{ra.OFF}" in screen and f"{ra.DIM}One.{ra.OFF}" in screen
    assert "\033[11;1HOpacity " in screen and " 70%" in screen
    assert "Super+Alt: P pause · J skip · O thread · R repeat" in screen


def test_when_idle_the_reader_lists_the_last_run():
    screen = ra.render(None, [{"source": "hisho"}, {"source": ""}], 60, 12, CONF, 90)
    assert "Not reading right now." in screen
    assert "1. hisho" in screen and "2. Selected text" in screen


def test_key_combos_compare_whatever_the_spacing_and_case():
    os.environ.setdefault("ADDON", str(HERE))
    hypr_keys = _load("hypr_keys", HERE / "bin" / "hypr_keys.py")
    assert hypr_keys.combo("SUPER + ALT + R") == hypr_keys.combo("super+alt+r")
    assert hypr_keys.combo("SUPER + ALT + R") == (frozenset({"SUPER", "ALT"}), "R")
    assert ra.key_label("SUPER + ALT + V") == "Super+Alt+V"


class _Audio:
    """Just enough of a numpy array for the worker: clip, scale, astype, tobytes, len."""
    def __init__(self, n):
        self.n = n

    def __mul__(self, _):
        return self

    def astype(self, _):
        return self

    def tobytes(self):
        return b"\0\0" * self.n

    def __len__(self):
        return self.n


def test_a_reply_arriving_while_the_last_sentence_still_plays_waits_in_the_same_run(tmp_path, monkeypatch):
    """The reader used to let go as soon as its last sentence was handed to the player; a reply
    landing in those seconds started a second reader that talked over it and reset the run."""
    import sys
    import threading
    import time
    import types

    state = tmp_path / "state"
    for name, value in {"STATE": state, "QUEUE": state / "queue", "RUN": state / "last-run.jsonl",
                        "NOW": state / "now.json", "LOCK": state / "worker.lock",
                        "PIDFILE": state / "worker.pid", "CONFIG": tmp_path / "none.json"}.items():
        monkeypatch.setattr(ra, name, str(value))
    monkeypatch.setattr(ra, "settings", lambda: {**ra.DEFAULTS, "auto_open": False})
    monkeypatch.setattr(ra, "notify", lambda *a, **k: None)
    monkeypatch.setattr(ra.signal, "signal", lambda *a: None)
    np = types.SimpleNamespace(clip=lambda a, lo, hi: a, int16="int16")
    monkeypatch.setitem(sys.modules, "numpy", np)
    _fake_voice(monkeypatch, types.SimpleNamespace(
        create=lambda text, **k: (_Audio(int(ra.RATE * 0.6)), ra.RATE)))   # every sentence: 0.6 s
    heard = []

    class Player:  # takes the audio at once, like a pipe with room to spare
        def __init__(self, *a, **k):
            self.stdin = types.SimpleNamespace(write=lambda b: heard.append(time.monotonic()),
                                               flush=lambda: None, close=lambda: None)

        def wait(self):
            return 0
    monkeypatch.setattr(ra.subprocess, "Popen", Player)
    _hand_over_at_once(monkeypatch)   # also swallows enqueue's worker start

    ra.enqueue({"source": "A", "segments": ra.segments("First thread.")})
    worker = threading.Thread(target=ra.worker)
    worker.start()
    while not heard:
        time.sleep(0.01)
    time.sleep(0.2)                       # A is handed over and still playing
    ra.enqueue({"source": "B", "segments": ra.segments("Second thread.")})
    worker.join(timeout=10)

    assert not worker.is_alive()
    assert [i["source"] for i in ra.run_items()] == ["A", "B"]   # one run: Repeat replays both
    assert ra.queued() == [] and len(heard) == 2
    assert heard[1] - heard[0] >= 0.6 - 0.2                       # B after A, not over it


def _session(tmp_path, monkeypatch, title, remote):
    """A Claude desktop session record and its transcript, as the Stop hook finds them."""
    sessions = tmp_path / "desktop" / "acct" / "org"
    sessions.mkdir(parents=True)
    (sessions / "local_1.json").write_text(json.dumps(
        {"cliSessionId": "s1", "title": title, "cwd": "/home/u/code/hisho",
         "remoteControlSpawn": {"ccrSessionId": remote} if remote else {}, "bridgeSessionIds": [remote]}))
    monkeypatch.setattr(ra, "DESKTOP_SESSIONS", str(tmp_path / "desktop"))
    transcript = tmp_path / "t.jsonl"
    lines = [{"type": "user", "message": {"content": "<relay from='coordinator'><note>brief</note></relay>"}},
             {"type": "user", "message": {"content": "<wake><message id='m1'>Text to speech for the responses please</message></wake>"}},
             {"type": "user", "message": {"content": "<wake><message id='m2'>which thread am I hearing?</message></wake>"}}]
    transcript.write_text("\n".join(json.dumps(l) for l in lines))
    return {"session_id": "s1", "transcript_path": str(transcript), "cwd": "/home/u/code/hisho"}


def test_a_project_thread_is_named_by_its_first_message_and_opens_on_claude_ai(tmp_path, monkeypatch):
    data = _session(tmp_path, monkeypatch, "Remote Control session (from a project)", "cse_01ABC")
    t = ra.thread(data)
    assert t == {"name": "Text to speech for the responses please", "key": "s1",
                 "url": "https://claude.ai/code/session_01ABC"}
    assert ra.asked(data) == "which thread am I hearing?"


def test_a_titled_session_keeps_its_title_and_link(tmp_path, monkeypatch):
    data = _session(tmp_path, monkeypatch, "Souko monitor setup", "session_01XYZ")
    assert ra.thread(data)["name"] == "Souko monitor setup"
    assert ra.thread(data)["url"] == "https://claude.ai/code/session_01XYZ"


def test_the_thread_is_said_when_the_voice_moves_to_another_thread(tmp_path, monkeypatch):
    monkeypatch.setattr(ra, "STATE", str(tmp_path))
    monkeypatch.setattr(ra, "LAST_THREAD", str(tmp_path / "last-thread"))
    conf = dict(ra.DEFAULTS)
    a = {"source": "Text to speech for the responses please", "thread": "s1", "segments": ra.segments("Hi.")}
    b = {"source": "Souko monitor setup", "thread": "s2", "segments": ra.segments("Done.")}
    assert ra.announced(a, conf)["segments"][0]["s"] == "From: Text to speech for the responses please."
    assert ra.announced(a, conf)["segments"] == a["segments"]           # same thread again: nothing said
    assert ra.announced(b, conf)["segments"][0]["s"] == "From: Souko monitor setup."
    assert ra.announced(a, {**conf, "announce_thread": False})["segments"] == a["segments"]
    selected = {"source": "", "segments": ra.segments("Some text.")}
    assert ra.announced(selected, conf) == selected                    # read-selection has no thread


def test_the_reader_shows_the_thread_in_its_own_colour_and_offers_to_open_it():
    now = {"source": "Text to speech for the responses please", "thread": "s1", "current": 0, "number": 1,
           "url": "https://claude.ai/code/session_01ABC", "segments": [{"s": "Hi.", "nl": True}]}
    screen = ra.render(now, [], 60, 12, CONF, 90)
    colour = f"\033[48;5;{ra.band('s1')}m"
    assert colour in screen and "Text to speech for the responses please" in screen
    assert "Super+Alt+O or click: open thread" in screen
    assert ra.band("s1") == ra.band("s1") and len({ra.band(f"s{i}") for i in range(30)}) > 3


def test_open_thread_opens_the_thread_being_read(tmp_path, monkeypatch):
    monkeypatch.setattr(ra, "NOW", str(tmp_path / "now.json"))
    monkeypatch.setattr(ra, "RUN", str(tmp_path / "run.jsonl"))
    opened = []
    monkeypatch.setattr(ra.subprocess, "Popen", lambda cmd, **k: opened.append(cmd))
    monkeypatch.setattr(ra, "notify", lambda *a, **k: None)
    monkeypatch.setattr(ra, "has_hyprland", lambda: False)    # no Hyprland: the default browser
    monkeypatch.setattr(ra, "clients", lambda: [])
    monkeypatch.setattr(ra, "log", lambda *a: None)
    monkeypatch.setattr(ra, "THREAD_WINDOW", str(tmp_path / "win.json"))
    assert not ra.open_thread()
    (tmp_path / "now.json").write_text(json.dumps({"url": "https://claude.ai/code/session_01ABC"}))
    assert ra.open_thread() and opened == [["xdg-open", "https://claude.ai/code/session_01ABC"]]


def test_pause_silences_at_once_and_resume_starts_that_sentence_again(tmp_path, monkeypatch):
    """Pause cuts the player off mid-sentence and holds the queue (a reply arriving meanwhile
    waits); Resume says the cut-off sentence again from its start, then carries on."""
    import sys
    import threading
    import time
    import types

    state = tmp_path / "state"
    for name, value in {"STATE": state, "QUEUE": state / "queue", "RUN": state / "last-run.jsonl",
                        "NOW": state / "now.json", "LOCK": state / "worker.lock", "PAUSED": state / "paused",
                        "PIDFILE": state / "worker.pid", "LAST_THREAD": state / "last-thread"}.items():
        monkeypatch.setattr(ra, name, str(value))
    monkeypatch.setattr(ra, "settings", lambda: {**ra.DEFAULTS, "auto_open": False, "announce_thread": False})
    monkeypatch.setattr(ra, "notify", lambda *a, **k: None)
    handlers = {}
    monkeypatch.setattr(ra.signal, "signal", lambda sig, fn: handlers.__setitem__(sig, fn))

    class Audio(_Audio):
        def __init__(self, text):
            super().__init__(int(ra.RATE * 0.4))   # every sentence: 0.4 s
            self.text = text
    np = types.SimpleNamespace(clip=lambda a, lo, hi: a, int16="int16")
    monkeypatch.setitem(sys.modules, "numpy", np)
    _fake_voice(monkeypatch, types.SimpleNamespace(create=lambda text, **k: (Audio(text), ra.RATE)))
    heard = []   # (player number, sentence) in the order handed to a player

    class Player:
        made = 0

        def __init__(self, *a, **k):
            Player.made += 1
            n, self.dead = Player.made, False

            def write(b, me=self, n=n):
                if me.dead:
                    raise BrokenPipeError
            self.stdin = types.SimpleNamespace(write=write, flush=lambda: None, close=lambda: None)
            self.n = n

        def kill(self):
            self.dead = True

        def wait(self, timeout=None):
            return 0
    monkeypatch.setattr(ra.subprocess, "Popen", Player)
    _hand_over_at_once(monkeypatch)
    real_write = ra.Speaker.write

    def spy(self, status, pcm, tries=2):
        heard.append((self.proc.n, status["segments"][status["current"]]["s"]))
        return real_write(self, status, pcm, tries)
    monkeypatch.setattr(ra.Speaker, "write", spy)
    monkeypatch.setattr(ra.os, "kill", lambda pid, sig: handlers[ra.signal.SIGUSR1]())

    ra.enqueue({"source": "A", "segments": ra.segments("One. Two. Three.")})
    worker = threading.Thread(target=ra.worker)
    worker.start()
    while [h for h in heard if h[1] == "Two."] == []:
        time.sleep(0.01)
    monkeypatch.setattr(ra, "worker_pid", lambda: 1)
    assert ra.pause() == "paused"                      # in the middle of "Two."
    ra.enqueue({"source": "B", "segments": ra.segments("Later.")})
    time.sleep(0.6)
    assert ra.read_json(ra.NOW)["paused"] and ra.read_json(ra.NOW)["segments"][1]["s"] == "Two."
    assert [h[1] for h in heard] == ["One.", "Two."]   # nothing more while paused
    assert ra.pause() == "resumed"
    worker.join(timeout=10)

    assert not worker.is_alive()
    assert [h[1] for h in heard] == ["One.", "Two.", "Two.", "Three.", "Later."]
    assert heard[2][0] > heard[1][0]                     # "Two." again, on a fresh player
    assert [i["source"] for i in ra.run_items()] == ["A", "B"]



def test_skip_ends_the_reply_and_goes_on_with_the_next_one_waiting(tmp_path, monkeypatch):
    """Skip silences the reply being read and drops its other sentences; the next reply
    waiting is read at once on a fresh player, and the skipped one stays in the run."""
    import sys
    import threading
    import time
    import types

    state = tmp_path / "state"
    for name, value in {"STATE": state, "QUEUE": state / "queue", "RUN": state / "last-run.jsonl",
                        "NOW": state / "now.json", "LOCK": state / "worker.lock", "PAUSED": state / "paused",
                        "PIDFILE": state / "worker.pid", "LAST_THREAD": state / "last-thread"}.items():
        monkeypatch.setattr(ra, name, str(value))
    monkeypatch.setattr(ra, "settings", lambda: {**ra.DEFAULTS, "auto_open": False, "announce_thread": False})
    monkeypatch.setattr(ra, "notify", lambda *a, **k: None)
    handlers = {}
    monkeypatch.setattr(ra.signal, "signal", lambda sig, fn: handlers.__setitem__(sig, fn))

    class Audio(_Audio):
        def __init__(self, text):
            super().__init__(int(ra.RATE * 0.4))   # every sentence: 0.4 s
            self.text = text
    np = types.SimpleNamespace(clip=lambda a, lo, hi: a, int16="int16")
    monkeypatch.setitem(sys.modules, "numpy", np)
    _fake_voice(monkeypatch, types.SimpleNamespace(create=lambda text, **k: (Audio(text), ra.RATE)))
    heard = []   # (player number, sentence) in the order handed to a player

    class Player:
        made = 0

        def __init__(self, *a, **k):
            Player.made += 1
            n, self.dead = Player.made, False

            def write(b, me=self, n=n):
                if me.dead:
                    raise BrokenPipeError
            self.stdin = types.SimpleNamespace(write=write, flush=lambda: None, close=lambda: None)
            self.n = n

        def kill(self):
            self.dead = True

        def wait(self, timeout=None):
            return 0
    monkeypatch.setattr(ra.subprocess, "Popen", Player)
    _hand_over_at_once(monkeypatch)
    real_write = ra.Speaker.write

    def spy(self, status, pcm, tries=2):
        heard.append((self.proc.n, status["segments"][status["current"]]["s"]))
        return real_write(self, status, pcm, tries)
    monkeypatch.setattr(ra.Speaker, "write", spy)
    monkeypatch.setattr(ra.os, "kill", lambda pid, sig: handlers[sig]())

    ra.enqueue({"source": "A", "segments": ra.segments("One. Two. Three.")})
    worker = threading.Thread(target=ra.worker)
    worker.start()
    while [h for h in heard if h[1] == "Two."] == []:
        time.sleep(0.01)
    monkeypatch.setattr(ra, "worker_pid", lambda: 1)
    ra.enqueue({"source": "B", "segments": ra.segments("Later.")})
    assert ra.skip("test")                                   # in the middle of "Two."
    worker.join(timeout=10)

    assert not worker.is_alive()
    assert [h[1] for h in heard] == ["One.", "Two.", "Later."]
    assert heard[2][0] > heard[1][0]                         # B on a fresh player
    assert [i["source"] for i in ra.run_items()] == ["A", "B"]

def test_the_thread_name_is_drawn_larger_in_kitty_on_two_lines_at_most(monkeypatch):
    now = {"source": "did we add the text to speech that I had on portable AI here for the responses",
           "thread": "s1", "url": "https://claude.ai/code/session_01ABC", "current": 0, "segments": []}
    monkeypatch.delenv("KITTY_WINDOW_ID", raising=False)
    plain = ra.title_band(now, 40, CONF)
    assert "\033]66;" not in "".join(plain)
    monkeypatch.setenv("KITTY_WINDOW_ID", "1")
    big = ra.title_band(now, 40, CONF)
    texts = [l for l in big if "\033]66;s=2;" in l]
    assert len(texts) == 2 and texts[-1].split(";", 2)[2].rstrip("\a\033[0m ").endswith("…")
    assert len(big) == 1 + 2 * 2 + 1                     # pad, 2 large lines of 2 rows each, hint
    assert "\033]66;s=3;" in "".join(ra.title_band(now, 40, {**CONF, "title_size": 3}))


def test_paused_is_shown_in_the_band():
    now = {"source": "A thread", "thread": "s1", "paused": True, "current": 0, "segments": []}
    assert "PAUSED · Super+Alt+P or click resumes" in "".join(ra.title_band(now, 60, CONF))


def test_opening_the_thread_pauses_reading_unless_turned_off(tmp_path, monkeypatch):
    monkeypatch.setattr(ra, "NOW", str(tmp_path / "now.json"))
    monkeypatch.setattr(ra, "PAUSED", str(tmp_path / "paused"))
    (tmp_path / "now.json").write_text(json.dumps({"url": "https://claude.ai/code/session_01ABC"}))
    monkeypatch.setattr(ra.subprocess, "Popen", lambda *a, **k: None)
    monkeypatch.setattr(ra, "worker_pid", lambda: 123)
    monkeypatch.setattr(ra, "has_hyprland", lambda: False)
    monkeypatch.setattr(ra, "clients", lambda: [])
    monkeypatch.setattr(ra, "log", lambda *a: None)
    monkeypatch.setattr(ra, "THREAD_WINDOW", str(tmp_path / "win.json"))
    paused = []
    monkeypatch.setattr(ra, "pause", lambda source="": paused.append(source))
    monkeypatch.setattr(ra, "settings", lambda: {**ra.DEFAULTS})
    ra.open_thread("Super+Alt+O key")
    monkeypatch.setattr(ra, "settings", lambda: {**ra.DEFAULTS, "auto_pause": False})
    ra.open_thread("Super+Alt+O key")
    assert paused == ["opening the thread (Super+Alt+O key)"]


def _relay(title):
    return {"type": "user", "message": {"content": (
        '<relay from="coordinator" session="session_x" current-time="t">\n  The note below...\n  <note>\n'
        f"      Thread: {title}\n      do the thing\n  </note>\n</relay>")}}


def test_the_assistants_thread_line_names_the_thread_and_a_rename_wins(tmp_path, monkeypatch):
    data = _session(tmp_path, monkeypatch, "Remote Control session (from a project)", "cse_01ABC")
    monkeypatch.setattr(ra, "NAMES", str(tmp_path / "names.json"))
    path = data["transcript_path"]
    with open(path, "a") as f:
        f.write("\n" + json.dumps(_relay("Text to speech for responses")))
    assert ra.thread(data)["name"] == "Text to speech for responses"
    with open(path, "a") as f:                       # renamed on claude.ai: the latest line wins
        f.write("\n" + json.dumps(_relay("Read aloud &amp; reader window")))
    assert ra.thread(data)["name"] == "Read aloud & reader window"
    assert ra.prompts(data) == ["Text to speech for the responses please", "which thread am I hearing?"]


def test_the_thread_line_stops_at_the_title_when_the_note_goes_on(tmp_path, monkeypatch):
    data = _session(tmp_path, monkeypatch, "Remote Control session (from a project)", "cse_01ABC")
    monkeypatch.setattr(ra, "NAMES", str(tmp_path / "names.json"))
    with open(data["transcript_path"], "a") as f:
        f.write("\n" + json.dumps(_relay("Fix read aloud after Souko move (continued). This continues an older "
                                         "thread whose device went offline (thread id cmsg_01X).")))
    assert ra.thread(data)["name"] == "Fix read aloud after Souko move (continued)"


def test_a_name_typed_for_a_thread_wins_over_everything(tmp_path, monkeypatch):
    data = _session(tmp_path, monkeypatch, "Souko monitor setup", "session_01XYZ")
    for name in ("NAMES", "NOW", "RUN", "STATE"):
        monkeypatch.setattr(ra, name, str(tmp_path / name.lower()))
    monkeypatch.setattr(ra, "log", lambda *a: None)
    assert not ra.name_thread("Monitors")             # nothing being read, nothing named
    (tmp_path / "now").write_text(json.dumps({"thread": "s1"}))
    assert ra.name_thread("  Monitors   and   displays ")
    assert ra.thread(data)["name"] == "Monitors and displays"
    band = "".join(ra.title_band({"source": "old name", "thread": "s1", "segments": []}, 60, CONF))
    assert "Monitors and displays" in band and "old name" not in band


def test_typing_into_the_reader_never_pauses_opens_or_closes_it():
    """Keyboard focus follows the mouse on Omarchy: words typed while the pointer rests on
    the reader land in it. They used to pause (space), open the thread (o) and close it (q)."""
    typed = "so I want to open the thread now, ok? -- quick +++ test"
    assert ra.reader_input(typed, 24, 80, 4, 78) == (78, [])
    assert ra.reader_input("\x0e", 24, 80, 4, 78) == (78, ["name"])            # Ctrl+N
    assert ra.reader_input("\x1b[<0;10;2M", 24, 80, 4, 78)[1] == ["band"]       # a click on the band
    assert ra.reader_input("\x1b[<0;10;9M", 24, 80, 4, 78)[1] == []             # a click elsewhere
    assert ra.reader_input("\x1b[<64;10;9M", 24, 80, 4, 78)[0] == 83            # wheel still sets opacity


def test_every_pause_and_resume_says_what_asked_for_it(tmp_path, monkeypatch):
    logged = []
    monkeypatch.setattr(ra, "log", logged.append)
    monkeypatch.setattr(ra, "PAUSED", str(tmp_path / "paused"))
    monkeypatch.setattr(ra, "worker_pid", lambda: 99999999)
    monkeypatch.setattr(ra.os, "kill", lambda *a: None)
    ra.pause("dashboard")
    ra.pause("click on the reader band")
    assert [l.split(" [pid ")[0] for l in logged] == ["paused by: dashboard", "resumed by: click on the reader band"]


def test_a_thread_opens_in_one_window_brought_forward_or_replaced(tmp_path, monkeypatch):
    """Pausing by clicking the band again and again never piles up tabs: the same thread's
    window is only brought forward; a different thread replaces the old window."""
    for name in ("NOW", "RUN", "PAUSED", "THREAD_WINDOW"):
        monkeypatch.setattr(ra, name, str(tmp_path / name.lower()))
    monkeypatch.setattr(ra, "has_hyprland", lambda: True)
    monkeypatch.setattr(ra.shutil, "which", lambda cmd: "/usr/bin/" + cmd)
    monkeypatch.setattr(ra, "worker_pid", lambda: None)
    monkeypatch.setattr(ra, "log", lambda *a: None)
    windows = {"0xa": {"address": "0xa"}}                     # the reader, say
    monkeypatch.setattr(ra, "clients", lambda: list(windows.values()))
    dispatched, launched = [], []
    monkeypatch.setattr(ra, "hypr", lambda *a: dispatched.append(a[-1]) or "")

    def popen(cmd, **k):
        launched.append(cmd)
        if cmd[1:3] == [os.path.abspath(ra.__file__), "thread-window"]:   # run the helper in place
            windows["0xnew%d" % len(launched)] = {"address": "0xnew%d" % len(launched)}
            ra.thread_window(cmd[3], set(json.loads(cmd[4])))
    monkeypatch.setattr(ra.subprocess, "Popen", popen)
    monkeypatch.setattr(ra.time, "sleep", lambda s: None)

    def reading(url):
        (tmp_path / "now").write_text(json.dumps({"url": url}))

    reading("https://claude.ai/code/session_A")
    ra.open_thread("click")
    first = ra.read_json(ra.THREAD_WINDOW)
    assert first["url"].endswith("session_A") and first["address"] != "0xa"
    for _ in range(3):                                        # clicked again and again
        ra.open_thread("click")
    assert sum("omarchy-launch-webapp" in c for c in launched) == 1
    assert dispatched[-1] == f'hl.dsp.focus({{ window = "address:{first["address"]}" }})'
    reading("https://claude.ai/code/session_B")               # another thread
    ra.open_thread("click")
    assert f'hl.dsp.window.close({{ window = "address:{first["address"]}" }})' in dispatched
    assert ra.read_json(ra.THREAD_WINDOW)["url"].endswith("session_B")
    assert sum("omarchy-launch-webapp" in c for c in launched) == 2


def test_keys_name_themselves_and_anything_else_names_its_caller(monkeypatch):
    os.environ.setdefault("ADDON", str(HERE))
    assert ra.caller().startswith("command line (from ")
    src = (HERE / "bin" / "hypr_keys.py").read_text()
    assert '" --open-thread", " --pause"' in src and '" key"' in src


def test_the_rename_editor_starts_with_the_name_and_enter_saves_esc_cancels():
    def run(keys, initial="did we add the text…"):
        keys = list(keys)
        return ra.edit_line(lambda: keys.pop(0) if keys else None, lambda p, t: None, "Name: ", initial)
    assert run("\r") == "did we add the text…"                                  # Enter keeps it
    assert run("\x15Text to speech for responses\r") == "Text to speech for responses"
    assert run("\x7f\x7f\x7f\x7fX\r", "abcdef") == "abX"
    assert run("abc\x1b") is None                                               # Esc cancels


def test_rename_works_on_the_last_thread_when_nothing_is_read(tmp_path, monkeypatch):
    for name in ("NOW", "RUN", "NAMES"):
        monkeypatch.setattr(ra, name, str(tmp_path / name.lower()))
    (tmp_path / "run").write_text(json.dumps({"source": "first message", "thread": "s9"}) + "\n")
    assert ra.current_thread() == ("s9", "first message")
    (tmp_path / "names").write_text(json.dumps({"s9": "Monitors"}))
    assert ra.current_thread() == ("s9", "Monitors")


def test_the_hints_show_the_rename_key():
    assert "N rename" in ra.footer(CONF, 120)
    now = {"source": "A", "thread": "s1", "url": "https://claude.ai/code/session_1", "segments": []}
    assert "Super+Alt+N rename" in "".join(ra.title_band(now, 120, CONF))


def test_the_rename_line_never_wraps_however_long_the_name():
    """A line wider than the reader wrapped, and every Backspace left one more copy behind."""
    import re as _re
    prompt = "Thread name (Enter saves, Esc cancels): "
    for cols, text in ((60, "did we add the text to speech that I had on portable AI here"), (30, "x" * 200), (90, "short")):
        visible = _re.sub(r"\x1b\[[0-9;]*m", "", ra.prompt_line(prompt, text, cols))
        assert len(visible) < cols
        assert visible.endswith(text[-5:])               # the end, where the typing is, stays in view


def test_stop_keeps_the_replies_that_were_waiting_for_repeat(tmp_path, monkeypatch):
    for name in ("QUEUE", "RUN", "PAUSED", "PIDFILE", "STATE"):
        monkeypatch.setattr(ra, name, str(tmp_path / name.lower()))
    monkeypatch.setattr(ra.subprocess, "Popen", lambda *a, **k: None)
    (tmp_path / "run").write_text(json.dumps({"source": "A", "segments": []}) + "\n")
    ra.enqueue({"source": "B", "segments": []})
    ra.enqueue({"source": "C", "segments": []})
    ra.stop("test")
    assert ra.queued() == []
    assert [i["source"] for i in ra.run_items()] == ["A", "B", "C"]


MONITORS = [  # Souko after the 2026-10-21 reboot (scale 1.6: 3840x2160 shows as 2400x1350)
    {"x": 3327, "y": 3568, "width": 3840, "height": 2160, "scale": 1.6},
    {"x": 5727, "y": 2218, "width": 3840, "height": 2160, "scale": 1.6},
    {"x": 6171, "y": 3464, "width": 3840, "height": 2160, "scale": 1.6},
]


def test_a_saved_spot_below_every_screen_is_not_used():
    """The monitors came back arranged differently after a reboot; the saved spot (y 5407)
    was below the bottom of every screen, so the reader opened where no one could see it."""
    assert ra.fit_on_screen(3780, 5407, 771, 639, MONITORS) is None


def test_a_spot_hanging_off_an_edge_is_pulled_back_onto_its_monitor():
    x, y, w, h = ra.fit_on_screen(5300, 4400, 771, 639, MONITORS)    # centre on the first, bottom cut off
    assert (w, h) == (771, 639) and y + h <= 3568 + 1350 and x + w <= 3327 + 2400
    assert ra.fit_on_screen(4000, 4000, 771, 639, MONITORS) == (4000, 4000, 771, 639)   # fine as it is


DANTE, HDMI = "dante_tx", "alsa_output.pci-0000_02_00.1.hdmi-stereo"
ARCTIS = "alsa_output.usb-SteelSeries_Arctis_Nova_Pro_Wireless-00.analog-stereo"


def _with(outputs, name, **change):
    return [{**s, **change} if s["name"] == name else s for s in outputs]


def test_the_outputs_come_from_pw_dump_with_the_default_and_its_error():
    outputs = SINKS(SAMPLE)
    assert [s["name"] for s in outputs] == [DANTE, HDMI, ARCTIS]          # sinks only, no sources
    dante, hdmi, arctis = outputs
    assert dante["default"] and dante["state"] == "error" and dante["label"] == "Dante"
    assert dante["error"] == "Start error: Connection timed out"
    assert hdmi["hdmi"] and not hdmi["usb"] and arctis["usb"] and arctis["label"] == "Arctis Nova Pro Wireless"


def test_a_broken_default_output_falls_back_to_a_headset_before_hdmi():
    outputs = SINKS(SAMPLE)
    sink, why = ra.pick_output(outputs)
    assert sink["name"] == ARCTIS and why == "Dante is in error (Start error: Connection timed out)"
    assert ra.pick_output(outputs, fallback=HDMI)[0]["name"] == HDMI       # the setting is honoured
    broken_hdmi = _with(outputs, HDMI, state="error")
    assert ra.pick_output(broken_hdmi, fallback=HDMI)[0]["name"] == ARCTIS  # ... while it works
    assert ra.pick_output(outputs, fallback="gone")[0]["name"] == ARCTIS
    healthy = _with(outputs, DANTE, state="suspended", error="")
    assert ra.pick_output(healthy) == (None, "default")                    # a working default is used
    assert ra.pick_output(healthy, avoid={DANTE})[0]["name"] == ARCTIS     # ... unless it took no audio
    assert ra.pick_output([s for s in outputs if not s["default"]])[1] == "no default output"
    assert ra.pick_output([]) == (None, "default")                         # no pw-dump: try the default
    assert ra.pick_output([], avoid={"default"}) == (None, "none")         # ... once, not after a stall


def test_the_output_setting_keeps_the_voice_when_a_stream_takes_the_default():
    outputs = _with(SINKS(SAMPLE), DANTE, state="suspended", error="", default=False)
    outputs = _with(outputs, HDMI, default=True)                           # a game stream's speaker
    assert ra.pick_output(outputs, preferred=DANTE) == (outputs[0], "the output setting")
    assert ra.pick_output(outputs, preferred=HDMI) == (None, "default")    # already the default
    assert ra.pick_output(outputs, avoid={DANTE}, preferred=DANTE) == (None, "default")
    assert ra.pick_output(SINKS(SAMPLE), preferred=DANTE)[0]["name"] == ARCTIS   # broken: fall back
    assert ra.pick_output(outputs, preferred="gone") == (None, "default")


def test_with_no_working_output_there_is_nothing_to_play_on():
    outputs = [{**s, "state": "error"} for s in SINKS(SAMPLE)]
    assert ra.pick_output(outputs) == (None, "none")
    assert ra.pick_output(SINKS(SAMPLE), avoid={ARCTIS, HDMI}) == (None, "none")


def test_status_shows_the_output_in_use_and_any_in_error(tmp_path, monkeypatch):
    monkeypatch.setattr(ra, "NOW", str(tmp_path / "now.json"))
    monkeypatch.setattr(ra, "QUEUE", str(tmp_path / "queue"))
    monkeypatch.setattr(ra, "settings", lambda: dict(ra.DEFAULTS))
    s = ra.status(SINKS(SAMPLE))
    assert s["output"] == "Arctis Nova Pro Wireless" and s["output_why"].startswith("Dante is in error")
    assert s["outputs_in_error"] == ["Dante: Start error: Connection timed out"]
    assert ra.status([])["output"] == "default" and ra.status([])["outputs_in_error"] == []


def _real_players(monkeypatch, deaf):
    """pw-cat stand-ins that are real processes: `sleep` never reads its pipe (an output that
    takes no audio), `cat` takes it all. deaf(cmd) says which one a command line gets."""
    real, made = subprocess.Popen, []

    def popen(cmd, **k):
        if cmd[0] != "pw-cat":
            return real(["true"])
        p = real(["sleep", "30"] if deaf(cmd) else ["cat"], stdin=subprocess.PIPE,
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        made.append((cmd, p))
        return p
    monkeypatch.setattr(ra.subprocess, "Popen", popen)
    return made


def _speaker_env(tmp_path, monkeypatch, outputs):
    for name, value in {"STATE": tmp_path, "PAUSED": tmp_path / "paused", "NOW": tmp_path / "now.json",
                        "QUEUE": tmp_path / "queue"}.items():
        monkeypatch.setattr(ra, name, str(value))
    monkeypatch.setattr(ra, "STALL", 0.5)
    monkeypatch.setattr(ra, "sinks", lambda dump=None: outputs)
    told = []
    monkeypatch.setattr(ra, "notify", lambda msg, *a: told.append(msg))
    return told


class _Pcm(bytes):
    def tobytes(self):
        return bytes(self)


def _in_thread(fn):
    """Run fn; fail (instead of hanging the tests) if it doesn't return within 15 s."""
    box = {}

    def run():
        try:
            box["value"] = fn()
        except Exception as e:  # noqa: BLE001 - handed back to the test
            box["error"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(15)
    assert not t.is_alive(), "hung"
    if "error" in box:
        raise box["error"]
    return box.get("value")


def test_a_player_that_takes_no_audio_is_dropped_and_the_sentence_said_again_elsewhere(tmp_path, monkeypatch):
    """What happened with Dante: pw-cat took no audio, its pipe filled, the reader hung for good."""
    healthy = _with(SINKS(SAMPLE), DANTE, state="suspended", error="")   # looks fine, plays nothing
    told = _speaker_env(tmp_path, monkeypatch, healthy)
    made = _real_players(monkeypatch, deaf=lambda cmd: "--target" not in cmd)   # the default is dead
    speaker = ra.Speaker()
    status = {"segments": [{"s": "Hello.", "nl": True}], "current": 0}
    _in_thread(lambda: speaker.write(status, _Pcm(b"\0" * 400_000)))   # more than a pipe holds

    (first_cmd, first), (second_cmd, second) = made
    assert "--target" not in first_cmd and first.poll() is not None      # killed and reaped
    assert second_cmd[second_cmd.index("--target") + 1] == ARCTIS
    assert told == ["Dante output isn't working. Reading on Arctis Nova Pro Wireless instead."]
    log = (tmp_path / "read-aloud.log").read_text()
    assert "player stalled on dante_tx" in log and "reading on Arctis Nova Pro Wireless" in log
    _in_thread(speaker.close)
    assert second.poll() is not None


def test_a_short_last_sentence_left_in_a_dead_players_pipe_is_said_again(tmp_path, monkeypatch):
    healthy = _with(SINKS(SAMPLE), DANTE, state="suspended", error="")
    _speaker_env(tmp_path, monkeypatch, healthy)
    made = _real_players(monkeypatch, deaf=lambda cmd: "--target" not in cmd)
    speaker = ra.Speaker()
    _in_thread(lambda: speaker.write({"segments": [{"s": "Hi.", "nl": True}], "current": 0}, _Pcm(b"\0" * 4800)))
    assert len(made) == 1                                                  # it fitted in the pipe
    _in_thread(lambda: [time.sleep(0.05) for _ in iter(speaker.busy, False)])
    assert len(made) == 2 and "--target" in made[1][0] and made[0][1].poll() is not None
    _in_thread(speaker.close)


def test_with_no_output_left_the_run_stops_and_is_kept_for_repeat(tmp_path, monkeypatch):
    import sys
    import types
    broken = [{**s, "state": "error"} for s in SINKS(SAMPLE)]
    state = tmp_path / "state"
    for name, value in {"STATE": state, "QUEUE": state / "queue", "RUN": state / "last-run.jsonl",
                        "NOW": state / "now.json", "LOCK": state / "worker.lock", "PAUSED": state / "paused",
                        "PIDFILE": state / "worker.pid", "LAST_THREAD": state / "last-thread"}.items():
        monkeypatch.setattr(ra, name, str(value))
    monkeypatch.setattr(ra, "settings", lambda: {**ra.DEFAULTS, "auto_open": False})
    monkeypatch.setattr(ra, "sinks", lambda dump=None: broken)
    told = []
    monkeypatch.setattr(ra, "notify", lambda msg, *a: told.append(msg))
    monkeypatch.setattr(ra.signal, "signal", lambda *a: None)
    monkeypatch.setitem(sys.modules, "numpy", types.SimpleNamespace())
    _fake_voice(monkeypatch, None)
    made = _real_players(monkeypatch, deaf=lambda cmd: False)
    ra.enqueue({"source": "A", "segments": ra.segments("One.")})
    ra.enqueue({"source": "B", "segments": ra.segments("Two.")})
    _in_thread(ra.worker)

    assert made == [] and told == ["No working audio output"]
    assert ra.queued() == [] and not os.path.exists(ra.NOW) and not os.path.exists(ra.PIDFILE)
    assert [i["source"] for i in ra.run_items()] == ["A", "B"]   # kept: Repeat reads them
    log = (state / "read-aloud.log").read_text()
    assert "no working audio output (Dante Start error" in log and "reading stopped" in log


def test_close_never_waits_forever_on_a_stuck_player(tmp_path, monkeypatch):
    _speaker_env(tmp_path, monkeypatch, [])
    made = _real_players(monkeypatch, deaf=lambda cmd: True)
    speaker = ra.Speaker()
    _in_thread(speaker.close)                       # stdin closed, `sleep` ignores it: killed
    assert made[0][1].poll() is not None


def test_a_stall_while_pipewire_does_not_answer_stops_instead_of_looping(tmp_path, monkeypatch):
    """Seen for real: Dante's driver blocked PipeWire, the headset player stalled too, pw-dump stopped
    answering, and the default was tried again and again, a new stalled player every 10 s."""
    answers = [SINKS(SAMPLE)]                        # the first look works, then PipeWire is stuck
    told = _speaker_env(tmp_path, monkeypatch, [])
    monkeypatch.setattr(ra, "sinks", lambda dump=None: answers.pop() if answers else [])
    made = _real_players(monkeypatch, deaf=lambda cmd: True)
    speaker = ra.Speaker()
    with pytest.raises(ra.NoOutput):
        _in_thread(lambda: speaker.write({"segments": [{"s": "Hello.", "nl": True}], "current": 0},
                                         _Pcm(b"\0" * 400_000)))
    assert len(made) == 1 and made[0][1].poll() is not None   # one player, killed: no retry loop
    assert told[-1] == "No working audio output"
    assert "PipeWire lists no outputs or does not answer" in (tmp_path / "read-aloud.log").read_text()


def test_the_voice_uses_its_measured_cores_without_busy_waiting_at_low_priority(monkeypatch):
    """Seen on Souko: onnxruntime's defaults kept about 25 of 32 cores busy and froze the PC."""
    _fake_voice(monkeypatch, "voice")
    monkeypatch.delenv("ONNX_PROVIDER", raising=False)
    niced, ran = [], []
    monkeypatch.setattr(ra.os, "nice", lambda n: niced.append(n) or 0)
    monkeypatch.setattr(ra.subprocess, "run", lambda cmd, **k: ran.append(cmd))
    real_open, grouped = open, []

    def fake_open(path, *a, **k):
        if path == "/proc/self/autogroup":
            grouped.append(path)
            return real_open(os.devnull, *a, **k)
        return real_open(path, *a, **k)
    monkeypatch.setattr("builtins.open", fake_open)
    monkeypatch.setattr(ra, "lower_priority", LOWER_PRIORITY)
    monkeypatch.setattr(ra, "log", lambda event: None)
    assert ra.voice_engine({**ra.DEFAULTS}) == "voice"
    (path, opts, providers), = _Session.made
    assert path.endswith("kokoro-v1.0.onnx") and providers == ["CPUExecutionProvider"]
    assert opts.intra_op_num_threads == 4 and opts.inter_op_num_threads == 1
    assert opts.config == {"session.intra_op.allow_spinning": "0", "session.inter_op.allow_spinning": "0"}
    assert ra.NICE in niced and 19 not in niced   # nice 10: a busy PC can't starve the voice
    assert ran[0][:2] == ["ionice", "-c3"] and grouped == ["/proc/self/autogroup"]


def test_never_more_than_half_the_physical_cores():
    assert [ra.thread_steps(p) for p in (1, 2, 4, 6, 8, 16)] == [
        [1], [1], [1, 2], [1, 2, 3], [1, 2, 4], [1, 2, 4, 8]]


def test_cores_counts_hyperthreads_once_and_only_cpus_the_worker_may_use(monkeypatch):
    monkeypatch.setattr(ra.os, "sched_getaffinity", lambda pid: {0, 1, 2, 3})   # taskset / container
    siblings = {0: "0,2", 1: "1,3", 2: "0,2", 3: "1,3"}
    real_open = open
    monkeypatch.setattr("builtins.open", lambda path, *a, **k: __import__("io").StringIO(
        siblings[int(path.split("cpu")[2].split("/")[0])]) if "thread_siblings_list" in str(path) else real_open(path, *a, **k))
    assert ra.cores() == (4, 2)


def _machine(physical, cpu="Test CPU"):
    return {"cpu": cpu, "physical": physical, "logical": physical * 2, "onnxruntime": "1.31.0",
            "providers": ["CPUExecutionProvider"]}


def _calibrate_env(tmp_path, monkeypatch):
    monkeypatch.setattr(ra, "STATE", str(tmp_path))
    monkeypatch.setattr(ra, "CALIBRATION", str(tmp_path / "calibration.json"))
    logged = []
    monkeypatch.setattr(ra, "log", logged.append)
    return logged


@pytest.mark.parametrize("physical,timings,threads,tried", [
    # (times faster than speech, first sentence in s) per thread count
    (16, {1: (3.3, 1.5), 2: (5.1, 0.9), 4: (7.9, 0.55), 8: (9.0, 0.4)}, 4, [1, 2, 4]),   # Souko-like: both met at 4
    (16, {1: (6.0, 0.5)}, 1, [1]),                                    # a fast computer: 1 is enough; stops there
    (16, {1: (3.0, 1.2), 2: (6.0, 0.7), 4: (6.5, 0.65), 8: (6.6, 0.64)}, 8, [1, 2, 4, 8]),   # none starts soon enough: the soonest
    (8, {1: (1.0, 3.0), 2: (1.9, 1.6), 4: (2.6, 1.2)}, 4, [1, 2, 4]),  # slow: the best within the cap
    (4, {1: (5.5, 0.8), 2: (5.2, 0.8)}, 1, [1, 2]),                   # a tie on the first sentence: the faster
    (2, {1: (2.5, 1.0)}, 1, [1]),                                     # 2 cores: never more than 1
])
def test_calibration_picks_the_fewest_threads_that_start_soon_and_keep_ahead(tmp_path, monkeypatch, physical, timings, threads, tried):
    _calibrate_env(tmp_path, monkeypatch)
    asked = []
    cal = ra.calibrate(CONF, measure=lambda t, p, c: asked.append(t) or timings[t], here=_machine(physical))
    assert cal["threads"] == threads and asked == tried and not cal["too_slow"]
    assert cal["first_sentence_s"] == timings[threads][1] and cal["rule"] == ra.RULE
    saved = json.loads((tmp_path / "calibration.json").read_text())
    assert saved["threads"] == threads and saved["first_sentence_s"] == timings[threads][1]
    assert f"first sentence in {timings[threads][1]} s" in ra.voice_status()


def test_a_computer_too_slow_for_the_voice_is_said_plainly(tmp_path, monkeypatch):
    logged = _calibrate_env(tmp_path, monkeypatch)
    cal = ra.calibrate(CONF, measure=lambda t, p, c: {1: (0.6, 4.0), 2: (1.1, 2.4)}[t], here=_machine(4))
    assert cal["threads"] == 2 and cal["too_slow"]
    assert "too slow to read without gaps" in logged[-1]
    assert ra.voice_status().startswith("This computer is too slow for the local voice to read without gaps")


def test_the_calibration_is_redone_when_the_machine_or_the_rule_changed(tmp_path, monkeypatch):
    _calibrate_env(tmp_path, monkeypatch)
    here = [_machine(16)]
    monkeypatch.setattr(ra, "machine", lambda conf: here[0])
    runs = []
    measure = lambda t, p, c: runs.append(t) or (6.0, 0.5)
    assert ra.calibration(CONF, measure)["threads"] == 1 and ra.calibration(CONF, measure)["threads"] == 1
    assert runs == [1]                                   # saved: not timed again
    here[0] = _machine(8, cpu="Another CPU")             # moved to another computer
    ra.calibration(CONF, measure)
    assert runs == [1, 1]
    old = {**json.loads((tmp_path / "calibration.json").read_text()), "rule": None}   # made by 0.10.0
    ra.write_json(ra.CALIBRATION, old)
    ra.calibration(CONF, measure)
    assert runs == [1, 1, 1]


def test_many_gaps_in_a_run_give_the_next_run_one_more_step(tmp_path, monkeypatch):
    logged = _calibrate_env(tmp_path, monkeypatch)
    ra.write_json(ra.CALIBRATION, {**_machine(8), "threads": 1, "speed": 3.2})
    assert [ra.step_up(CONF), ra.step_up(CONF), ra.step_up(CONF)] == [2, 4, None]   # cap: half of 8
    assert json.loads((tmp_path / "calibration.json").read_text())["threads"] == 4
    assert "4 threads from the next run" in logged[-1]
    ra.write_json(ra.CALIBRATION, {**_machine(8), "threads": 1, "speed": 3.2})
    assert ra.step_up({**CONF, "cpu_threads": "3"}) is None   # a number set by hand is left alone


def test_a_number_in_cpu_threads_overrides_the_measurement(monkeypatch):
    _fake_voice(monkeypatch, "voice")
    monkeypatch.setattr(ra, "log", lambda event: None)
    monkeypatch.setattr(ra, "cores", lambda: (8, 4))
    monkeypatch.setattr(ra, "calibration", lambda *a, **k: pytest.fail("not measured when set"))
    for asked, used in (("2", 2), ("64", 8), (3, 3)):
        _Session.made = []
        ra.voice_engine({**ra.DEFAULTS, "cpu_threads": asked, "low_priority": False})
        assert _Session.made[0][1].intra_op_num_threads == used
    assert ra.auto_threads({"cpu_threads": "auto"}) and ra.auto_threads({"cpu_threads": "0"})


def test_a_gpu_is_used_when_onnxruntime_offers_one_with_the_cpu_after(monkeypatch):
    monkeypatch.delenv("ONNX_PROVIDER", raising=False)
    cpu_only = ["AzureExecutionProvider", "CPUExecutionProvider"]
    cuda = ["CUDAExecutionProvider", *cpu_only]
    assert ra.providers(CONF, cpu_only) == ["CPUExecutionProvider"]
    assert ra.providers(CONF, cuda) == ["CUDAExecutionProvider", "CPUExecutionProvider"]
    assert ra.providers({**CONF, "use_gpu": "no"}, cuda) == ["CPUExecutionProvider"]
    monkeypatch.setenv("ONNX_PROVIDER", "ROCMExecutionProvider")
    assert ra.providers(CONF, cuda) == ["ROCMExecutionProvider"]


def test_low_memory_is_logged(monkeypatch):
    _fake_voice(monkeypatch, "voice")
    logged = []
    monkeypatch.setattr(ra, "log", logged.append)
    monkeypatch.setattr(ra, "free_memory_mb", lambda: 900)
    ra.voice_engine({**ra.DEFAULTS, "low_priority": False})
    assert any(l.startswith("low memory: 900 MB") for l in logged)


def test_low_priority_off_leaves_priority_alone(monkeypatch):
    _fake_voice(monkeypatch, "voice")
    called = []
    monkeypatch.setattr(ra, "lower_priority", lambda: called.append(1))
    monkeypatch.setattr(ra, "log", lambda event: None)
    ra.voice_engine({**ra.DEFAULTS, "low_priority": False})
    assert called == []


def test_a_gap_while_the_voice_makes_the_next_sentence_is_logged(tmp_path, monkeypatch):
    """Silences that are not pauses: the next sentence wasn't ready (a long one, a busy PC)."""
    state = tmp_path / "state"
    for name, value in {"STATE": state, "QUEUE": state / "queue", "RUN": state / "last-run.jsonl",
                        "NOW": state / "now.json", "LOCK": state / "worker.lock", "PAUSED": state / "paused",
                        "PIDFILE": state / "worker.pid", "CONFIG": tmp_path / "none.json"}.items():
        monkeypatch.setattr(ra, name, str(value))
    monkeypatch.setattr(ra, "settings", lambda: {**ra.DEFAULTS, "auto_open": False})
    monkeypatch.setattr(ra, "notify", lambda *a, **k: None)
    monkeypatch.setattr(ra.signal, "signal", lambda *a: None)
    monkeypatch.setitem(sys.modules, "numpy", types.SimpleNamespace(clip=lambda a, lo, hi: a, int16="int16"))

    def create(text, **k):
        if text.startswith("Slow"):
            time.sleep(0.6)
        return _Audio(int(ra.RATE * 0.05)), ra.RATE   # every sentence plays 0.05 s
    _fake_voice(monkeypatch, types.SimpleNamespace(create=create))

    class Player:
        def __init__(self, *a, **k):
            self.stdin = types.SimpleNamespace(write=lambda b: None, flush=lambda: None, close=lambda: None)

        def wait(self):
            return 0
    monkeypatch.setattr(ra.subprocess, "Popen", Player)
    _hand_over_at_once(monkeypatch)
    ra.enqueue({"source": "A", "segments": ra.segments("Quick one. Slow and long one here.")})
    _in_thread(ra.worker)

    log = (state / "read-aloud.log").read_text()
    assert "voice behind: 0." in log and "s of silence before sentence 2 of 2 (23 characters)" in log
    assert "sentence 1 of 2" not in log


def test_every_pause_says_who_asked_and_an_unknown_one_is_logged(tmp_path, monkeypatch):
    logged = []
    monkeypatch.setattr(ra, "log", logged.append)
    monkeypatch.setattr(ra, "worker_pid", lambda: 999999999)   # no such process: the signal goes nowhere
    monkeypatch.setattr(ra, "caller", lambda: "command line (from bash < claude)")
    assert ra.pause("dashboard") == "paused"
    assert open(ra.PAUSED).read().startswith("dashboard [pid ")
    assert logged[-1].startswith("paused by: dashboard [pid ") and logged[-1].endswith("(from bash < claude)]")
    ra.pause("Super+Alt+P key")
    assert logged[-1].startswith("resumed by: Super+Alt+P key [pid ")

    open(ra.PAUSED, "w").close()                    # made by something else, saying nothing
    speaker = ra.Speaker.__new__(ra.Speaker)
    speaker.skipping, speaker.last, speaker.until, speaker.proc = False, None, 0, None
    monkeypatch.setattr(speaker, "cut", lambda: os.remove(ra.PAUSED), raising=False)   # resumes at once
    monkeypatch.setattr(speaker, "start", lambda: None, raising=False)
    speaker.hold()
    assert "paused by: unknown" in logged[-1]


def _thread_turn(tmp_path, posted):
    """A claude.ai project thread's transcript: its own text is never shown, only what it posts."""
    post = lambda text: {"type": "tool_use", "name": "mcp__hearthbot__post_message", "input": {"text": text}}
    lines = [{"type": "user", "message": {"content": "<wake><message id='m1'>Fix the read aloud</message></wake>"}},
             {"type": "assistant", "message": {"content": [{"type": "text", "text": "Old turn thinking."}, post("Old reply.")]}},
             {"type": "user", "message": {"content": "<wake><message id='m2'>is it fixed?</message></wake>"}},
             {"type": "assistant", "message": {"content": [{"type": "text", "text": "Let me check the log."}]}},
             {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}},
             {"type": "user", "isMeta": True, "message": {"content": "<system-reminder>say something</system-reminder>"}},
             {"type": "assistant", "message": {"content": [post(p) for p in posted] or
                                                [{"type": "tool_use", "name": "mcp__hearthbot__no_reply_needed", "input": {}}]}}]
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("\n".join(json.dumps(l) for l in lines))
    return {"session_id": "s1", "transcript_path": str(transcript), "cwd": "/home/u/code",
            "last_assistant_message": "Let me check the log."}


def test_a_project_thread_is_read_from_what_it_posted_this_turn(tmp_path):
    assert ra.reply_text(_thread_turn(tmp_path, ["It is fixed.", "Test played."])) == "It is fixed.\n\nTest played."
    assert ra.reply_text(_thread_turn(tmp_path, [])) == ""          # posted nothing: nothing read
    plain = {"transcript_path": str(tmp_path / "missing.jsonl"), "last_assistant_message": "Done."}
    assert ra.reply_text(plain) == "Done."                          # any other session: its last text


def test_a_refused_post_that_was_sent_again_is_read_once(tmp_path):
    data = _thread_turn(tmp_path, [])
    post = lambda i: {"type": "tool_use", "id": i, "name": "mcp__hearthbot__post_message", "input": {"text": "The plan is ready."}}
    with open(data["transcript_path"], "a") as f:
        for line in ({"type": "assistant", "message": {"content": [post("a")]}},
                     {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a", "is_error": True}]}},
                     {"type": "assistant", "message": {"content": [post("b")]}},
                     {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "b"}]}}):
            f.write("\n" + json.dumps(line))
    assert ra.reply_text(data) == "The plan is ready."


def test_forward_to_ha_says_the_reply_through_hisho(tmp_path, monkeypatch):
    calls = []

    class _Proc:
        def __init__(self, args, **kw):
            self.args, self.stdin, self.sent = args, self, b""
            if args[0] == "sh":   # a workstation: the reply waits in a file
                self.args, self.sent = [*args[:3], "~/.local/bin/say-it --queue"], open(args[3], "rb").read()
            calls.append(self)

        def write(self, b):
            self.sent += b

        def close(self):
            pass

    monkeypatch.setattr(ra.subprocess, "Popen", _Proc)
    monkeypatch.setattr(ra, "DESKTOP_SESSIONS", str(tmp_path / "none"))
    monkeypatch.setattr(ra, "NAMES", str(tmp_path / "names.json"))
    monkeypatch.setattr(ra, "STATE", str(tmp_path / "state"))
    monkeypatch.setattr(ra, "HA_TARGET", str(tmp_path / "state" / "ha-target"))
    monkeypatch.setattr(ra, "LAST_HA_THREAD", str(tmp_path / "state" / "last-ha-thread"))
    ra.forward("souko,ha,kihon:ha", _thread_turn(tmp_path, ["It is fixed. Tests pass."]))
    assert calls[0].args[-1] == "~/.local/bin/say-it --queue"
    assert [c.args[-2:] for c in calls[1:]] == [["ha-say", c.args[-1]] for c in calls[1:]] and len(calls) == 3
    said, queued = [], []
    monkeypatch.setattr(ra.subprocess, "run", lambda args, **kw: said.append((args, kw["input"])))
    monkeypatch.setattr(ra, "enqueue", queued.append)
    monkeypatch.setattr(ra, "MUTE", str(tmp_path / "state" / "muted"))
    for c in calls[1:]:
        ra.ha_say_reply(c.args[-1])
    # "ha": this machine's own reader sends it (so pause, skip, stop and repeat work), "From:" added there
    assert [q["segments"] for q in queued] == [[{"s": "It is fixed.", "nl": True}, {"s": "Tests pass.", "nl": False}]]
    assert queued[0]["source"] == "Fix the read aloud" and queued[0]["thread"]
    # "HOST:ha": a sentence at a time through HOST's Hisho, a new thread announced first, the last without --more
    assert [s[1] for s in said] == [b"From: Fix the read aloud.", b"It is fixed.", b"Tests pass."]
    assert said[0][0][:5] == ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4"] and "kihon" in said[0][0]
    assert "--more" in said[1][0][-1] and "--more" not in said[2][0][-1]
    assert open(ra.HA_TARGET).read() == "kihon:ha"          # repeat now asks Home Assistant
    calls.clear()
    assert ra.ha_repeat() and calls[0].args[-1] == "~/.local/bin/hisho home-assistant say --repeat"
    os.remove(ra.HA_TARGET)
    assert not ra.ha_repeat()


def test_a_channel_thread_is_read_from_what_it_posted_to_the_channel(tmp_path):
    data = _thread_turn(tmp_path, [])
    send = lambda msg, **kw: {"type": "tool_use", "name": "mcp__claude-code-remote__send_message",
                              "input": {"session_id": "@parent", "message": msg, **kw}}
    with open(data["transcript_path"], "a") as f:
        f.write("\n" + json.dumps({"type": "assistant", "message": {"content": [
            send("Batch\n\u2731 step", visibility="posted_to_shared_channel", live_status="update"),
            send("Note for the coordinator.", visibility="sent_to_shared_agent"),
            send("PR 73 is ready.", visibility="posted_to_shared_channel")]}}))
    assert ra.reply_text(data) == "PR 73 is ready."


def test_forward_sends_the_reply_to_the_workstation_and_queue_reads_it_there(tmp_path, monkeypatch):
    sent = {}

    class _Ssh:
        def __init__(self, args, **kw):
            sent["args"] = args
            sent["item"] = json.load(open(args[-1]))   # the reply waits in a file the shell hands to ssh
            self.stdin = self

        def write(self, b):
            pass

        def close(self):
            pass

    monkeypatch.setattr(ra.subprocess, "Popen", _Ssh)
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "sdk-cli")
    ra.forward("souko", {"transcript_path": str(tmp_path / "missing.jsonl"), "last_assistant_message": '{"rating": "good"}'})
    assert not sent                                                 # a scripted claude -p run: never read
    monkeypatch.setattr(ra, "DESKTOP_SESSIONS", str(tmp_path / "none"))
    monkeypatch.setattr(ra, "NAMES", str(tmp_path / "names.json"))
    ra.forward("souko", _thread_turn(tmp_path, ["It is fixed."]))
    assert sent["args"][:2] == ["sh", "-c"] and "souko '~/.local/bin/say-it --queue'" in sent["args"][2]
    ra.forward("hashira-kocho-main|souko", _thread_turn(tmp_path, ["It is fixed."]))
    assert sent["args"][2].index("hashira-kocho-main") < sent["args"][2].index("|| ssh") < sent["args"][2].index("souko")
    assert sent["item"]["source"] == "Fix the read aloud" and sent["item"]["asked"] == "is it fixed?"
    assert [s["s"] for s in sent["item"]["segments"]] == ["It is fixed."]

    queued = []
    monkeypatch.setattr(ra, "enqueue", queued.append)
    monkeypatch.setattr(ra, "MUTE", str(tmp_path / "muted"))
    assert ra.queue_item(sent["item"]) and queued[0]["segments"] == sent["item"]["segments"]
    assert not ra.queue_item({"segments": "not a list"})
    (tmp_path / "muted").touch()
    assert not ra.queue_item(sent["item"])                          # muted on the workstation: not read


def test_a_thread_on_a_machine_without_the_desktop_app_still_opens_on_claude_ai(tmp_path, monkeypatch):
    monkeypatch.setattr(ra, "DESKTOP_SESSIONS", str(tmp_path / "none"))
    monkeypatch.setattr(ra, "NAMES", str(tmp_path / "names.json"))
    monkeypatch.setattr(ra, "CLI_SESSIONS", str(tmp_path / "sessions"))
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions" / "579.json").write_text(json.dumps({"sessionId": "s1", "bridgeSessionId": "session_01K"}))
    assert ra.thread(_thread_turn(tmp_path, ["Done."]))["url"] == "https://claude.ai/code/session_01K"


def test_the_reader_does_not_open_by_itself_over_a_fullscreen_game(monkeypatch):
    monkeypatch.setattr(ra, "has_hyprland", lambda: True)
    monkeypatch.setattr(ra, "log", lambda *a: None)
    looked = []
    monkeypatch.setattr(ra, "clients", lambda: looked.append(1) or [])
    monkeypatch.setattr(ra.subprocess, "Popen", lambda *a, **k: pytest.fail("reader launched over a game"))
    monkeypatch.setattr(ra, "hypr", lambda *a: json.dumps({"class": "steam_app_1", "fullscreen": 2}))
    ra.open_reader(auto=True)
    assert not looked
    monkeypatch.setattr(ra, "hypr", lambda *a: json.dumps({"class": "kitty", "fullscreen": 0}))
    assert not ra.fullscreen_focused()
    monkeypatch.setattr(ra, "hypr", lambda *a: "")
    assert not ra.fullscreen_focused()


def test_the_reader_does_not_open_by_itself_while_a_speaker_screen_shows_the_words(monkeypatch):
    monkeypatch.setattr(ra, "has_hyprland", lambda: True)
    monkeypatch.setattr(ra, "log", lambda *a: None)
    monkeypatch.setattr(ra, "hypr", lambda *a: json.dumps({"class": "kitty", "fullscreen": 0}))
    monkeypatch.setattr(ra, "settings", lambda: {**ra.DEFAULTS, "output": "kihon:ha"})
    asked = []

    class _Done:
        returncode, stdout = 0, "speaker3\n"

    monkeypatch.setattr(ra.subprocess, "run", lambda cmd, **k: asked.append(cmd) or _Done())
    monkeypatch.setattr(ra.subprocess, "Popen", lambda *a, **k: pytest.fail("reader launched while the screen shows it"))
    monkeypatch.setattr(ra, "clients", lambda: pytest.fail("reader looked for"))
    ra.open_reader(auto=True)
    assert asked[0][:5] == ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3"] and asked[0][-1].endswith("screens")
    _Done.stdout = ""                                   # no screen showing it: the window opens as before
    looked = []
    monkeypatch.setattr(ra, "clients", lambda: looked.append(1) or [])
    monkeypatch.setattr(ra.subprocess, "Popen", lambda *a, **k: None)
    monkeypatch.setattr(ra.time, "sleep", lambda s: None)
    ra.open_reader(auto=True)
    assert looked
    monkeypatch.setattr(ra, "settings", lambda: {**ra.DEFAULTS, "output": ""})   # read here: nothing to ask
    assert ra.speaker_screens() == []


def test_on_home_assistant_each_sentence_is_sent_and_waited_for(tmp_path, monkeypatch):
    calls = []

    class _Proc:
        def __init__(self, args, **kw):
            self.args, self.stdin, self.sent = args, self, b""
            calls.append(self)

        def write(self, b):
            self.sent += b

        def close(self):
            pass

        returncode = 0

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

        def kill(self):
            pass

    monkeypatch.setattr(ra.subprocess, "Popen", _Proc)
    monkeypatch.setattr(ra, "NOW", str(tmp_path / "now.json"))
    monkeypatch.setattr(ra, "PAUSED", str(tmp_path / "paused"))
    monkeypatch.setattr(ra, "QUEUE", str(tmp_path / "queue"))
    monkeypatch.setattr(ra.HASpeaker, "sender", lambda self: None)
    assert ra.ha_output({"output": "kihon:ha"}) == "kihon:ha" and not ra.ha_output({"output": "dante_tx"})
    speaker = ra.HASpeaker("kihon:ha")
    speaker.play({"current": 0, "segments": [{"s": "One."}]}, "One.")
    assert calls[0].args[-1].startswith("~/.local/bin/hisho home-assistant say --wait --id ") and calls[0].sent == b"One."
    assert calls[1].args[-1] == "~/.local/bin/hisho home-assistant say --await-start " + calls[0].args[-1].split()[-1]
    assert ra.read_json(ra.NOW)["current"] == 0 and speaker.last is None and not speaker.busy()
    speaker.skip()                                   # skip silences the speaker through Hisho
    assert calls[-1].args[-1] == "~/.local/bin/hisho home-assistant say --stop"


def test_a_post_is_read_when_it_is_made_and_not_again_at_the_end_of_the_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(ra, "LIVE", str(tmp_path / "live"))
    monkeypatch.setattr(ra, "DESKTOP_SESSIONS", str(tmp_path / "none"))
    monkeypatch.setattr(ra, "NAMES", str(tmp_path / "names.json"))
    turn = _thread_turn(tmp_path, ["It is fixed."])
    assert not ra.read_live(turn)
    post = {**turn, "tool_name": "mcp__hearthbot__post_message", "tool_input": {"text": "Checking the log now."}}
    item = ra.post_item(post)
    assert [s["s"] for s in item["segments"]] == ["Checking the log now."] and item["source"] == "Fix the read aloud"
    assert ra.read_live(turn)                                  # the Stop hook leaves this thread alone now
    sent = []
    monkeypatch.setattr(ra, "send", lambda host, item: sent.append(host))
    ra.forward("main", turn)
    assert sent == []
    assert ra.post_item({**turn, "tool_name": "Bash", "tool_input": {"command": "ls"}}) is None
    coordinator = {**turn, "tool_name": "mcp__claude-code-remote__send_message",
                   "tool_input": {"message": "note", "visibility": "sent_to_shared_agent"}}
    assert ra.post_item(coordinator) is None                   # only what reaches the person is read



def test_a_sentence_home_assistant_could_not_say_is_tried_again(tmp_path, monkeypatch):
    codes = [1, 0]          # the first try fails (Home Assistant restarting), the second works
    calls = []

    class _Proc:
        def __init__(self, args, **kw):
            self.args, self.stdin = args, self
            self.returncode = codes.pop(0) if "--wait" in args[-1] else 0
            calls.append(self)

        def write(self, b):
            pass

        def close(self):
            pass

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            return self.returncode

        def kill(self):
            pass

    monkeypatch.setattr(ra.subprocess, "Popen", _Proc)
    monkeypatch.setattr(ra.time, "sleep", lambda s: None)
    monkeypatch.setattr(ra, "NOW", str(tmp_path / "now.json"))
    monkeypatch.setattr(ra, "PAUSED", str(tmp_path / "paused"))
    monkeypatch.setattr(ra, "QUEUE", str(tmp_path / "queue"))
    monkeypatch.setattr(ra, "log", lambda *a: None)
    monkeypatch.setattr(ra.HASpeaker, "sender", lambda self: None)
    ra.HASpeaker("kihon:ha").play({"current": 0}, "One.")
    assert sum("--wait" in c.args[-1] for c in calls) == 2 and not codes


def test_sentences_are_queued_ahead_in_order_and_dropped_by_a_cut(tmp_path, monkeypatch):
    class _Proc:
        returncode = 0

        def __init__(self, args, **kw):
            self.args, self.stdin = args, self

        def write(self, b):
            pass

        def close(self):
            pass

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

        def kill(self):
            pass

    monkeypatch.setattr(ra.subprocess, "Popen", _Proc)
    monkeypatch.setattr(ra.HASpeaker, "sender", lambda self: None)
    monkeypatch.setattr(ra, "NOW", str(tmp_path / "now.json"))
    monkeypatch.setattr(ra, "PAUSED", str(tmp_path / "paused"))
    monkeypatch.setattr(ra, "QUEUE", str(tmp_path / "queue"))
    speaker = ra.HASpeaker("kihon:ha")
    sent = []
    speaker.queue_ahead = lambda text, ident, more=False: sent.append((speaker.round, text, ident, more))
    speaker.upcoming = ["Two.", "Three."]
    speaker.play({"current": 0}, "One.")
    assert [(t, m) for _, t, _, m in sent] == [("One.", True), ("Two.", True), ("Three.", False)]   # in order
    speaker.upcoming = ["Three.", "Four."]
    speaker.play({"current": 1}, "Two.")
    assert [t for _, t, _, _ in sent] == ["One.", "Two.", "Three.", "Four."]   # Two. and Three. already sent
    assert speaker.ahead == [["Three.", sent[2][2]], ["Four.", sent[3][2]]]
    speaker.cut()                                    # a pause or skip: Home Assistant drops what waits there
    assert speaker.ahead == [] and speaker.round == 1
    speaker.upcoming = []
    speaker.play({"current": 2}, "Three.")
    assert sent[-1][:2] == (1, "Three.") and sent[-1][2] != sent[2][2] and not sent[-1][3]   # sent again under a new id


def test_a_thread_is_named_by_its_claude_ai_title(tmp_path, monkeypatch):
    monkeypatch.setattr(ra, "TITLES", str(tmp_path / "titles.json"))
    monkeypatch.setattr(ra, "NAMES", str(tmp_path / "names.json"))
    monkeypatch.setattr(ra, "DESKTOP_SESSIONS", str(tmp_path / "none"))
    monkeypatch.setattr(ra, "CLI_SESSIONS", str(tmp_path / "sessions"))
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions" / "1.json").write_text(json.dumps({"sessionId": "s1", "bridgeSessionId": "session_AAA"}))
    data = _thread_turn(tmp_path, ["It is fixed."])
    assert ra.thread(data)["name"] == "Fix the read aloud"          # nothing better: the first message
    listing = json.dumps({"sessions": [
        {"created_at": "x", "session_id": "cse_AAA", "state": "working", "title": "Remove long pauses"},
        {"created_at": "y", "session_id": "cse_BBB", "state": "done", "title": "Fix \"Safari\" export"}]})
    with open(data["transcript_path"], "a") as f:
        f.write("\n" + json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "content": [{"type": "text", "text": listing}]}]}}))
    assert ra.thread(data)["name"] == "Remove long pauses"          # its title in a thread listing
    assert ra.read_json(ra.TITLES)["cse_BBB"] == 'Fix "Safari" export'   # every title kept for other threads
    with open(data["transcript_path"], "a") as f:
        f.write("\n" + json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "mcp__hearthbot__rename_thread", "input": {"title": "Fix read aloud gaps"}}]}}))
    assert ra.thread(data)["name"] == "Fix read aloud gaps"         # renamed since


def test_home_assistant_is_told_the_thread_and_its_colour(tmp_path, monkeypatch):
    calls = []

    class _Proc:
        returncode = 0

        def __init__(self, args, **kw):
            self.args, self.stdin = args, self
            calls.append(args)

        def write(self, b):
            pass

        def close(self):
            pass

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

        def kill(self):
            pass

    monkeypatch.setattr(ra.subprocess, "Popen", _Proc)
    monkeypatch.setattr(ra.HASpeaker, "sender", lambda self: None)
    monkeypatch.setattr(ra, "NOW", str(tmp_path / "now.json"))
    monkeypatch.setattr(ra, "PAUSED", str(tmp_path / "paused"))
    monkeypatch.setattr(ra, "QUEUE", str(tmp_path / "queue"))
    speaker = ra.HASpeaker("kihon:ha")
    sent = []
    speaker.queue_ahead = lambda text, ident, more=False: sent.append(list(speaker.info))
    speaker.play({"current": 0, "source": "Fix read aloud's gaps", "thread": "s1"}, "One.")
    colour = ra.band_hex("s1")
    assert re.fullmatch(r"#[0-9a-f]{6}", colour) and sent == [["--thread", "Fix read aloud's gaps", "--color", colour]]
    assert calls[0][-1].endswith(f"--thread 'Fix read aloud'\"'\"'s gaps' --color '{colour}'")   # quoted for ssh


def test_pause_with_nothing_playing_holds_replies_until_resume(tmp_path, monkeypatch):
    """Paused while idle (stepping out): replies wait in the queue, and resume reads them all."""
    for name in ("PAUSED", "QUEUE", "STATE"):
        monkeypatch.setattr(ra, name, str(tmp_path / name.lower()))
    monkeypatch.setattr(ra, "log", lambda *a: None)
    monkeypatch.setattr(ra, "notify", lambda *a, **k: None)
    monkeypatch.setattr(ra, "worker_pid", lambda: None)
    started = []
    monkeypatch.setattr(ra, "start_worker", lambda: started.append(1))
    assert ra.pause("dashboard") == "paused"
    ra.enqueue({"source": "a", "segments": [{"s": "One."}]})
    ra.enqueue({"source": "b", "segments": [{"s": "Two."}]})
    assert started == [] and len(ra.queued()) == 2
    assert ra.pause("pause key") == "resumed"
    assert started == [1] and not os.path.exists(ra.PAUSED)


def test_without_pause_a_reply_starts_reading(tmp_path, monkeypatch):
    for name in ("PAUSED", "QUEUE"):
        monkeypatch.setattr(ra, name, str(tmp_path / name.lower()))
    started = []
    monkeypatch.setattr(ra, "start_worker", lambda: started.append(1))
    ra.enqueue({"source": "a", "segments": [{"s": "One."}]})
    assert started == [1]


def test_a_hisho_chat_or_thread_reply_is_read_aloud_under_its_name(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(ra, "send", lambda host, item: sent.append((host, item)))
    monkeypatch.setattr(ra, "HISHO_THREADS", str(tmp_path))
    monkeypatch.setattr(ra, "dashboard", lambda: "https://kihon.example/")
    monkeypatch.setattr(ra, "LIVE", str(tmp_path / "live"))
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "sdk-cli")    # how Hisho runs a thread's turn (claude -p)
    (tmp_path / "abcde12345.json").write_text(json.dumps({"kind": "main"}))
    (tmp_path / "fffff00000.json").write_text(json.dumps({"kind": "project", "project_title": "Web-App",
                                                          "title": "Dev checks"}))
    turn = {"session_id": "s9", "transcript_path": str(tmp_path / "none.jsonl"), "last_assistant_message": "Done, it passes."}
    monkeypatch.delenv("HISHO_THREAD", raising=False)
    ra.forward("ha", turn)
    assert sent == []                                          # a scripted claude -p that isn't a thread: silent
    monkeypatch.setenv("HISHO_THREAD", "abcde12345")
    ra.forward("ha", turn)
    assert sent[-1][1]["source"] == "Hisho chat" and sent[-1][1]["url"] == "https://kihon.example/#/projects"
    assert "Done, it passes." in json.dumps(sent[-1][1]["segments"])
    monkeypatch.setenv("HISHO_THREAD", "fffff00000")
    ra.forward("ha", turn)
    assert sent[-1][1]["source"] == "Web-App: Dev checks" and sent[-1][1]["url"].endswith("#/thread/fffff00000")


def test_a_hisho_thread_says_its_reply_from_a_unit_of_its_own(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(ra.subprocess, "Popen", lambda args, **kw: calls.append(args))
    monkeypatch.setattr(ra, "karaoke_playing", lambda: False)
    monkeypatch.setattr(ra, "STATE", str(tmp_path))
    monkeypatch.setattr(ra, "HA_TARGET", str(tmp_path / "ha-target"))
    monkeypatch.setattr(ra, "hisho_thread", lambda: {"name": "Hisho chat", "key": "hisho-x", "url": ""})
    ra.send("ha,souko", {"segments": [{"s": "Done.", "nl": True}]})
    assert calls[0][:5] == ["systemd-run", "--user", "--quiet", "--collect", "--"] and calls[0][-2] == "ha-say"
    assert calls[1][0] == "systemd-run" and calls[1][5] == "sh"   # the turn's unit ends: saying lives on


def test_in_her_style_rewrites_a_reply_into_her_japanese_with_one_mood(monkeypatch, tmp_path):
    asked = []

    def run(cmd, **kw):
        asked.append(cmd)
        return types.SimpleNamespace(stdout="[deadpan] さあね。 ||| Beats me.\n[deadpan] 心配いらないって！\n")
    monkeypatch.setattr(ra, "PERSONA", str(tmp_path / "persona.md"))
    (tmp_path / "persona.md").write_text("Dry and teasing.", encoding="utf-8")
    got = ra.in_her_style("Beats me. The backups finished an hour ago.", run=run)
    assert [s["s"] for s in got] == ["[deadpan] さあね。 ⟦Beats me.⟧", "[deadpan] 心配いらないって！"]
    assert asked[0][:4] == ["claude", "-p", "--model", "haiku"] and "Dry and teasing." in asked[0][4]


def test_in_her_style_gives_up_quietly_so_the_reply_is_read_as_it_is():
    def broken(cmd, **kw):
        raise OSError("no claude here")
    assert ra.in_her_style("Hello.", run=broken) is None
    assert ra.in_her_style("Hello.", run=lambda cmd, **kw: types.SimpleNamespace(stdout="Sorry, I can't.")) is None
    assert ra.DEFAULTS["japanese_style"] == "auto"   # only while the live voice speaks Japanese


def test_japanese_style_follows_the_live_voice_unless_set():
    assert ra.wants_japanese_style({"japanese_style": "auto"}, voice_check=lambda: True) is True
    assert ra.wants_japanese_style({"japanese_style": "auto"}, voice_check=lambda: False) is False   # an English voice
    assert ra.wants_japanese_style({"japanese_style": False}, voice_check=lambda: True) is False
    assert ra.wants_japanese_style({"japanese_style": True}, voice_check=lambda: False) is True
    assert ra.japanese_voice(run=lambda *a, **k: types.SimpleNamespace(stdout="True\n")) is True


def test_keys_with_nothing_playing_here_work_on_the_machine_that_reads(tmp_path, monkeypatch):
    """A workstation whose output is HOST:ha hands its keys to HOST's reader when it has nothing playing itself
    (Kihon reads every forwarded reply on Home Assistant; the keys did nothing, 2026-12-05)."""
    monkeypatch.setattr(ra, "settings", lambda: {**ra.DEFAULTS, "output": "kihon:ha"})
    monkeypatch.setattr(ra, "STATE", str(tmp_path))
    monkeypatch.setattr(ra, "PAUSED", str(tmp_path / "paused"))
    monkeypatch.setattr(ra, "worker_pid", lambda: None)
    monkeypatch.setattr(ra, "notify", lambda *a, **k: None)
    ran = []

    def run(args, **kw):
        ran.append(args)
        return subprocess.CompletedProcess(args, 0, "paused\n", "")
    monkeypatch.setattr(ra.subprocess, "run", run)
    monkeypatch.setattr(ra.sys, "argv", ["read_aloud.py", "pause", "Super+Alt+P key"])
    ra.main()
    assert ran[0][:6] == ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "kihon"]
    assert ran[0][6] == "~/.local/bin/say-it --pause 'Super+Alt+P key'"
    assert os.path.exists(ra.PAUSED)   # this machine follows: its own replies wait too
    # the reading machine itself (no output set, its replies forwarded to "ha") reads on Home Assistant
    monkeypatch.setattr(ra, "HA_TARGET", str(tmp_path / "ha-target"))
    open(ra.HA_TARGET, "w").write("ha")
    assert ra.reads_on_ha({**ra.DEFAULTS}) == "ha" and ra.relay_host({**ra.DEFAULTS}) == ""


def test_the_mute_key_flips_the_reading_machine_not_this_one(tmp_path, monkeypatch):
    """Souko's mute key toggled Souko's own switch and sent that to Kihon: with Kihon muted and Souko not, the key
    sent "on" and Kihon stayed muted (2026-12-07). It now flips Kihon's switch and this machine follows."""
    monkeypatch.setattr(ra, "settings", lambda: {**ra.DEFAULTS, "output": "kihon:ha"})
    monkeypatch.setattr(ra, "STATE", str(tmp_path))
    monkeypatch.setattr(ra, "MUTE", str(tmp_path / "muted"))
    monkeypatch.setattr(ra, "notify", lambda *a, **k: None)
    monkeypatch.setattr(ra, "stop", lambda *a, **k: False)
    there, sent = {"muted": True}, []

    def run(args, **kw):
        cmd = args[-1]
        sent.append(cmd)
        if cmd.endswith("--status"):
            return subprocess.CompletedProcess(args, 0, json.dumps(there), "")
        there["muted"] = cmd.endswith(" on")
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(ra.subprocess, "run", run)
    monkeypatch.setattr(ra.sys, "argv", ["read_aloud.py", "mute"])
    ra.main()   # Kihon muted, this machine not: the key unmutes Kihon
    assert sent[-1] == "~/.local/bin/say-it --mute off" and not there["muted"] and not os.path.exists(ra.MUTE)
    ra.main()   # pressed again: both muted
    assert sent[-1] == "~/.local/bin/say-it --mute on" and there["muted"] and os.path.exists(ra.MUTE)


def test_ha_say_names_hisho_by_full_path():
    # Kihon's reader runs in a systemd unit of its own, whose PATH lacks ~/.local/bin: a bare "hisho" was not found
    # there, so every reply died at its first sentence (nothing heard, nothing on the screens)
    assert ra.ha_say("ha", "--stop") == [os.path.expanduser("~/.local/bin/hisho"), "home-assistant", "say", "--stop"]
    assert ra.ha_say("kihon:ha", "--stop")[0] == "ssh"


def test_clear_drops_every_reply_waiting_and_ends_the_pause(tmp_path, monkeypatch):
    """After a long pause the owner has read the replies himself: Clear drops them all (also those Hisho holds while
    Home Assistant's switch is off), keeps none for Repeat, and ends the pause so new replies are read."""
    for name in ("QUEUE", "RUN", "PAUSED", "PIDFILE", "STATE", "HELD"):
        monkeypatch.setattr(ra, name, str(tmp_path / name.lower()))
    monkeypatch.setattr(ra.subprocess, "Popen", lambda *a, **k: None)
    monkeypatch.setattr(ra, "notify", lambda *a, **k: None)
    (tmp_path / "run").write_text(json.dumps({"source": "A", "segments": []}) + "\n")
    (tmp_path / "paused").write_text("pause key")
    for source in ("B", "C"):
        ra.enqueue({"source": source, "segments": []})
    (tmp_path / "held").write_text('{"message": "D."}\n{"message": "E."}\n')
    assert ra.clear("test") == 4
    assert ra.queued() == [] and not (tmp_path / "held").exists() and not (tmp_path / "paused").exists()
    assert [i["source"] for i in ra.run_items()] == ["A"]   # nothing cleared comes back with Repeat
    assert ra.clear("test") == 0


def test_the_switch_in_home_assistant_is_the_one_on_off_switch(monkeypatch):
    """On the machine that reads on its own Home Assistant login, Home Assistant's read aloud switch decides: turned
    on there, replies are read even if the mute was on (the owner turned it on and nothing was read, 2026-12-13);
    turned off there, they are dropped. The mute key flips that same switch."""
    switch = {"state": "on"}
    asked: list = []

    def run(cmd, **kw):
        asked.append(cmd[-1])
        if cmd[-1] in ("on", "off"):
            switch["state"] = cmd[-1]
        return types.SimpleNamespace(stdout=switch["state"] + "\n", returncode=0)

    monkeypatch.setattr(ra.subprocess, "run", run)
    monkeypatch.setattr(ra, "reads_on_ha", lambda conf=None: "ha")
    open(ra.MUTE, "w").close()
    assert ra.muted() is False and not os.path.exists(ra.MUTE)   # the switch is on: the stale mute goes
    switch["state"] = "off"
    open(ra.HELD, "w").write('{"message": "Old."}\n')
    assert ra.muted() is True and os.path.exists(ra.MUTE) and not os.path.exists(ra.HELD)
    assert ra.queue_item({"source": "A", "segments": [{"s": "Hello."}]}) is False
    monkeypatch.setattr(ra, "notify", lambda *a, **k: None)
    monkeypatch.setattr(ra, "relay_host", lambda conf=None: "")
    monkeypatch.setattr(sys, "argv", ["read_aloud.py", "mute"])
    ra.main()                                   # the mute key: on again, in Home Assistant
    assert switch["state"] == "on" and asked[-1] == "on" and not ra.muted()
    ra.main()
    assert switch["state"] == "off" and ra.muted()


def test_without_an_answer_from_home_assistant_the_mute_file_decides(monkeypatch):
    monkeypatch.setattr(ra, "ha_switch", lambda want=None: None)
    monkeypatch.setattr(ra, "reads_on_ha", lambda conf=None: "ha")
    assert ra.muted() is False
    open(ra.MUTE, "w").close()
    assert ra.muted() is True
