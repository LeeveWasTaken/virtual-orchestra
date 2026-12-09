"""drumkit_jazz: the catalogue of Virtuosity Drums strokes, their preparation and the disk cache of the prepared audio.

The jazz kit's counterpart of drumkit_prep.py, and separate from it on purpose: the cache of the two Big Rusty
kits is named after the hash of drumkit_prep.py, so that file stays as it is and their cache stays valid. This
file decides everything that is IN the jazz kit's cache (which files make a stroke, the microphone mix, the
processing, the measurements stored beside the audio), and its cache folder is named after ITS hash (line
endings normalised): `music/.cache/drumkit/jazz_<hash>/<stroke>.f32 + .json`, memory-mapped.

The library (Versilian Studios and Karoryfer, Virtuosity Drums 0.925, CC0): a jazz kit played with sticks, every
stroke recorded at once on six microphone positions, 48 kHz 24 bit. The files of one take have the same length
and start at the same instant; the microphones arrive one after another (measured on the snare: snare microphone,
overheads 1.6 ms later, kick microphone 2.8 ms, ribbon pair 4.7 ms, room pair 7.7 ms later).

The mix (README "drumkit_jazz: the microphone mix" has the measurements behind every line):
  * overheads at 0 dB: they are the picture. They show the kit from the audience (hi-hat right, ride left), so
    nothing is swapped;
  * the room pair at -9 dB: the club (0.5 s of reverberation), 4 to 6 dB under the overheads on every piece;
  * the snare microphone on snare strokes and the kick microphone on kick strokes only, at -6 dB, centred and
    INVERTED: as recorded they cancel the drum's body against the overheads (snare, third octaves at 200 and
    250 Hz: 4.8 dB under the summed energy of the microphones; inverted 2.5 dB over it). A close microphone never
    plays another piece (no bleed);
  * the ribbon pair is left out: 1 m behind the overheads it cancels the drums' body against them (snare -8.5 dB
    at 160 Hz at equal gain). The 1950s microphone is a colour, not part of a natural picture;
  * hi-hat and cymbals: the room pair is high-passed at 150 Hz (zero-phase, so no time moves): the room's own
    noise is rumble, and these pieces have nothing down there.
The files are added sample for sample, so the microphones keep the time relation they were recorded with, and
only then cut at the first arrival. No resampling (the library is at 48 kHz), no reverb, no compressor.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal

from core import SR
from core.analysis import loudness_curve, lufs_momentary_max
from core.dsp import raised_cosine, release_curve
from core.paths import cache_dir, library
from core.resample import resample

LIB = "virtuosity_drums"
PRE = 48                   # samples of pre-roll kept before the first arrival (1 ms, faded in); = drumkit_prep.PRE
G_OH_DB = 0.0              # overheads
G_ROOM_DB = -9.0           # room pair
G_CLOSE_DB = -6.0          # snare microphone on the snare, kick microphone on the kick
CLOSE_SIGN = -1.0          # ... inverted (see the module text)
RUMBLE_HZ = 150.0          # high-pass of the room pair for hi-hat and cymbals (2nd order, forward and backward)
FLOOR_DRUM_DB = -76.0      # where a drum take has sunk into the microphones' noise (10 ms frames of the mono sum)
FLOOR_CYM_DB = -86.0       # ... a cymbal take (its room signal is filtered, so the floor is lower)
FLAM_ATTACK = 0.002        # s: a flam's main stroke gets as much room before its loud part as a single stroke has

_RUMBLE = signal.butter(2, RUMBLE_HZ, "high", fs=SR, output="sos")
_BUZZ = signal.butter(4, 1500.0, "high", fs=SR, output="sos")      # where a roll's strokes show: the wires and the stick


@dataclass(frozen=True)
class Stroke:
    folder: str               # folder of the piece under Samples/<microphone>/
    art: str                  # articulation: the file is <microphone>_<folder>_<art>[_vl<layer>][_rr<take>].<ext>
    max_len: float            # s, cap of the prepared take (the tail fade ends by then)
    close: str = ""           # "snaremic" | "kickmic" | "": the close microphone that belongs to this piece
    cymbal: bool = False      # hi-hat and cymbals: room pair high-passed, lower noise floor
    kind: str = "hit"         # "hit": one-shots in layers and takes | "roll": a continuous roll with loop points
    arrive_db: float = 0.0    # 0: an impact, cut at its first arrival (-30 dB of the early peak). Below 0: two
    #                           cymbals closing have no impact; cut where the 1 ms level first comes within this
    #                           many dB of its early maximum (the foot's noise before that is dropped)
    lead: bool = False        # a flam: the take keeps its grace note, the event is the main stroke
    semis: float = 0.0        # pitch shift (resampling: a smaller, shorter instrument)
    ext: str = "flac"


SN, KI = "snaremic", "kickmic"
STROKES = {
    # ---- kick: the same drum with the snare's wires on (they answer every stroke) and off
    "j_kick": Stroke("kick", "snon", 3.1, close=KI),
    "j_kick_off": Stroke("kick", "snoff", 3.1, close=KI),
    # ---- snare (wires on)
    "j_snare": Stroke("snare", "center", 2.6, close=SN),
    "j_snare_off": Stroke("snare", "offcenter", 2.6, close=SN),
    "j_rimshot": Stroke("snare", "rimshot", 2.8, close=SN),
    "j_cross": Stroke("snare", "crossstick", 2.9, close=SN),
    "j_flam": Stroke("snare", "flam", 2.8, close=SN, lead=True),
    "j_buzz": Stroke("snare", "buzz", 2.6, close=SN),
    "j_muted": Stroke("snare", "muted", 1.5, close=SN),
    "j_half": Stroke("snare", "halfopen", 1.5, close=SN),
    "j_stickshot": Stroke("snare", "stickshot1", 2.3, close=SN),
    "j_stickshot2": Stroke("snare", "stickshot2", 1.5, close=SN),
    "j_roll": Stroke("snare", "roll", 15.0, close=SN, kind="roll", ext="wav"),
    # ---- snare with the wires off
    "j_wo": Stroke("snareoff", "center", 2.2, close=SN),
    "j_wo_off": Stroke("snareoff", "offcenter", 2.2, close=SN),
    "j_wo_roll": Stroke("snareoff", "roll", 13.0, close=SN, kind="roll", ext="wav"),
    # ---- toms (no close microphone of their own)
    "j_tom_hi": Stroke("htom", "center", 3.1),
    "j_tom_hi_off": Stroke("htom", "offcenter", 3.1),
    "j_tom_lo": Stroke("ltom", "center", 5.3),
    "j_tom_lo_off": Stroke("ltom", "offcenter", 5.3),
    "j_tom_lo_rim": Stroke("ltom", "rimshot", 5.0),
    "j_tom_lo_cross": Stroke("ltom", "crossstick", 2.9),
    "j_tom_lo_muted": Stroke("ltom", "muted", 2.5),
    "j_tom_lo_half": Stroke("ltom", "halfopen", 2.6),
    # ---- hi-hat
    "j_hat_closed": Stroke("hh", "closed", 0.8, cymbal=True),
    "j_hat_half": Stroke("hh", "half", 2.0, cymbal=True),
    "j_hat_34": Stroke("hh", "34", 8.0, cymbal=True),
    "j_hat_open": Stroke("hh", "open", 8.0, cymbal=True),
    "j_hat_pedal": Stroke("hh", "pedal", 2.4, cymbal=True, arrive_db=-12.0),
    "j_hat_splash": Stroke("hh", "splash", 4.6, cymbal=True, arrive_db=-12.0),
    # ---- cymbals
    "j_ride": Stroke("ride", "ride", 8.0, cymbal=True),
    "j_ride_bell": Stroke("ride", "bell", 8.0, cymbal=True),
    "j_crash": Stroke("crash", "crash", 8.0, cymbal=True),
    "j_splash": Stroke("crash", "crash", 4.5, cymbal=True, semis=7.0),
    "j_sizzle": Stroke("crash", "sizzle", 8.0, cymbal=True),
    "j_flat": Stroke("flatride", "ride", 8.0, cymbal=True),
    "j_flat_crash": Stroke("flatride", "crash", 8.0, cymbal=True),
}


# ================================================================================================ processing
def frame_db(x: np.ndarray, hop: float = 0.01) -> np.ndarray:
    m = x.mean(axis=1) if x.ndim == 2 else x
    w = max(1, int(hop * SR))
    nf = len(m) // w
    if nf == 0:
        return np.array([-200.0])
    return 10.0 * np.log10((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)


def level_1ms(x: np.ndarray) -> np.ndarray:
    """Level of the louder channel in frames of 1 ms (dB)."""
    a = np.maximum(np.abs(x[:, 0]), np.abs(x[:, 1]))
    nf = len(a) // 48
    return 10.0 * np.log10((a[: nf * 48].reshape(nf, 48) ** 2).mean(axis=1) + 1e-20)


def fade_tail(y: np.ndarray, floor_db: float, start_db: float = -45.0, end_db: float = -66.0, min_fade: float = 0.06) -> np.ndarray:
    """Fade the natural decay out between the points where the 10 ms envelope first falls start_db and end_db
    below its peak, then cut (the folder's method). New here: the microphones' noise. A soft take reaches it long
    before it is 45 dB under its own peak, so the fade also begins 6 dB over the noise floor and ends on it; a
    ghost note does not carry a second of room noise behind it. A take that never gets that quiet inside its
    cap is faded over its last 30 %."""
    env = frame_db(y)
    w = int(0.01 * SR)
    ip = int(np.argmax(env))
    after = env[ip:]
    ia = np.nonzero(after < max(env[ip] + start_db, floor_db + 6.0))[0]
    ib = np.nonzero(after < max(env[ip] + end_db, floor_db))[0]
    n = len(y)
    b = min(n, (ip + int(ib[0])) * w) if len(ib) else n
    if len(ia):
        a = (ip + int(ia[0])) * w
    else:
        a = n - max(int(min_fade * SR), int(0.3 * (n - ip * w)))
    a = max(ip * w, min(a, b - int(min_fade * SR)))
    out = y[:b].copy()
    if b > a:
        out[a:b] *= release_curve(b - a, 3.0)[:, None]
    return out


def path(st: Stroke, mic: str, tag: str) -> Path:
    return library(LIB) / "Samples" / mic / st.folder / f"{mic}_{st.folder}_{st.art}{tag}.{st.ext}"


def read_mix(st: Stroke, tag: str) -> tuple[np.ndarray, np.ndarray]:
    """One take as the stereo mix of its microphones, and the same without the room pair (the room is 6 ms
    behind the others and carries the rumble: the first arrival is looked for without it). The files are added
    sample for sample from their first sample, which keeps the arrival times the microphones recorded."""
    def rd(mic):
        x, sr = sf.read(str(path(st, mic, tag)), dtype="float64", always_2d=True)
        if sr != SR:
            raise ValueError(f"{path(st, mic, tag).name}: {sr} Hz, expected {SR}")
        return x

    oh, room = rd("oh"), rd("room")
    if oh.shape[1] != 2 or room.shape[1] != 2 or len(room) != len(oh):
        raise ValueError(f"{st.folder}_{st.art}{tag}: overheads and room pair must be stereo and equally long")
    head = oh * 10.0 ** (G_OH_DB / 20.0)
    if st.close:
        c = rd(st.close)
        if c.shape[1] != 1 or len(c) != len(oh):
            raise ValueError(f"{st.folder}_{st.art}{tag}: the close microphone must be mono and as long as the overheads")
        head = head + c * (CLOSE_SIGN * 10.0 ** (G_CLOSE_DB / 20.0))          # centred: the same in both channels
    if st.cymbal:
        room = signal.sosfiltfilt(_RUMBLE, room, axis=0)
    return head + room * 10.0 ** (G_ROOM_DB / 20.0), head


def first_arrival(head: np.ndarray, st: Stroke) -> int:
    """Sample of the stroke's first arrival: first sample above -30 dB of the peak of the first 60 ms (the
    folder's rule). The softest takes are less than 30 dB over the microphones' noise, so the threshold is never
    under twice the largest sample of the file's first 1.5 ms, which is before every stroke of the library
    (the earliest begins after 3.2 ms). For a stroke without an impact (st.arrive_db < 0): the first millisecond
    whose level is within that many dB of the loudest millisecond of the first 150 ms."""
    if st.arrive_db < 0:
        e = level_1ms(head[: int(0.15 * SR)])
        return int(np.argmax(e > e.max() + st.arrive_db)) * 48
    a = np.maximum(np.abs(head[:, 0]), np.abs(head[:, 1]))
    thr = max(a[: int(0.06 * SR)].max() * 10.0 ** (-30.0 / 20.0), 2.0 * a[: int(0.0015 * SR)].max())
    return int(np.argmax(a > thr))


def flam_lead(head: np.ndarray, on: int) -> int:
    """Samples from a flam's first arrival (its grace note) to the event, which is the main stroke.
    The main stroke is where the level jumps: the first millisecond, 8 ms or more after the first arrival, from
    which the next 4 ms rise at least 6 dB (and 60 % of the largest such jump) over the 10 ms before. The event
    lies FLAM_ATTACK before the first millisecond within 6 dB of that stroke's loudest. 0 when there is no jump
    (the softest flam of the library is one stroke to a microphone)."""
    e = level_1ms(head[on: on + int(0.13 * SR)])
    idx = np.arange(8, len(e) - 16)
    rise = np.array([e[i: i + 4].max() - e[max(0, i - 10): i].max() for i in idx])
    if not len(rise) or rise.max() < 6.0:
        return 0
    i0 = int(idx[np.argmax(rise >= max(6.0, 0.6 * rise.max()))])
    top = e[i0: i0 + 15].max()
    j = max(0, i0 - 2)
    j += int(np.argmax(e[j: i0 + 15] > top - 6.0))
    return max(0, j * 48 - int(FLAM_ATTACK * SR))


def prepare_hit(st: Stroke, tag: str) -> tuple[np.ndarray, dict]:
    """Mix, (shift the pitch for a derived stroke,) cut PRE samples before the first arrival (faded in), cap the
    length and fade the tail to silence. float32 (n, 2), and what was found on the way."""
    x, head = read_mix(st, tag)
    if st.semis:
        step = 2.0 ** (st.semis / 12.0)
        x, head = resample(x, step).astype(np.float64), resample(head, step).astype(np.float64)
    on = first_arrival(head, st)
    info = {"src_on": on, "lead": flam_lead(head, on) if st.lead else 0}
    if on < PRE:
        x = np.concatenate([np.zeros((PRE - on, 2)), x])
        on = PRE
    y = x[on - PRE: on - PRE + int(st.max_len * SR)].copy()
    y[:PRE] *= raised_cosine(PRE, True)[:, None]
    y = fade_tail(y, FLOOR_CYM_DB if st.cymbal else FLOOR_DRUM_DB)
    k = min(len(y), int(0.02 * SR))
    y[len(y) - k:] *= raised_cosine(k, False)[:, None]
    return np.ascontiguousarray(y, dtype=np.float32), info


def loop_points(wav: Path) -> tuple[int, int] | None:
    """The first loop of a WAV file's `smpl` chunk (start, end in samples), as the library's player uses it."""
    b = wav.read_bytes()
    i = b.find(b"smpl")
    if i < 0:
        return None
    d = b[i + 8: i + 8 + struct.unpack("<I", b[i + 4: i + 8])[0]]
    if struct.unpack("<I", d[28:32])[0] < 1:
        return None
    _, _, a, e, _, _ = struct.unpack("<IIIIII", d[36:60])
    return int(a), int(e)


def roll_starts(head: np.ndarray, lo: int, hi: int) -> list[int]:
    """Samples in the first half of a roll's steady part (lo..hi) where one of its strokes begins. A stroke of a
    closed roll is a buzz that swells: a pulse of the level above 1.5 kHz (1 ms frames, smoothed over 3) that
    stands 6 dB out of its surroundings (4 or 3 dB where fewer than 20 do); it begins at the quietest
    millisecond of the 25 ms before its peak (measured: 11 to 22 ms before it)."""
    h = signal.sosfilt(_BUZZ, head.sum(axis=1))
    nf = len(h) // 48
    e = 10.0 * np.log10((h[: nf * 48].reshape(nf, 48) ** 2).mean(axis=1) + 1e-20)
    e = np.convolve(e, np.ones(3) / 3.0, "same")
    a, b = lo // 48 + 25, (lo + (hi - lo) // 2) // 48
    for prominence in (6.0, 4.0, 3.0):
        peaks = signal.find_peaks(e[a:b], distance=30, prominence=prominence)[0]
        if len(peaks) >= 20:
            break
    return [int((a + p - 25 + int(np.argmin(e[a + p - 25: a + p]))) * 48) for p in peaks[:48]]


def prepare_roll(st: Stroke, tag: str) -> tuple[np.ndarray, dict]:
    """A continuous roll, whole: mixed, cut at its first stroke, 20 ms fade at its end. Kept beside it: the loop
    points of the file (the steady part of the roll) and places in it where a stroke begins (a roll is started
    at one of them: the recording's own first strokes are an accent, 3 to 5 dB over the roll that follows)."""
    x, head = read_mix(st, tag)
    on = max(PRE, first_arrival(head, st))
    y = x[on - PRE: on - PRE + int(st.max_len * SR)].copy()
    y[:PRE] *= raised_cosine(PRE, True)[:, None]
    k = int(0.02 * SR)
    y[len(y) - k:] *= raised_cosine(k, False)[:, None]
    lp = loop_points(path(st, "oh", tag)) or (int(1.5 * SR) + on, len(x) - int(1.5 * SR))
    a, b = max(0, lp[0] - (on - PRE)), min(len(y) - k, lp[1] - (on - PRE))
    starts = [s - (on - PRE) for s in roll_starts(head, a + (on - PRE), b + (on - PRE))]
    return np.ascontiguousarray(y, dtype=np.float32), {"src_on": on, "lead": 0, "loop": [int(a), int(b)],
                                                       "starts": [int(s) for s in starts if a + PRE <= s < b]}


# ================================================================================================ the cache
_FP = hashlib.sha1(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:12]


def fingerprint() -> str:
    return _FP


def cache_folder() -> Path:
    return cache_dir("drumkit", "jazz_" + _FP)


def takes_on_disk(st: Stroke) -> list[tuple[int, int, str]]:
    """[(layer, take, tag)] of a stroke, softest layer first, from the files of the overheads. The drums have
    layers and no alternate takes (_vl7), the cymbals both (_vl2_rr3), the foot splash only takes (_rr2)."""
    folder = library(LIB) / "Samples" / "oh" / st.folder
    pat = re.compile(re.escape(f"oh_{st.folder}_{st.art}") + r"((?:_vl(\d+))?(?:_rr(\d+))?)\." + st.ext + "$")
    out = []
    for p in folder.iterdir():
        m = pat.match(p.name)
        if m:
            out.append((int(m.group(2) or 1), int(m.group(3) or 1), m.group(1)))
    if not out:
        raise FileNotFoundError(f"no files oh_{st.folder}_{st.art}*.{st.ext} in {folder}")
    return sorted(out)


class Prepared:
    """The prepared takes of one stroke: audio (memory-mapped) and measurements."""

    def __init__(self, name: str, audio: np.ndarray, index: dict):
        self.name = name
        self.audio = audio
        self.entries = index["entries"]            # [{"layer", "take", "off", "n", "lufs", "peak", "lead", ...}]
        self.layers = sorted({e["layer"] for e in self.entries})
        self.by_layer = {L: [e for e in self.entries if e["layer"] == L] for L in self.layers}
        self.level = {L: float(np.mean([e["lufs"] for e in self.by_layer[L]])) for L in self.layers}

    def take(self, e: dict) -> np.ndarray:
        return self.audio[e["off"]: e["off"] + e["n"]]


def _build(name: str, base: Path) -> None:
    st = STROKES[name]
    entries, parts, off = [], [], 0
    for layer, take, tag in takes_on_disk(st):
        if st.kind == "hit":
            y, info = prepare_hit(st, tag)
            lufs = lufs_momentary_max(y[: int(2.0 * SR)])
        else:                                      # a roll: the median momentary loudness of its steady part
            y, info = prepare_roll(st, tag)
            a, b = info["loop"]
            lufs = float(np.median(loudness_curve(y[a:b], 0.4, 0.05)[1]))
        entries.append({"layer": layer, "take": take, "off": off, "n": int(len(y)), "lufs": round(float(lufs), 3),
                        "peak": round(float(20 * np.log10(np.abs(y).max() + 1e-12)), 3), **info})
        parts.append(y)
        off += len(y)
    audio = np.concatenate(parts)
    tag = f".{os.getpid()}.tmp"
    tmp_a, tmp_j = Path(str(base) + ".f32" + tag), Path(str(base) + ".json" + tag)
    audio.tofile(str(tmp_a))
    tmp_j.write_text(json.dumps({"stroke": name, "frames": int(len(audio)), "entries": entries}),
                     encoding="utf-8", newline="\n")
    for tmp, dst in ((tmp_a, Path(str(base) + ".f32")), (tmp_j, Path(str(base) + ".json"))):   # audio first
        try:
            os.replace(tmp, dst)
        except OSError:                            # another process got there first: its files are the same
            try:
                tmp.unlink()
            except OSError:
                pass


@lru_cache(maxsize=None)
def prepared(name: str) -> Prepared:
    """The prepared takes of a stroke, built on first use (a few seconds per stroke) and cached on disk."""
    base = cache_folder() / name
    jp, ap = Path(str(base) + ".json"), Path(str(base) + ".f32")
    for attempt in (0, 1):
        if jp.exists() and ap.exists():
            try:
                index = json.loads(jp.read_text(encoding="utf-8"))
                if ap.stat().st_size == index["frames"] * 8:
                    audio = np.memmap(str(ap), dtype=np.float32, mode="r", shape=(index["frames"], 2))
                    return Prepared(name, audio, index)
            except (ValueError, OSError, KeyError):
                pass
        if attempt == 0:
            _build(name, base)
    raise RuntimeError(f"drumkit_jazz: could not prepare stroke '{name}' in {base.parent}")
