"""Documents on disk, their converted audio, the background converter and MP3 export.

Audio is made a little ahead of the listener. Short documents are converted completely; longer ones
only when someone asks for the whole book or a chapter (state.json "convert"), because on a small
box a long book keeps the processor busy for many hours.

Layout under DATA/library/<doc id>/:
  doc.json      sentences, paragraphs, chapters
  state.json    position, voice, last opened
  notes.md      notes
  audio/<voice>/<i>.mp3   one trimmed MP3 per sentence, made ahead of time
"""
import errno
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import traceback
from collections import OrderedDict
from pathlib import Path

import numpy as np

import extract
from neighbours import Neighbours
from speech import DEFAULT_VOICE, SAMPLE_RATE, VOICE_NAMES, encode_mp3

DATA = Path(os.environ.get("PDA_DATA", "/data"))
LIBRARY = DATA / "library"
EXPORTS = DATA / "exports"
TRASH = DATA / "trash"

CHARS_PER_SECOND = 15        # how fast Kokoro speaks, for estimates
SHORT_SECONDS = 60 * 60      # documents up to this long are converted completely without asking
AHEAD_SECONDS = 60 * float(os.environ.get("PDA_AHEAD_MINUTES") or 30)   # how far ahead of the listener
SOON_SECONDS = 60            # audio a listener needs this soon is made even when the box is busy
ACTIVE_SECONDS = 600         # a document counts as being listened to for this long after its place moved
MIN_FREE = int(float(os.environ.get("PDA_MIN_FREE_MB") or 1024) * 1024 * 1024)   # disk space left for NOMAD

# Pauses PDA adds between sentences (the voice's own silence is trimmed off).
# Same pacing the Android app settled on in v0.6.1.
GAP_SENTENCE = 0.33
GAP_PARAGRAPH = 0.66
GAP_HEADING = 0.90

_lock = threading.RLock()
_docs = OrderedDict()   # the few documents used most recently
_meta = {}              # doc_id -> title, file, number of sentences...
_done = {}              # (doc_id, voice) -> set of converted sentence numbers


def setup():
    # Clear up after a stop halfway: unfinished files, deletions, and audio a power cut left empty.
    shutil.rmtree(TRASH, ignore_errors=True)
    for d in (LIBRARY, EXPORTS, TRASH):
        d.mkdir(parents=True, exist_ok=True)
    for f in EXPORTS.glob("*.part"):
        f.unlink(missing_ok=True)
    for d in LIBRARY.iterdir():
        if d.is_dir() and not (d / "doc.json").exists() and not (d / "notes.md").exists():
            shutil.rmtree(d, ignore_errors=True)
            continue
        for f in d.rglob("*"):
            if f.suffix == ".tmp" or (f.suffix == ".mp3" and f.stat().st_size == 0):
                f.unlink(missing_ok=True)


def disk_low():
    """True when the disk NOMAD keeps its files on is nearly full. PDA then stops storing audio."""
    return shutil.disk_usage(DATA).free < MIN_FREE


def disk_full_error(e):
    return isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EDQUOT)


# ---------------------------------------------------------------- documents

def doc_dir(doc_id):
    if not doc_id.isalnum():
        raise KeyError(doc_id)
    d = LIBRARY / doc_id
    if not (d / "doc.json").exists():
        raise KeyError(doc_id)
    return d


def load_doc(doc_id):
    with _lock:
        if doc_id not in _docs:
            _docs[doc_id] = json.loads((doc_dir(doc_id) / "doc.json").read_text())
            while len(_docs) > 4:
                _docs.popitem(last=False)
        _docs.move_to_end(doc_id)
        return _docs[doc_id]


def load_meta(doc_id):
    with _lock:
        if doc_id not in _meta:
            d = json.loads((doc_dir(doc_id) / "doc.json").read_text())
            _meta[doc_id] = {"title": d["title"], "file": d["file"], "source": d.get("source", "file"),
                             "count": len(d["sentences"]), "seconds": spoken_seconds(d, 0, len(d["sentences"]))}
        return _meta[doc_id]


def spoken_seconds(doc, a, b):
    return sum(len(s) + 1 for s in doc["sentences"][a:b]) / CHARS_PER_SECOND


def load_state(doc_id):
    p = doc_dir(doc_id) / "state.json"
    try:
        return json.loads(p.read_text()) if p.exists() else {"pos": 0}
    except ValueError:
        return {"pos": 0}


def save_json(path, data):
    tmp = path.with_name(path.name + f".{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(data))
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)   # the old file stays as it was
        raise


def update_state(doc_id, **changes):
    with _lock:
        st = load_state(doc_id)
        st.update(changes)
        try:
            save_json(doc_dir(doc_id) / "state.json", st)
        except OSError as e:   # a full disk mustn't stop a book from opening
            if "convert" in changes or not disk_full_error(e):
                raise
        return st


def doc_voice(doc_id):
    v = load_state(doc_id).get("voice") or DEFAULT_VOICE
    return v if v in VOICE_NAMES else DEFAULT_VOICE


def add_built(doc, key: bytes):
    """Store an already-extracted document; the id is a hash of its source so re-adding is a no-op."""
    return _add(lambda: doc, hashlib.sha1(key).hexdigest()[:12])


def _add(build, doc_id):
    d = LIBRARY / doc_id
    if not (d / "doc.json").exists():
        doc = build()
        with _lock:
            if not (d / "doc.json").exists():
                d.mkdir(parents=True, exist_ok=True)
                try:
                    save_json(d / "state.json", {"pos": 0, "opened": time.time(), "added": time.time()})
                    save_json(d / "doc.json", doc)
                except OSError:
                    shutil.rmtree(d, ignore_errors=True)
                    raise
    update_state(doc_id, opened=time.time())
    CONVERTER.wake()
    return doc_id


def add_file(path: Path, filename: str):
    with open(path, "rb") as f:
        doc_id = hashlib.file_digest(f, "sha1").hexdigest()[:12]
    return _add(lambda: extract.open_document(path, filename), doc_id)


def delete_doc(doc_id):
    d = doc_dir(doc_id)
    gone = TRASH / f"{doc_id}-{time.time_ns()}"
    TRASH.mkdir(exist_ok=True)
    with _lock:   # moved away in one step, so nothing can be added to a half-deleted book
        _docs.pop(doc_id, None)
        _meta.pop(doc_id, None)
        for k in [k for k in _done if k[0] == doc_id]:
            _done.pop(k, None)
        d.rename(gone)
    shutil.rmtree(gone, ignore_errors=True)
    for f in EXPORTS.glob(f"{doc_id}-*"):
        f.unlink(missing_ok=True)


def library_list():
    items = []
    for d in LIBRARY.iterdir():
        try:
            m, st = load_meta(d.name), load_state(d.name)
        except Exception:  # noqa: BLE001
            continue
        voice = doc_voice(d.name)
        items.append({"id": d.name, "title": m["title"], "file": m["file"], "count": m["count"],
                      "seconds": round(m["seconds"]), "pos": st.get("pos", 0), "opened": st.get("opened", 0),
                      "source": m["source"], "converted": len(converted(d.name, voice)),
                      "converting": request_progress(d.name)})
    items.sort(key=lambda x: -x["opened"])
    return items


# ---------------------------------------------------------------- asking for a whole book or chapter

def request_convert(doc_id, chapter=None):
    """Convert all of a book, or one chapter, in the background. Kept in state.json, so it carries on
    after a restart."""
    doc = load_doc(doc_id)
    chapter_range(doc, chapter)
    with _lock:
        old = [c for c in (load_state(doc_id).get("convert") or {}).get("parts", []) if c != chapter]
        update_state(doc_id, convert={"voice": doc_voice(doc_id), "parts": old + [chapter], "asked": time.time()})
    CONVERTER.wake()


def cancel_convert(doc_id):
    update_state(doc_id, convert=None)
    CONVERTER.wake()


def _requested(doc_id, st):
    """Sentence numbers asked for, in the order to make them."""
    req = st.get("convert")
    if not req:
        return []
    doc, out = load_doc(doc_id), []
    for part in req["parts"]:
        a, b = chapter_range(doc, part)
        pos = min(max(a, int(st.get("pos", 0))), b)
        out += [*range(pos, b), *range(a, pos)]
    return list(dict.fromkeys(out))


def request_progress(doc_id):
    """{"done", "count", "whole"} while a requested conversion is unfinished, else None."""
    st = load_state(doc_id)
    if not st.get("convert"):
        return None
    want = _requested(doc_id, st)
    n = len(converted(doc_id, doc_voice(doc_id)).intersection(want))
    return {"done": n, "count": len(want), "whole": None in st["convert"]["parts"]} if n < len(want) else None


# ---------------------------------------------------------------- audio on disk

def audio_dir(doc_id, voice):
    return doc_dir(doc_id) / "audio" / voice


def audio_path(doc_id, voice, i):
    return audio_dir(doc_id, voice) / f"{i}.mp3"


def converted(doc_id, voice):
    """The set of sentence numbers that have audio."""
    key = (doc_id, voice)
    with _lock:
        if key not in _done:
            d = audio_dir(doc_id, voice)
            _done[key] = {int(f.stem) for f in d.glob("*.mp3") if f.stem.isdigit()} if d.exists() else set()
        return _done[key]


def store_audio(doc_id, voice, i, mp3: bytes):
    p = audio_path(doc_id, voice, i)
    tmp = p.with_name(p.name + f".{threading.get_ident()}.tmp")
    with _lock:
        p = audio_path(doc_id, voice, i)   # KeyError if the book was deleted meanwhile
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            tmp.write_bytes(mp3)
            tmp.replace(p)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise
        converted(doc_id, voice).add(i)


def sentence_mp3(speaker, doc_id, voice, i, listener=True):
    """MP3 for one sentence: from disk if converted already, otherwise made now and kept."""
    p = audio_path(doc_id, voice, i)
    if p.exists():
        return p.read_bytes()
    samples = speaker.synth(load_doc(doc_id)["sentences"][i], voice, listener=listener)
    if p.exists():   # the converter finished it while we waited
        return p.read_bytes()
    mp3 = encode_mp3(samples)
    if listener and disk_low():
        return mp3   # listening still works on a full disk; the audio just isn't kept
    try:
        store_audio(doc_id, voice, i, mp3)
    except OSError as e:
        if not (listener and disk_full_error(e)):
            raise
    return mp3


# ---------------------------------------------------------------- background converter

class Converter:
    """Makes audio ahead of time, one sentence at a time, on one thread. In this order:

    1. documents being listened to: the next AHEAD_SECONDS from the listener's place
    2. books and chapters someone asked for in full, oldest request first
    3. other documents: the same stretch ahead, and all of the short ones

    Listening requests always go first (see Speaker.synth), so conversion never makes playback wait
    for more than one sentence. When NOMAD's other apps are busy it steps aside (see Neighbours).
    """

    def __init__(self):
        self.speaker = None
        # ahead (default) | all: every document completely, without asking | off: only what's asked for
        self.mode = os.environ.get("PDA_CONVERT") or "ahead"
        self.current = None        # {"id", "title", "voice", "kind"}
        self.waiting = None        # None | "busy" | "disk"
        self.neighbours = Neighbours()
        self._event = threading.Event()
        self._skip = {}            # sentences that failed, and when to try them again

    def start(self, speaker):
        self.speaker = speaker
        threading.Thread(target=self._run, daemon=True, name="converter").start()

    def wake(self):
        self._event.set()

    def _missing(self, doc_id, voice, order):
        done, now = converted(doc_id, voice), time.monotonic()
        return next((i for i in order if i not in done and self._skip.get((doc_id, voice, i), 0) < now), None)

    def _ahead(self, doc_id, pos):
        """(sentences in the stretch ahead of the listener, how many of those are needed soon)"""
        s, total, soon = load_doc(doc_id)["sentences"], 0.0, 0
        for i in range(pos, len(s)):
            if total >= AHEAD_SECONDS:
                return range(pos, i), soon
            total += (len(s[i]) + 1) / CHARS_PER_SECOND
            soon += total <= SOON_SECONDS
        return range(pos, len(s)), soon

    def _next(self):
        """The next sentence to make: (doc_id, voice, sentence, kind, needed soon) or None."""
        docs = []
        for d in LIBRARY.iterdir():
            try:
                docs.append((d.name, load_meta(d.name), load_state(d.name), doc_voice(d.name)))
            except Exception:  # noqa: BLE001  (deleted just now, or damaged)
                continue
        docs.sort(key=lambda x: -x[2].get("opened", 0))
        if self.mode != "off":
            now = time.time()
            active = [d for k, d in enumerate(docs)
                      if k == 0 or now - max(d[2].get("moved", 0), d[2].get("opened", 0)) < ACTIVE_SECONDS]
            for doc_id, meta, st, voice in active:
                pos = self._place(st, meta)
                if len(converted(doc_id, voice)) < meta["count"]:
                    ahead, soon = self._ahead(doc_id, pos)
                    i = self._missing(doc_id, voice, ahead)
                    if i is not None:
                        listening = now - st.get("moved", 0) < 180
                        return doc_id, voice, i, "ahead", listening and i < pos + soon
        for doc_id, _meta_, st, voice in sorted((d for d in docs if d[2].get("convert")),
                                                key=lambda d: d[2]["convert"].get("asked", 0)):
            i = self._missing(doc_id, voice, _requested(doc_id, st))
            if i is not None:
                return doc_id, voice, i, "asked", False
        if self.mode != "off":
            for doc_id, meta, st, voice in docs:
                if len(converted(doc_id, voice)) >= meta["count"]:
                    continue
                pos = self._place(st, meta)
                if self.mode == "all" or meta["seconds"] <= SHORT_SECONDS:
                    order = [*range(pos, meta["count"]), *range(pos)]
                else:
                    order = self._ahead(doc_id, pos)[0]
                i = self._missing(doc_id, voice, order)
                if i is not None:
                    return doc_id, voice, i, "ahead", False
        return None

    @staticmethod
    def _place(st, meta):
        return min(max(0, int(st.get("pos", 0))), max(0, meta["count"] - 1))

    def _run(self):
        while not (self.speaker and (self.speaker.ready or self.speaker.error)):
            time.sleep(0.5)
        if self.speaker.error:
            return
        while True:
            job = None
            try:
                self._event.clear()
                job = self._next()
                if not job:
                    self.current = self.waiting = None
                    self._event.wait(30)
                    continue
                doc_id, voice, i, kind, soon = job
                self.current = {"id": doc_id, "title": load_meta(doc_id)["title"], "voice": voice, "kind": kind}
                if disk_low():
                    self.waiting = "disk"
                    self._event.wait(30)
                    time.sleep(1)
                    continue
                if not soon and self.neighbours.busy():
                    self.waiting = "busy"
                    continue   # busy() took a moment to look; choose again, as a listener may have moved
                self.waiting = None
                sentence_mp3(self.speaker, doc_id, voice, i, listener=False)
                self.neighbours.worked()
            except KeyError:
                time.sleep(0.1)   # book deleted meanwhile
            except Exception as e:  # noqa: BLE001
                if disk_full_error(e):
                    self.waiting = "disk"
                    self._event.wait(30)
                    time.sleep(1)
                else:   # don't let one sentence hold up the rest
                    traceback.print_exc()
                    if job:
                        self._skip[job[:3]] = time.monotonic() + 600
                    time.sleep(2)

    def status(self):
        cur = self.current
        if not cur:
            return None
        try:
            return {**cur, "waiting": self.waiting, "converted": len(converted(cur["id"], cur["voice"])),
                    "count": load_meta(cur["id"])["count"], "asked": request_progress(cur["id"])}
        except KeyError:
            return None


CONVERTER = Converter()


# ---------------------------------------------------------------- MP3 export

def chapter_range(doc, chapter):
    """Sentence range [a, b) for a chapter index, or the whole book when chapter is None."""
    n = len(doc["sentences"])
    if chapter is None:
        return 0, n
    chs = doc["chapters"]
    if not 0 <= chapter < len(chs):
        raise KeyError("chapter")
    a = chs[chapter]["start"]
    b = chs[chapter + 1]["start"] if chapter + 1 < len(chs) else n
    return a, b


def _gaps(doc):
    """Pause after each sentence: longer at the end of a paragraph and after headings."""
    gap = {}
    for p in doc["paragraphs"]:
        for i in p["ids"]:
            gap[i] = GAP_HEADING if p["type"] == "h" else GAP_SENTENCE
        if p["type"] != "h":
            gap[p["ids"][-1]] = GAP_PARAGRAPH
    return gap


def _export_target(doc_id, chapter):
    """(document, voice, first, end, output file, file name shown to the user)"""
    doc = load_doc(doc_id)
    voice = doc_voice(doc_id)
    a, b = chapter_range(doc, chapter)
    if a >= b:
        raise ValueError("That chapter is empty.")
    tag = "all" if chapter is None else f"ch{chapter}"
    name = doc["title"] if chapter is None else f'{doc["title"]} - {doc["chapters"][chapter]["title"]}'
    safe = "".join(c for c in name if c.isalnum() or c in " -_.,()'").strip()[:120] or "PDA audio"
    return doc, voice, a, b, EXPORTS / f"{doc_id}-{voice}-{tag}.mp3", safe + ".mp3"


_exports = {}   # output path -> {"done", "count", "error"} while an MP3 is being put together


def prepare_export(doc_id, chapter=None):
    """Start putting an MP3 together, or report on it: {"ready", "percent"}. A long book takes minutes,
    longer than browsers wait for a download to start, so the page asks again until it's ready."""
    *_, a, b, out, _name = _export_target(doc_id, chapter)
    with _lock:
        job = _exports.get(out)
        if job and job["error"]:
            del _exports[out]
            raise ValueError(job["error"])
        if not job:
            if _export_current(doc_id, chapter):
                return {"ready": True, "percent": 100}
            job = _exports[out] = {"done": 0, "count": b - a, "error": None}
            threading.Thread(target=_export_job, args=(doc_id, chapter, out, job), daemon=True).start()
        return {"ready": False, "percent": 100 * job["done"] // job["count"]}


def _export_job(doc_id, chapter, out, job):
    try:
        export_mp3(doc_id, chapter, job)
        with _lock:
            _exports.pop(out, None)
    except KeyError:
        job["error"] = "That book is no longer in the library."
    except ValueError as e:
        job["error"] = str(e)
    except Exception as e:  # noqa: BLE001
        if not disk_full_error(e):
            traceback.print_exc()
        job["error"] = DISK_FULL if disk_full_error(e) else "Couldn't make the MP3. Try again."


DISK_FULL = "Your NOMAD's disk is nearly full. Free some space, then try again."


def _export_current(doc_id, chapter):
    """True if the finished MP3 is there and newer than all of its sentences."""
    _, voice, a, b, out, _ = _export_target(doc_id, chapter)
    if not out.exists():
        return False
    made = out.stat().st_mtime
    return all(i in converted(doc_id, voice) for i in range(a, b)) and \
        max(audio_path(doc_id, voice, i).stat().st_mtime for i in range(a, b)) <= made


def export_mp3(doc_id, chapter=None, job=None):
    """Join converted sentences into one MP3 with PDA's pauses. Returns (path, filename).
    Raises ValueError with a readable message if the range isn't converted yet."""
    import soundfile as sf

    doc, voice, a, b, out, name = _export_target(doc_id, chapter)
    missing = sum(1 for i in range(a, b) if i not in converted(doc_id, voice))
    if missing:
        pct = int(100 * (1 - missing / (b - a)))
        raise ValueError(f"Not ready yet: {pct}% converted.")
    if _export_current(doc_id, chapter):
        os.utime(out)
        return out, name
    # Finished MP3s are only kept for a day, so they don't fill the disk. They can be made again.
    for f in EXPORTS.glob("*.mp3"):
        if time.time() - f.stat().st_mtime > 86400:
            f.unlink(missing_ok=True)
    if shutil.disk_usage(DATA).free - spoken_seconds(doc, a, b) * 1.5 * 8000 < MIN_FREE:
        raise ValueError(DISK_FULL)
    gaps = _gaps(doc)
    part = out.with_name(out.name + f".{threading.get_ident()}.part")
    try:
        with sf.SoundFile(part, "w", samplerate=SAMPLE_RATE, channels=1, format="MP3") as w:
            for i in range(a, b):
                x, _ = sf.read(audio_path(doc_id, voice, i), dtype="float32")
                w.write(x)
                if i < b - 1:
                    w.write(np.zeros(int(SAMPLE_RATE * gaps.get(i, GAP_SENTENCE)), dtype=np.float32))
                if job:
                    job["done"] = i - a
        part.replace(out)
    finally:
        part.unlink(missing_ok=True)
    return out, name
