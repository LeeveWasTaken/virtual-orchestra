"""drumkit: the catalogue of Big Rusty Drums strokes, their preparation and the disk cache of the prepared audio.

Everything that decides what is IN the cache lives in this file: which files make a stroke, which microphones
are mixed at which gain and position, and the processing (mix, 44.1 -> 48 kHz, onset trim, tail fade) with the
measurements stored beside the audio (momentary-max loudness and peak of every take). The cache folder is named
after the hash of this file (line endings normalised), so any change here rebuilds it and rendering code in the
other modules can change without touching it. `music/.cache/drumkit/<hash>/<stroke>.f32 + .json`, memory-mapped.

The library (Karoryfer Big Rusty Drums 1.100, CC0): every stroke recorded on a mono close microphone (snare: top
and bottom; kick: its own) and a stereo pair of overheads, 44.1 kHz 16 bit, files cut at the close microphone's
first arrival; the overheads arrive 1.0 to 2.9 ms later in the same file (measured), and that relation is kept.

The mix (see README "The microphone mix"):
  * gains: the defaults of the library's own player (Programs/default/01-full.sfz: amplitude_ccN x set_ccN / 127),
    made by people who could hear it: drums mostly close, cymbals mostly overheads;
  * the overheads are recorded from the drummer's seat (hi-hat left, floor toms right); the two channels are
    swapped so the kit is seen from the audience, like every other instrument of the orchestra;
  * each mono close microphone is panned where the overheads show the piece (0.3 per ms of arrival-time lead
    + 0.05 per dB of level lead, measured on the two loudest layers), so both microphones agree;
  * snare: the overheads' 1.3 dB lean is trimmed away, so the snare is centred; kick: close microphone only, as in
    the library's default, so it is centred and mono.
No reverb, no equaliser, no compressor.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

from core import SR
from core.analysis import loudness_curve, lufs_momentary_max
from core.dsp import raised_cosine, release_curve
from core.paths import cache_dir, library
from core.resample import convert_rate, resample

LIB = "big_rusty_drums"
PRE = 48                   # samples of pre-roll kept before the first arrival (1 ms, faded in)
ONSET_DB = -30.0           # first arrival = first sample above the peak of the first 60 ms + ONSET_DB


def _g(amplitude: float, cc: float) -> float:
    """Gain in dB of a region of the library's player: amplitude_ccN percent at controller value cc."""
    return float(20.0 * np.log10(amplitude / 100.0 * cc / 127.0))


# the player's defaults: (close, overheads) in dB
G_SNARE = (("btm", _g(100, 100)), ("top", _g(100, 40)), ("oh", _g(100, 60)))      # -2.1, -10.0, -6.5
G_KICK = (("kick", _g(100, 100)),)                                                # -2.1, overheads off
G_TOM = (("cl", _g(100, 100)), ("oh", _g(100, 70)))                               # -2.1, -5.2
G_HAT = (("cl", _g(70, 100)), ("oh", _g(70, 100)))                                # -5.2, -5.2
G_HAT_BRUSH = (("cl", _g(80, 100)), ("oh", _g(80, 100)))                          # -4.0, -4.0
G_CRASH = (("cl", _g(70, 40)), ("oh", _g(70, 100)))                               # -13.1, -5.2
G_RIDE = (("cl", _g(60, 40)), ("oh", _g(60, 100)))                                # -14.5, -6.5
G_CYM_BRUSH = (("cl", _g(100, 40)), ("oh", _g(100, 100)))                         # -10.0, -2.1
G_STACK = (("cl", _g(44, 40)), ("oh", _g(44, 100)))                               # -17.2, -9.2


@dataclass(frozen=True)
class Piece:
    folder: str               # folder under Samples/
    pan: float                # audience view: -1 left .. +1 right (where the close microphone is placed)
    oh_lean_db: float = 0.0   # level lean of the overheads to remove (dB, left minus right as recorded)


# pan = 0.3 x (ms the left overhead leads) + 0.05 x (dB the left overhead is louder), as recorded = from the
# drummer's seat; the drummer's left is the audience's right, so the value is used unchanged as audience pan.
PIECES = {
    "kick": Piece("kick_24", 0.0),
    "kick_open": Piece("kick_24_nodamp", 0.0),
    "snare": Piece("snare_14", 0.0, oh_lean_db=-1.3),     # measured -1.3 dB / 0.07 ms: centre
    "hat": Piece("hihat_14", 0.40),                        # +1.15 ms / +1.0 dB
    "tom14": Piece("tom_14", -0.13),                       # -0.11 ms / -1.9 dB
    "tom15": Piece("tom_15", -0.53),                       # -1.26 ms / -3.0 dB
    "tom18": Piece("tom_18", -0.63),                       # -1.51 ms / -3.6 dB
    "tom22": Piece("tom_22", -0.80),                       # -2.34 ms / -2.6 dB (0.83, kept inside 0.8)
    "crash": Piece("crash_17", 0.33),                      # +0.77 ms / +1.9 dB
    "china": Piece("china_18", -0.19),                     # -0.33 ms / -1.9 dB (the two measures disagree)
    "ride": Piece("ride_22", -0.30),                       # bow -0.21, bell -0.34, edge -0.37
    "sizzle_crash": Piece("crash_sizzle_17", 0.18),        # +0.77 ms / -1.0 dB
    "sizzle_ride": Piece("ride_sizzle_19", -0.55),         # -0.92 ms / -5.5 dB
    "stack": Piece("stack_3_layer", -0.07),                # +0.27 ms / -3.0 dB
}


@dataclass(frozen=True)
class Stroke:
    piece: str
    art: str                  # folder of the articulation inside the piece
    stem: str                 # file name without _vl<layer>_rr<take> (stirs: _dl<level>_rr<take>)
    mics: tuple               # ((microphone folder, gain dB), ...); "oh" is the stereo pair
    max_len: float            # s, cap of the prepared take (the tail fade ends by then)
    semis: float = 0.0        # pitch shift (resampling: a smaller, shorter instrument)
    kind: str = "hit"         # "hit": one-shots in layers and takes | "loop": continuous brush noise in levels
    ext: str = "flac"


STROKES = {
    # ---- sticks (and the pedals, which both kits share)
    "kick": Stroke("kick", "kick", "k", G_KICK, 1.7),
    "kick_open": Stroke("kick_open", "kick", "k_nodamp", G_KICK, 3.6),
    "sidestick": Stroke("snare", "sidestick", "sn_ss", G_SNARE, 1.3),
    "snare": Stroke("snare", "center", "sn_center", G_SNARE, 1.93),
    "snare_edge": Stroke("snare", "edge", "sn_edge", G_SNARE, 1.6),
    "rimshot": Stroke("snare", "rimshot", "sn_rims", G_SNARE, 1.63),
    "tom14": Stroke("tom14", "center", "t14", G_TOM, 2.5),
    "tom15": Stroke("tom15", "center", "t15", G_TOM, 2.34),
    "tom18": Stroke("tom18", "center", "t18", G_TOM, 2.27),
    "tom22": Stroke("tom22", "center", "t22", G_TOM, 2.98),
    "hat_tight": Stroke("hat", "tc", "ht_tc", G_HAT, 1.4),
    "hat_closed": Stroke("hat", "cl", "ht_cl", G_HAT, 1.24),
    "hat_loose": Stroke("hat", "lc", "ht_lc", G_HAT, 1.85),
    "hat_quarter": Stroke("hat", "qo", "ht_qo", G_HAT, 2.08),
    "hat_half": Stroke("hat", "ho", "ht_ho", G_HAT, 3.79),
    "hat_open": Stroke("hat", "open", "ht_open", G_HAT, 6.0),
    "hat_pedal": Stroke("hat", "chik", "ht_chik", G_HAT, 1.8),
    "hat_splash": Stroke("hat", "footspl", "ht_footspl", G_HAT, 4.5),
    "crash": Stroke("crash", "cr", "cr", G_CRASH, 8.0),
    "splash": Stroke("crash", "cr", "cr", G_CRASH, 4.5, semis=7.0),
    "china": Stroke("china", "cn", "cn", G_CRASH, 6.5),
    "ride": Stroke("ride", "rd", "rd", G_RIDE, 7.0),
    "ride_bell": Stroke("ride", "bl", "rd_bl", G_RIDE, 6.0),
    "ride_edge": Stroke("ride", "ed", "rd_ed", G_RIDE, 8.0),
    "sizzle_crash": Stroke("sizzle_crash", "cr", "crs", G_RIDE, 7.0),
    "sizzle_ride": Stroke("sizzle_ride", "rd", "rds", G_RIDE, 7.0),
    "stack": Stroke("stack", "ed", "st_ed", G_STACK, 4.0),
    # ---- brushes
    "b_snare": Stroke("snare", "brush", "sn_b", G_SNARE, 1.44),
    "b_dig": Stroke("snare", "bdig", "sn_bdig", G_SNARE, 1.45),
    "b_tom14": Stroke("tom14", "brush", "t14_b", G_TOM, 1.76),
    "b_tom15": Stroke("tom15", "brush", "t15_b", G_TOM, 1.76),
    "b_tom18": Stroke("tom18", "brush", "t18_b", G_TOM, 2.0),
    "b_tom22": Stroke("tom22", "brush", "t22_b", G_TOM, 2.09),
    "b_hat_tight": Stroke("hat", "tc_brush", "ht_tc_b", G_HAT_BRUSH, 1.22),
    "b_hat_closed": Stroke("hat", "cl_brush", "ht_cl_b", G_HAT_BRUSH, 1.46),
    "b_hat_loose": Stroke("hat", "lc_brush", "ht_lc_b", G_HAT_BRUSH, 1.61),
    "b_hat_quarter": Stroke("hat", "qo_brush", "ht_qo_b", G_HAT_BRUSH, 1.95),
    "b_hat_half": Stroke("hat", "ho_brush", "ht_ho_b", G_HAT_BRUSH, 4.54),
    "b_hat_open": Stroke("hat", "open_brush", "ht_open_b", G_HAT_BRUSH, 6.0),
    "b_crash": Stroke("crash", "brush", "cr_b", G_CYM_BRUSH, 5.5),
    "b_china": Stroke("china", "brush", "cn_b", G_CYM_BRUSH, 5.5),
    "b_ride": Stroke("ride", "brush", "rd_b", G_CYM_BRUSH, 5.5),
    "b_sizzle_crash": Stroke("sizzle_crash", "brush", "crs_b", G_CYM_BRUSH, 5.5),
    "b_sizzle_ride": Stroke("sizzle_ride", "brush", "rds_b", G_CYM_BRUSH, 5.5),
    "b_stir_snare": Stroke("snare", "bstir", "sn_stir", G_SNARE, 13.0, kind="loop", ext="wav"),
    "b_flutter_snare": Stroke("snare", "bflutter", "sn_flutter", G_SNARE, 6.3, kind="loop", ext="wav"),
    "b_stir_tom18": Stroke("tom18", "bstir", "t18_stir", G_TOM, 13.0, kind="loop", ext="wav"),
}


# ================================================================================================ processing
def pan_gains(pan: float) -> tuple[float, float]:
    """Constant-power pan of a mono microphone; centre = unity in both channels."""
    th = (float(np.clip(pan, -1.0, 1.0)) + 1.0) * np.pi / 4.0
    return float(np.cos(th) * np.sqrt(2.0)), float(np.sin(th) * np.sqrt(2.0))


def frame_db(x: np.ndarray, hop: float = 0.01) -> np.ndarray:
    m = x.mean(axis=1) if x.ndim == 2 else x
    w = max(1, int(hop * SR))
    nf = len(m) // w
    if nf == 0:
        return np.array([-200.0])
    return 10.0 * np.log10((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)


def fade_tail(y: np.ndarray, start_db: float = -45.0, end_db: float = -66.0, min_fade: float = 0.06) -> np.ndarray:
    """Fade the natural decay out between the points where the 10 ms envelope first falls start_db and end_db
    below its peak, then cut; a take that never gets that quiet inside its cap is faded over its last 30 %.
    (The method of drums_engine.fade_tail, written again here: instrument folders do not import each other.)"""
    env = frame_db(y)
    w = int(0.01 * SR)
    ip = int(np.argmax(env))
    after = env[ip:]
    ia = np.nonzero(after < env[ip] + start_db)[0]
    ib = np.nonzero(after < env[ip] + end_db)[0]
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


def read_mix(st: Stroke, tag: str) -> np.ndarray:
    """One take as the stereo mix of its microphones at the library's own rate (44.1 kHz): the files are added
    sample for sample from their first sample, which keeps the arrival times the microphones recorded."""
    piece = PIECES[st.piece]
    root = library(LIB) / "Samples" / piece.folder / st.art
    out = None
    for mic, gain_db in st.mics:
        x, sr = sf.read(str(root / mic / f"{st.stem}_{tag}.{st.ext}"), dtype="float64", always_2d=True)
        if sr != 44100:
            raise ValueError(f"{st.stem}_{tag}: {sr} Hz, expected 44100")
        g = 10.0 ** (gain_db / 20.0)
        if x.shape[1] == 1:                       # close microphone: panned
            gl, gr = pan_gains(piece.pan)
            y = np.stack([x[:, 0] * gl, x[:, 0] * gr], axis=1) * g
        else:                                     # overheads: seen from the audience, lean removed
            h = 10.0 ** (piece.oh_lean_db / 40.0)                      # left / right as recorded: / h, * h
            y = np.stack([x[:, 1] * h, x[:, 0] / h], axis=1) * g
        if out is None:
            out = y
        else:
            n = max(len(out), len(y))
            if len(out) < n:
                out = np.concatenate([out, np.zeros((n - len(out), 2))])
            out[: len(y)] += y
    return out


def prepare_hit(st: Stroke, tag: str) -> np.ndarray:
    """Mix, convert to 48 kHz (and shift the pitch for a derived stroke), cut PRE samples before the first
    arrival (faded in), cap the length and fade the tail to silence. float32 (n, 2)."""
    x = read_mix(st, tag)
    if st.semis:
        x = resample(x, (44100.0 / SR) * 2.0 ** (st.semis / 12.0)).astype(np.float64)
    else:
        x = convert_rate(x, 44100, SR).astype(np.float64)
    a = np.maximum(np.abs(x[:, 0]), np.abs(x[:, 1]))
    thr = a[: int(0.06 * SR)].max() * 10.0 ** (ONSET_DB / 20.0)
    on = int(np.argmax(a > thr))
    if on < PRE:
        x = np.concatenate([np.zeros((PRE - on, 2)), x])
        on = PRE
    y = x[on - PRE: on - PRE + int(st.max_len * SR)].copy()
    y[:PRE] *= raised_cosine(PRE, True)[:, None]
    y = fade_tail(y)
    k = min(len(y), int(0.02 * SR))
    y[len(y) - k:] *= raised_cosine(k, False)[:, None]
    return np.ascontiguousarray(y, dtype=np.float32)


def prepare_loop(st: Stroke, tag: str) -> np.ndarray:
    """A continuous recording (brush stir, flutter): mixed and converted, whole, with 20 ms fades at the ends."""
    y = convert_rate(read_mix(st, tag), 44100, SR).astype(np.float64)[: int(st.max_len * SR)]
    k = int(0.02 * SR)
    y[:k] *= raised_cosine(k, True)[:, None]
    y[len(y) - k:] *= raised_cosine(k, False)[:, None]
    return np.ascontiguousarray(y, dtype=np.float32)


# ================================================================================================ the cache
_FP = hashlib.sha1(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:12]


def fingerprint() -> str:
    return _FP


def takes_on_disk(st: Stroke) -> list[tuple[int, int, str]]:
    """[(layer, take, tag)] of a stroke, softest layer first, from the files of its first microphone."""
    piece = PIECES[st.piece]
    folder = library(LIB) / "Samples" / piece.folder / st.art / st.mics[0][0]
    pat = re.compile(re.escape(st.stem) + r"_((?:(?:vl|dl)(\d+)_)?rr(\d+))\." + st.ext + "$")
    out = []
    for p in folder.iterdir():
        m = pat.match(p.name)
        if m:
            out.append((int(m.group(2) or 1), int(m.group(3)), m.group(1)))
    if not out:
        raise FileNotFoundError(f"no files {st.stem}_*.{st.ext} in {folder}")
    return sorted(out)


class Prepared:
    """The prepared takes of one stroke: audio (memory-mapped) and measurements."""

    def __init__(self, name: str, audio: np.ndarray, index: dict):
        self.name = name
        self.audio = audio
        self.entries = index["entries"]            # [{"layer", "take", "off", "n", "lufs", "peak"}]
        self.layers = sorted({e["layer"] for e in self.entries})
        self.by_layer = {L: [e for e in self.entries if e["layer"] == L] for L in self.layers}
        self.level = {L: float(np.mean([e["lufs"] for e in self.by_layer[L]])) for L in self.layers}

    def take(self, e: dict) -> np.ndarray:
        return self.audio[e["off"]: e["off"] + e["n"]]


def _build(name: str, base: Path) -> None:
    st = STROKES[name]
    entries, parts, off = [], [], 0
    for layer, take, tag in takes_on_disk(st):
        y = prepare_hit(st, tag) if st.kind == "hit" else prepare_loop(st, tag)
        if st.kind == "hit":
            lufs = lufs_momentary_max(y[: int(2.0 * SR)])
        else:                                      # continuous: the median momentary loudness
            lufs = float(np.median(loudness_curve(y, 0.4, 0.05)[1]))
        entries.append({"layer": layer, "take": take, "off": off, "n": int(len(y)), "lufs": round(float(lufs), 3),
                        "peak": round(float(20 * np.log10(np.abs(y).max() + 1e-12)), 3)})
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
    base = cache_dir("drumkit", _FP) / name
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
    raise RuntimeError(f"drumkit: could not prepare stroke '{name}' in {base.parent}")
