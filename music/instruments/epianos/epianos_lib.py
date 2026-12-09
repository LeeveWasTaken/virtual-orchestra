"""Sources, measurements and the prepared-sample cache of the electric pianos (see README.md).

Sources (all 16-bit 44.1 kHz MONO FLAC, found with core.paths.library):
  rhodes          jRhodes3d by Jeff Learman (CC BY 4.0): jRhodes3d-mono/A_<key>__<note>_<1..5>.flac, a 1977 Rhodes
                  Mark I Stage 73 from the harp connector; layer 1 is the LOUDEST, 5 the softest; 15 keys (F1..C7),
                  65 files, full natural decays (1.4 .. 25 s). The -st and -sv sets are the same takes with a
                  2 cent pitch-shift doubling: not used.
  wurlitzer       Greg Sullivan's E-Pianos (CC BY): "Wurlitzer EP200/Samples/<note><pp|mp|f|ff>.flac", 42 files,
                  0.36 .. 5.6 s, every one CUT while ringing (4 .. 25 dB under its attack)
  electric_grand  same library: "CP80/Samples/<key>-<note>-<PP|MP|F|FF>.flac", a Yamaha CP80, 81 files; 57 are
                  cut while ringing (7 .. 45 dB down after 2.5 .. 22.8 s), the rest fade into their floor
  pianet          same library: "Pianet T/Samples/<key>_<note>_<P|FF|release>.flac", a Hohner Pianet T: 33 notes
                  with full decays (2 .. 37 s) and 16 release sounds (the pad landing on the reed)

The cache (music/.cache/epianos/, git-ignored, rebuilt on demand) holds every note: leading silence trimmed,
continued past its cut by epianos_tail where the recording stops early, converted 44.1 -> 48 kHz AND tuned to equal
temperament in one windowed-sinc pass (core.resample), capped at CAP seconds, as mono float32. Arrays are
memory-mapped at render time. The file name carries a hash of the code that prepares a sample (code_hash: the
functions below that do it, epianos_tail.py, core/resample.py) and of the sample's own parameters: a change of that
code or of the calibration that feeds it makes a new file.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

_MUSIC = Path(__file__).resolve().parents[2]
if str(_MUSIC) not in sys.path:
    sys.path.insert(0, str(_MUSIC))

from core import SR  # noqa: E402
from core.paths import cache_dir, library  # noqa: E402
from core.resample import resample  # noqa: E402
from core.theory import midi_to_hz, name_to_midi  # noqa: E402

import epianos_tail as ET  # noqa: E402

HERE = Path(__file__).resolve().parent
CALIB_PATH = HERE / "calibration.json"
SRC_SR = 44100
CAP = 18.0                 # s kept of a note (a note held longer is rare and far down)
CAP_FADE = 5.0             # s: extra fade (-30 dB) over the last seconds before CAP
PRE_ROLL = 0.0015          # s kept before the onset
# Bands of the attack spectrum, RELATIVE to the fundamental (edges in units of f0): three octaves under the
# fundamental (thump, hum), ONE BAND PER HARMONIC for harmonics 1..16, third-octaves above. A recording read at
# another pitch keeps this spectrum exactly, and the morph EQ, which interpolates between band centres, gives
# every low harmonic its own gain (uniform third-octaves put the 3rd harmonic between two centres, one of them
# an empty band: iteration 2 of the README).
N_HARM = 16
BAND_EDGES = np.concatenate([[0.088, 0.177, 0.354, 0.75], np.arange(1, N_HARM + 1) + 0.5,
                             (N_HARM + 0.5) * 2.0 ** (np.arange(1, 19) / 3.0)])
BAND_CENTRES = np.concatenate([[0.125, 0.25, 0.5], np.arange(1, N_HARM + 1, dtype=float),
                               (N_HARM + 0.5) * 2.0 ** ((np.arange(18) + 0.5) / 3.0)])
N_BANDS = len(BAND_CENTRES)
BAND_T = 0.4               # s of the attack the band spectrum describes (the loudness window)
# high-pass (4th order) at this share of the fundamental: mains hum (50 Hz and 100 Hz, measured 18..30 dB under the
# END of the Wurlitzer files) and the CP80's rumble at 27..43 Hz are not the note. Not for the Rhodes and the
# Pianet: what they have under the fundamental is the thump of their action in the attack.
HP_RATIO = {"wurlitzer": 0.55, "electric_grand": 0.55}

# position of each recorded layer on the dynamic axis d = velocity / 127 (the centre of the velocity range the
# libraries' own SFZ mappings give it)
LAYERS = {
    "rhodes": {"5": 0.30, "4": 0.48, "3": 0.66, "2": 0.82, "1": 0.95},
    "wurlitzer": {"pp": 0.22, "mp": 0.42, "f": 0.62, "ff": 0.86},
    "electric_grand": {"PP": 0.25, "MP": 0.50, "F": 0.72, "FF": 0.92},
    "pianet": {"P": 0.40, "FF": 0.86},
}
TAIL = {"rhodes": None, "wurlitzer": "reed", "electric_grand": "modes", "pianet": None}
# release sounds of the Pianet T: level (dB) the library's SFZ mapping gives each one (set by ear by its mapper,
# kinwie; the notes play at group_volume -2 there, so +2 here)
PIANET_REL_DB = {29: -11, 33: -16, 37: -19, 41: -14, 45: -18, 49: -17, 53: -11, 57: -24, 61: -18, 65: -10, 69: -18,
                 73: -24, 77: -16, 81: -23, 85: -24, 88: -24}


def _root(name: str) -> Path:
    return next(p for p in sorted(library(name).iterdir()) if p.is_dir())


@lru_cache(maxsize=None)
def sources(inst: str) -> tuple[dict, ...]:
    """Every file of one instrument: {"sid", "inst", "key" (MIDI, from the file name), "layer", "kind"
    ("note" | "release"), "file" (path inside the library), "path"}."""
    out = []
    if inst == "rhodes":
        root = _root("jrhodes3d")
        for p in sorted((root / "jRhodes3d-mono").glob("*.flac")):
            m = re.match(r"A_(\d+)__\w+?_(\d)\.flac$", p.name)
            out.append((int(m.group(1)), m.group(2), "note", p, root))
    elif inst == "wurlitzer":
        root = _root("sullivan_epianos")
        for p in sorted((root / "Wurlitzer EP200" / "Samples").glob("*.flac")):
            m = re.match(r"([a-g]b?)(\d)(pp|mp|ff|f)\.flac$", p.name)
            out.append((name_to_midi(m.group(1).capitalize() + m.group(2)), m.group(3), "note", p, root))
    elif inst == "electric_grand":
        root = _root("sullivan_epianos")
        for p in sorted((root / "CP80" / "Samples").glob("*.flac")):
            m = re.match(r"(\d+)-[A-G]#?\d-(PP|MP|FF|F)\.flac$", p.name)
            out.append((int(m.group(1)), m.group(2), "note", p, root))
    elif inst == "pianet":
        root = _root("sullivan_epianos")
        for p in sorted((root / "Pianet T" / "Samples").glob("*.flac")):
            m = re.match(r"(\d+)_[A-G]#?\d_(P|FF|release)\.flac$", p.name)
            kind = "release" if m.group(2) == "release" else "note"
            out.append((int(m.group(1)), m.group(2), kind, p, root))
    else:
        raise KeyError(inst)
    return tuple({"sid": f"{inst}/{key}/{layer}", "inst": inst, "key": key, "layer": layer, "kind": kind,
                  "file": p.relative_to(root).as_posix(), "path": str(p)} for key, layer, kind, p, root in out)


@lru_cache(maxsize=None)
def source(sid: str) -> dict:
    return next(s for s in sources(sid.split("/")[0]) if s["sid"] == sid)


def read_src(s: dict) -> np.ndarray:
    """The file as mono float64 at 44.1 kHz."""
    x, sr = sf.read(s["path"], dtype="float64", always_2d=True)
    assert sr == SRC_SR, (s["path"], sr)
    return x.mean(axis=1)


def trimmed(s: dict) -> np.ndarray:
    """read_src without the silence before the onset (PRE_ROLL kept, with a short fade in), high-passed under the
    fundamental where HP_RATIO says so."""
    m = read_src(s)
    if s["kind"] == "note" and s["inst"] in HP_RATIO:
        # one forward pass: a zero-phase filter would smear the hard cut at the end of these files backwards into
        # the last periods, exactly where the tail continuation takes its measurements
        from scipy.signal import butter, sosfilt
        sos = butter(4, HP_RATIO[s["inst"]] * midi_to_hz(s["key"]), "high", fs=SRC_SR, output="sos")
        m = sosfilt(sos, m)
    a = np.abs(m)
    on = int(np.argmax(a > 0.05 * a.max()))
    m = m[max(0, on - int(PRE_ROLL * SRC_SR)):].copy()
    nf = int(0.0007 * SRC_SR)
    m[:nf] *= 0.5 - 0.5 * np.cos(np.pi * (np.arange(nf) + 0.5) / nf)
    return m


# ------------------------------------------------------------------------------------------ measurements
def envelope_db(m: np.ndarray, sr: int, win: float = 0.05, hop: float = 0.01) -> np.ndarray:
    w, h = int(win * sr), int(hop * sr)
    c = np.concatenate([[0.0], np.cumsum(np.asarray(m, dtype=np.float64) ** 2)])
    starts = np.arange(0, max(1, len(m) - w), h)
    return 10 * np.log10((c[np.minimum(starts + w, len(m))] - c[starts]) / w + 1e-30)


def measure_source(s: dict) -> dict:
    """What a file holds: length, peak, tuning, how far it has decayed at its end, how it ends, its late decay
    rate, and the level of what precedes the onset."""
    from core.analysis import measure_f0
    raw = read_src(s)
    m = trimmed(s)
    T = len(m) / SRC_SR
    e = envelope_db(m, SRC_SR)
    ip = int(np.argmax(e))
    out = {"file": s["file"], "key": s["key"], "layer": s["layer"], "kind": s["kind"], "seconds": round(len(raw) / SRC_SR, 3),
           "peak_dbfs": round(float(20 * np.log10(np.abs(raw).max() + 1e-12)), 2),
           "end_rel_db": round(float(e[-1] - e[ip]), 1),
           "end_sample_dbfs": round(float(20 * np.log10(np.abs(raw[-32:]).max() + 1e-12)), 1)}
    if s["kind"] == "release":
        return out
    f = measure_f0(m, midi_to_hz(s["key"]), t0=min(0.12, 0.2 * T), t1=min(2.0, T), search_cents=150, sr=SRC_SR)
    out["cents"] = round(f["cents"], 2)
    out["f0_method"] = f["method"]
    out["fundamental_rel_db"] = round(f["fundamental_rel_db"], 1)
    # late decay rate: a line through the envelope of the later half (dB / s)
    half = e[max(ip, len(e) // 2):]
    if len(half) >= 10:
        out["late_slope_db_s"] = round(float(-np.polyfit(np.arange(len(half)) * 0.01, half, 1)[0]), 2)
    # is the end of the file still the note, or the recording's noise? share of the energy of the last 0.3 s
    # that sits in its eight strongest spectral lines
    seg = m[-int(0.3 * SRC_SR):]
    S = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
    tot = S.sum() + 1e-30
    lines = 0.0
    for _ in range(8):
        i = int(np.argmax(S))
        lines += S[max(0, i - 3): i + 4].sum()
        S[max(0, i - 3): i + 4] = 0.0
    out["end_tonal"] = round(float(lines / tot), 3)
    # cut while ringing: the file stops far above its own floor, on a tone, and its last samples are not near zero
    out["truncated"] = bool(out["end_rel_db"] > -45.0 and out["end_sample_dbfs"] > -60.0 and out["end_tonal"] >= 0.6)
    b20 = np.nonzero(e[ip:] < e[ip] - 20.0)[0]
    out["t20_s"] = round(float(b20[0]) * 0.01, 2) if len(b20) else None
    return out


def band_hz(f0: float) -> np.ndarray:
    return f0 * BAND_CENTRES


def band_db(x: np.ndarray, f0: float, sr: int = SR) -> np.ndarray:
    """Power (dB) in the bands of BAND_EDGES x f0 over the first BAND_T seconds of a mono note (-200 dB for a
    band beyond 0.45 sr)."""
    seg = np.asarray(x[: int(BAND_T * sr)], dtype=np.float64)
    if len(seg) < 256:
        return np.full(N_BANDS, -200.0)
    w = np.hanning(len(seg))
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 4)))
    P = np.abs(np.fft.rfft(seg * w, nfft)) ** 2 / (w ** 2).sum()
    f = np.fft.rfftfreq(nfft, 1 / sr)
    edges = f0 * BAND_EDGES
    idx = np.searchsorted(f, edges)
    out = np.full(N_BANDS, -200.0)
    for i in range(N_BANDS):
        if edges[i] < 0.45 * sr and idx[i + 1] > idx[i]:
            out[i] = 10 * np.log10(P[idx[i]: idx[i + 1]].sum() + 1e-20)
    return out


# ------------------------------------------------------------------------------------------ calibration, cache
@lru_cache(maxsize=1)
def _calib_cached(mtime: float) -> dict:
    return json.loads(CALIB_PATH.read_text(encoding="utf-8"))


def calibration() -> dict:
    if not CALIB_PATH.exists():
        raise FileNotFoundError(f"{CALIB_PATH} missing: run python music/instruments/epianos/epianos_calibrate.py")
    return _calib_cached(CALIB_PATH.stat().st_mtime)


@lru_cache(maxsize=2)
def code_hash(with_tail: bool) -> str:
    """Hash of the code that fills the cache: the functions of this module that prepare a sample and
    core/resample.py; for a sample whose tail is continued, the whole of epianos_tail.py as well."""
    import inspect
    h = hashlib.sha1()
    for fn in (read_src, trimmed, envelope_db, process):
        h.update(inspect.getsource(fn).replace("\r\n", "\n").encode())
    h.update(repr((SRC_SR, CAP, CAP_FADE, PRE_ROLL, sorted(HP_RATIO.items()))).encode())
    for p in (_MUSIC / "core" / "resample.py",) + ((HERE / "epianos_tail.py",) if with_tail else ()):
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:12]


def _params(sid: str, cal: dict) -> dict:
    """What decides a cached file besides the code: tuning and the bounds of the tail's decay rate."""
    c = cal["samples"][sid]
    return {"tune": round(float(c.get("tune_cents", 0.0)), 3), "tail": c.get("tail_kind"),
            "bounds": [round(float(v), 5) for v in c.get("alpha_bounds", [])]}


def cache_path(sid: str, cal: dict) -> Path:
    s = source(sid)
    size = Path(s["path"]).stat().st_size
    prm = _params(sid, cal)
    key = json.dumps([code_hash(bool(prm["tail"])), s["file"], size, prm, CAP, CAP_FADE, SR], sort_keys=True)
    h = hashlib.sha1(key.encode()).hexdigest()[:16]
    return cache_dir("epianos") / f"{sid.replace('/', '_').replace('#', 's')}_{h}.npy"


def process(sid: str, cal: dict) -> tuple[np.ndarray, dict]:
    """One file -> the prepared 48 kHz mono note (float64) and what was done to it."""
    s = source(sid)
    p = _params(sid, cal)
    m = trimmed(s)
    info: dict = {}
    if s["kind"] == "release":
        y = resample(m, SRC_SR / SR).astype(np.float64)
        nf = min(len(y) // 2, int(0.004 * SR))
        y[len(y) - nf:] *= 0.5 + 0.5 * np.cos(np.pi * (np.arange(nf) + 0.5) / nf)
        return y, info
    f_src = midi_to_hz(s["key"]) * 2.0 ** (-p["tune"] / 1200.0)      # the file's own fundamental
    if p["tail"]:
        bounds = tuple(p["bounds"]) if p["bounds"] else None
        # CAP is counted after the tuning, a little more is harmless
        m, info = ET.extend(m, SRC_SR, f_src, max_len=CAP * 1.02, kind=p["tail"], alpha_bounds=bounds)
    else:
        # full decay: stop where the note meets the recording's floor (6 dB above the 3rd percentile), + 50 ms
        e = envelope_db(m, SRC_SR)
        ip = int(np.argmax(e))
        floor = float(np.percentile(e[ip:], 3)) if len(e) > ip + 10 else float(e[-1])
        below = np.nonzero(e[ip:] < floor + 6.0)[0]
        if len(below):
            m = m[: min(len(m), int((ip + below[0]) * 0.01 * SRC_SR + 0.05 * SRC_SR))]
        info["kept_s"] = round(len(m) / SRC_SR, 2)
    step = (SRC_SR / SR) * 2.0 ** (p["tune"] / 1200.0)
    n_out = int(min(CAP * SR, np.floor((len(m) - 1) / step)))
    y = resample(m, step, out_len=n_out, start=0.0).astype(np.float64)
    y -= y.mean() * (abs(y.mean()) > 1e-5)
    # the end: where a note reaches CAP an extra exponential fade over CAP_FADE; always a short fade to zero
    if n_out >= int(CAP * SR) - 1:
        nf = int(CAP_FADE * SR)
        y[-nf:] *= 10 ** (-30.0 * np.linspace(0.0, 1.0, nf) / 20.0)
    nz = min(len(y) // 4, int((0.25 if not p["tail"] else 0.05) * SR))
    y[len(y) - nz:] *= 0.5 + 0.5 * np.cos(np.pi * (np.arange(nz) + 0.5) / nz)
    info["seconds"] = round(len(y) / SR, 2)
    return y, info


def build_cached(sid: str, cal: dict | None = None) -> Path:
    cal = cal or calibration()
    cp = cache_path(sid, cal)
    if cp.exists():
        return cp
    y, _ = process(sid, cal)
    tmp = cp.with_name(cp.stem + f".tmp{np.random.default_rng().integers(1 << 30)}.npy")
    np.save(tmp, y.astype(np.float32))
    tmp.replace(cp)
    return cp


_MM: dict[str, np.ndarray] = {}


def load(sid: str) -> np.ndarray:
    """Memory-mapped prepared note (48 kHz mono float32) for a sample id, e.g. 'rhodes/62/3'."""
    a = _MM.get(sid)
    if a is None:
        a = np.load(build_cached(sid), mmap_mode="r")
        _MM[sid] = a
    return a


def prune_cache(cal: dict) -> int:
    """Remove cached files no current sample maps to (older code or calibration). Returns how many."""
    keep = {cache_path(sid, cal).name for sid in cal["samples"]}
    n = 0
    for p in cache_dir("epianos").glob("*.npy"):
        if p.name not in keep and ".tmp" not in p.name:
            p.unlink()
            n += 1
    return n
