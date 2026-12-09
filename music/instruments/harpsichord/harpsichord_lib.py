"""The harpsichord's sources: which VCSL recordings (CC0) make which model, choir and key; pitch measurement;
the committed calibration.

Two models (README.md says why):
  main     VCSL "Chordophones/Zithers/Harpsichord, Unk": one 8' choir, EVERY key recorded (61 strings, F1..F6),
           a release recording for every key. The default.
  flemish  VCSL ".../Harpsichord, Flemish": an 8' choir ("Low") and a 4' choir ("High"), recorded every whole
           tone, far microphones. Registers 8, 4 and 8+4.

File names are one octave LOW against MIDI (C4 = 60) in every one of these folders: "Harpsi4_Sus_Main_A3" sounds
A4 = 440 Hz (measured, survey.json). A choir is a set of strings; `sound` is the MIDI pitch a recording sounds.
The 8' string of key k sounds k, the 4' string of key k sounds k + 12.
"""
from __future__ import annotations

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

from core.paths import library  # noqa: E402
from core.theory import name_to_midi  # noqa: E402

HERE = Path(__file__).resolve().parent
CALIB_PATH = HERE / "calibration.json"
ZITHERS = ("Chordophones", "Zithers")
NAME_OCTAVE = 12          # sounding pitch = the pitch the file name gives + 12 (all five VCSL harpsichords)

MODELS = {
    "main": {
        "folder": "Harpsichord, Unk",
        "title": "five-octave harpsichord, maker unknown (VCSL 'Harpsichord, Unk')",
        "choirs": {"8": {"sus": "Sustains", "rel": "Releases", "transpose": 0}},
        "registers": {"8": ["8"]},
        "rumble_hp_hz": 0.0,          # nothing to remove: below the strings there is only the soundboard's knock
    },
    "flemish": {
        "folder": "Harpsichord, Flemish",
        "title": "Flemish harpsichord, 8' and 4' (VCSL 'Harpsichord, Flemish', far microphones)",
        "choirs": {"8": {"sus": "Sustains/Low", "rel": "Releases/Low", "transpose": 0},
                   "4": {"sus": "Sustains/High", "rel": "Releases/High", "transpose": 12}},
        "registers": {"8": ["8"], "4": ["4"], "8+4": ["8", "4"]},
        "rumble_hp_hz": 80.0,         # room rumble at 35..47 Hz: a high-pass at min(half the string's f0, 80 Hz)
    },
}
DEFAULT_MODEL, DEFAULT_REGISTER = "main", "8"
REGISTER_ALIASES = {"8'": "8", "4'": "4", "8'+4'": "8+4", "4+8": "8+4", "8 + 4": "8+4", "coupled": "8+4", "tutti": "8+4"}

_NOTE = re.compile(r"_([A-G]#?-?\d)_")
_RR = re.compile(r"_rr(\d)")


def lib_root(model: str) -> Path:
    return library("vcsl").joinpath(*ZITHERS, MODELS[model]["folder"])


def sample_id(s: dict) -> str:
    return f"{s['model']}/{s['choir']}/{s['kind']}/{s['sound']}"


def inventory(model: str | None = None) -> list[dict]:
    """Every recording used: {"model", "choir", "kind": "sus" | "rel", "sound": MIDI it sounds, "rr", "file"}.
    One take per string: where the library has a second take the lowest round-robin number is kept."""
    out = []
    for mod in ([model] if model else list(MODELS)):
        root = lib_root(mod)
        for choir, c in MODELS[mod]["choirs"].items():
            for kind in ("sus", "rel"):
                seen: dict[int, dict] = {}
                for f in sorted((root / c[kind]).glob("*.wav")):
                    m, r = _NOTE.search(f.name), _RR.search(f.name)
                    if not m:
                        continue
                    s = {"model": mod, "choir": choir, "kind": kind, "sound": name_to_midi(m.group(1)) + NAME_OCTAVE,
                         "rr": int(r.group(1)) if r else 1, "file": f"{c[kind]}/{f.name}"}
                    if s["sound"] not in seen or s["rr"] < seen[s["sound"]]["rr"]:
                        seen[s["sound"]] = s
                out += [seen[k] for k in sorted(seen)]
    return out


def read_src(path: Path) -> tuple[np.ndarray, int]:
    x, sr = sf.read(str(path), dtype="float64", always_2d=True)
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    return x[:, :2], sr


def resolve(params: dict | None, options: dict | None = None) -> tuple[str, str]:
    """(model, register) a note asks for: its params, else the instrument's options, else main / 8."""
    p, o = params or {}, options or {}
    model = str(p.get("model", o.get("model", DEFAULT_MODEL))).lower()
    reg = str(p.get("register", o.get("register", DEFAULT_REGISTER))).lower().replace(chr(0x2032), "'")
    return model, REGISTER_ALIASES.get(reg, reg)


# ------------------------------------------------------------------------------------------------ pitch
def _spectrum(m: np.ndarray, sr: int, t0: float, t1: float):
    seg = m[int(t0 * sr):int(t1 * sr)]
    seg = seg - seg.mean()
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 8)))
    S = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft))
    return np.fft.rfftfreq(nfft, 1 / sr), 20 * np.log10(S + 1e-20)


def _peaks(f, S, floor):
    i = np.nonzero((S[1:-1] > S[:-2]) & (S[1:-1] >= S[2:]) & (S[1:-1] > floor))[0] + 1
    a, b, c = S[i - 1], S[i], S[i + 1]
    den = a - 2 * b + c
    p = np.where(den != 0, 0.5 * (a - c) / np.where(den != 0, den, 1), 0.0)
    return (i + p) * (f[1] - f[0]), b


def partial_fit(m: np.ndarray, sr: int, near_hz: float, t0: float, t1: float, search_cents: float = 70.0) -> dict:
    """Fundamental and inharmonicity of a plucked string from its partial series f_k = k f0 sqrt(1 + B k^2):
    1) comb search around `near_hz` (f0 within +-search_cents, B on a log grid): the candidate whose predicted
       partials land on the most spectral peak energy wins (robust to a weak fundamental: the bass strings'
       first partial is 15..45 dB under the strongest);
    2) weighted least squares of (f_k / k)^2 = f0^2 + f0^2 B k^2 over the matched partials, outliers rejected."""
    t1 = min(t1, len(m) / sr)
    f, S = _spectrum(m, sr, t0, t1)
    top = S.max()
    floor = top - 60
    pf, pm = _peaks(f, S, floor)
    if len(pf) < 2:
        return {"f0": float("nan"), "B": float("nan"), "n": 0, "h1_rel_db": float("nan")}
    kmax = int(np.clip(9000.0 / near_hz, 3, 40))
    ks = np.arange(1, kmax + 1, dtype=float)
    F0 = near_hz * 2 ** (np.arange(-search_cents, search_cents + 0.5, 0.5) / 1200)
    best = (-1.0, near_hz, 0.0)
    for B in np.concatenate([[0.0], np.geomspace(1e-6, 5e-3, 40)]):
        fk = F0[:, None] * ks[None, :] * np.sqrt(1 + B * ks[None, :] ** 2)
        j = np.clip(np.searchsorted(pf, fk), 1, len(pf) - 1)
        jl = np.where(np.abs(pf[j - 1] - fk) < np.abs(pf[j] - fk), j - 1, j)
        dc = np.abs(1200 * np.log2(pf[jl] / fk))
        w = np.where((dc < 6.0) & (fk < 0.45 * sr), pm[jl] - floor, 0.0)
        sc = w.sum(axis=1)
        i = int(np.argmax(sc))
        if sc[i] > best[0]:
            best = (float(sc[i]), float(F0[i]), float(B))
    _, f0, B = best
    pts = []
    for k in ks:
        fk = k * f0 * np.sqrt(1 + B * k * k)
        if fk > 0.45 * sr:
            break
        j = int(np.argmin(np.abs(pf - fk)))
        if abs(1200 * np.log2(pf[j] / fk)) < 8.0:
            pts.append((k, pf[j], pm[j]))
    h1 = next((p[2] - top for p in pts if p[0] == 1), -99.0)
    if len(pts) < 2:
        return {"f0": f0, "B": B, "n": len(pts), "h1_rel_db": float(h1)}
    k = np.array([p[0] for p in pts], float)
    y = (np.array([p[1] for p in pts]) / k) ** 2
    w = 10 ** ((np.array([p[2] for p in pts]) - top) / 40)          # sqrt of amplitude: favour strong partials
    keep = np.ones(len(k), bool)
    a, b = f0 ** 2, f0 ** 2 * B
    res = np.zeros(len(k))
    for _ in range(4):
        if keep.sum() >= 3:
            A = np.stack([np.ones(keep.sum()), k[keep] ** 2], axis=1)
            sol, *_ = np.linalg.lstsq(A * w[keep, None], y[keep] * w[keep], rcond=None)
            a, b = float(sol[0]), float(max(sol[1], 0.0))
        res = 1200 * np.log2(np.sqrt(y) / np.sqrt(a + b * k ** 2))
        new = np.abs(res) < max(2.5, 2.5 * np.median(np.abs(res[keep])))
        if new.sum() < 2 or np.array_equal(new, keep):
            break
        keep = new
    return {"f0": float(np.sqrt(a)), "B": float(np.clip(b / a, 0.0, 0.05)), "n": int(keep.sum()),
            "h1_rel_db": float(h1), "rms_res_cents": float(np.sqrt(np.mean(res[keep] ** 2)))}


# ------------------------------------------------------------------------------------------------ calibration
@lru_cache(maxsize=1)
def calibration() -> dict:
    if not CALIB_PATH.exists():
        raise FileNotFoundError(f"{CALIB_PATH} missing: run python music/instruments/harpsichord/harpsichord_calibrate.py")
    return json.loads(CALIB_PATH.read_text(encoding="utf-8"))
