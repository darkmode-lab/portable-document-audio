"""The Kokoro voice: loads the model, turns one sentence into trimmed MP3 audio.

Listening requests always go before background conversion, so whoever is
listening never waits behind the converter for more than one sentence.
"""
import ctypes
import io
import os
import re
import threading
import time
import traceback
from collections import deque
from pathlib import Path

import numpy as np

MODELS = Path(os.environ.get("PDA_MODELS", Path(__file__).resolve().parent / "models"))
MODEL_FILES = {"full": "kokoro-v1.0.onnx", "light": "kokoro-v1.0.int8.onnx"}
SAMPLE_RATE = 24000
MAX_SPOKEN = 200   # phonemes in one go (about 13 seconds of speech); memory use grows with this

VOICE_NAMES = {
    "af_heart": "Heart (US, female)", "af_bella": "Bella (US, female)",
    "af_nicole": "Nicole (US, female, soft)", "af_sarah": "Sarah (US, female)",
    "af_sky": "Sky (US, female)", "af_aoede": "Aoede (US, female)",
    "af_kore": "Kore (US, female)", "af_nova": "Nova (US, female)",
    "af_alloy": "Alloy (US, female)", "af_jessica": "Jessica (US, female)",
    "af_river": "River (US, female)",
    "am_michael": "Michael (US, male)", "am_fenrir": "Fenrir (US, male)",
    "am_puck": "Puck (US, male)", "am_adam": "Adam (US, male)",
    "am_echo": "Echo (US, male)", "am_eric": "Eric (US, male)",
    "am_liam": "Liam (US, male)", "am_onyx": "Onyx (US, male)",
    "bf_emma": "Emma (UK, female)", "bf_isabella": "Isabella (UK, female)",
    "bf_alice": "Alice (UK, female)", "bf_lily": "Lily (UK, female)",
    "bm_george": "George (UK, male)", "bm_fable": "Fable (UK, male)",
    "bm_lewis": "Lewis (UK, male)", "bm_daniel": "Daniel (UK, male)",
}
DEFAULT_VOICE = "af_heart"

try:
    _libc = ctypes.CDLL("libc.so.6")
    _libc.malloc_trim  # noqa: B018  (only in glibc)
except (OSError, AttributeError):
    _libc = None


def usable_cpus():
    """CPUs this container may really use: the Docker CPU limit (NOMAD's "CPUs" setting) and the
    cores it is pinned to, not every core in the box. More voice threads than that makes it slower."""
    n = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    quota = None
    try:   # cgroup v2: "max 100000" or "<quota> <period>"
        q, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        if q != "max":
            quota = int(q) / int(period)
    except (OSError, ValueError):
        try:   # cgroup v1
            q = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").read_text())
            period = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us").read_text())
            if q > 0 and period > 0:
                quota = q / period
        except (OSError, ValueError):
            pass
    if quota:
        n = min(n, max(1, int(quota + 0.5)))   # 1.5 CPUs -> 2 threads, 0.5 -> 1
    return max(1, n)


def trim_silence(x, sr=SAMPLE_RATE, thresh_db=-50.0, lead_ms=10, tail_ms=30, fade_ms=4):
    """Cut the voice's own leading/trailing silence so PDA controls the pauses (as on Android)."""
    if x.size == 0:
        return x
    thresh = 10 ** (thresh_db / 20)
    loud = np.flatnonzero(np.abs(x) > thresh)
    if loud.size == 0:
        return x[:0]
    a = max(0, loud[0] - int(sr * lead_ms / 1000))
    b = min(x.size, loud[-1] + 1 + int(sr * tail_ms / 1000))
    y = x[a:b].astype(np.float32, copy=True)
    f = min(int(sr * fade_ms / 1000), y.size // 2)
    if f > 0:
        ramp = np.linspace(0.0, 1.0, f, dtype=np.float32)
        y[:f] *= ramp
        y[-f:] *= ramp[::-1]
    return y


def encode_mp3(samples, sr=SAMPLE_RATE):
    import soundfile as sf

    buf = io.BytesIO()
    sf.write(buf, samples, sr, format="MP3")
    return buf.getvalue()


class Speaker:
    def __init__(self, model=None, threads=None):
        self.model_name = model or os.environ.get("PDA_MODEL", "full")
        if self.model_name not in MODEL_FILES:
            self.model_name = "full"
        self.threads = int(threads or os.environ.get("PDA_THREADS") or 0) or usable_cpus()
        self.kokoro = None
        self.error = None
        self._cond = threading.Condition()
        self._busy = False
        self._listeners_waiting = 0
        self._speeds = deque(maxlen=30)   # (seconds of audio, seconds of work) of recent sentences
        threading.Thread(target=self._load, daemon=True, name="model-load").start()

    def _load(self):
        try:
            import onnxruntime as ort
            from kokoro_onnx import Kokoro

            try:
                ort.disable_telemetry_events()   # NOMAD is offline-first: no usage reporting
            except Exception:  # noqa: BLE001
                pass
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = self.threads
            opts.inter_op_num_threads = 1
            # Give memory back after each sentence. With the arena on, one long line of digits took PDA
            # from 0.5 to 1.3 GB for good, close to its 1.5 GB limit. Costs about 3% in speed.
            opts.enable_cpu_mem_arena = False
            sess = ort.InferenceSession(str(MODELS / MODEL_FILES[self.model_name]), opts,
                                        providers=["CPUExecutionProvider"])
            self.kokoro = Kokoro.from_session(sess, str(MODELS / "voices-v1.0.bin"))
            self.kokoro.create("Ready.", voice=DEFAULT_VOICE, speed=1.0, lang="en-us")  # warm up
            print(f"Voice model loaded ({self.model_name}, {self.threads} threads).", flush=True)
        except Exception as e:  # noqa: BLE001
            self.error = f"Could not load the voice model: {e}"
            traceback.print_exc()

    @property
    def ready(self):
        return self.kokoro is not None

    def voices(self):
        if not self.ready:
            return []
        have = set(self.kokoro.get_voices())
        return [{"id": v, "name": n} for v, n in VOICE_NAMES.items() if v in have]

    @property
    def speed(self):
        """Seconds of audio made per second of work (above 1 = faster than real time)."""
        recent = list(self._speeds)
        return round(sum(a for a, _ in recent) / sum(w for _, w in recent), 2) if recent else None

    @property
    def listeners_waiting(self):
        return self._listeners_waiting

    def synth(self, text, voice, listener=False):
        """Trimmed float32 samples for one sentence. listener=True jumps ahead of background work."""
        if voice not in VOICE_NAMES:
            voice = DEFAULT_VOICE
        lang = "en-gb" if voice.startswith("b") else "en-us"
        with self._cond:
            if listener:
                self._listeners_waiting += 1
            try:
                while self._busy or (not listener and self._listeners_waiting):
                    self._cond.wait()
                self._busy = True
            finally:
                if listener:
                    self._listeners_waiting -= 1
        try:
            t0 = time.monotonic()
            samples = [trim_silence(self._create(part, voice, lang)) for part in self._parts(text, lang)]
            samples = [x for part in samples if len(part) for x in (part, np.zeros(2400, dtype=np.float32))][:-1]
            samples = np.concatenate(samples) if samples else np.zeros(0, dtype=np.float32)
            took = time.monotonic() - t0
            if took > 0 and len(samples):
                self._speeds.append((len(samples) / SAMPLE_RATE, took))
            if _libc:
                _libc.malloc_trim(0)   # give memory back between sentences: about 420 MB instead of 930
        finally:
            with self._cond:
                self._busy = False
                self._cond.notify_all()
        # Lines with nothing to say ("* * *", "____") become a short silence, so reading carries on.
        return samples if len(samples) else np.zeros(int(SAMPLE_RATE * 0.2), dtype=np.float32)

    def _create(self, text, voice, lang):
        samples, _ = self.kokoro.create(text, voice=voice, speed=1.0, lang=lang)
        return np.asarray(samples, dtype=np.float32)

    def _parts(self, text, lang):
        """Text cut into pieces the voice can say, without the ones that have no sound. Digits and codes
        are far longer spoken than written, and memory and waiting time grow with the spoken length."""
        spoken = len(self.kokoro.tokenizer.phonemize(text, lang).strip()) if text.strip() else 0
        if not spoken:
            return []
        # Cut near the middle, at punctuation if there is some.
        mid = len(text) // 2
        cuts = [m.start() for m in re.finditer(r"(?<=[,;:.!?)]) | (?=[(\u2013\u2014])", text)
                if len(text) // 4 < m.start() < len(text) * 3 // 4]
        cut = min(cuts, key=lambda c: abs(c - mid)) if cuts else text.rfind(" ", 1, mid + 1)
        if spoken <= MAX_SPOKEN or cut <= 0:
            return [text]
        return self._parts(text[:cut], lang) + self._parts(text[cut + 1:], lang)
