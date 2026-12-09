"""Cutting the University of Iowa guitar runs into single notes.

The library (`iowa_guitar`, folder 1644mono) holds 45 AIFF files, mono 16-bit 44.1 kHz, each a chromatic run on
ONE string at one dynamic: `Guitar.<pp|mf|ff>.<sulE|sulA|sulD|sulG|sulB|sul_E>.<first><last>.aif` (the zip's
other 45 `.aif` entries, in `__MACOSX/`, are macOS resource forks, not audio). A note is plucked, left to ring,
and the recording is gated to digital silence before the next one; some runs hold a false start, a repeated
note or a knock.

`cut_file` finds the plucks (a 5 ms level step of >= 14 dB over the 45 ms before it, in the signal high-passed
at 55 Hz), measures the pitch of each segment (autocorrelation over 0.5 s) and walks the run's chromatic
sequence: the guitar is tuned 0-45 cents flat, so a segment is the note within -68..+28 cents of its measured
pitch, if the run holds that note; a second pluck of a note is kept as an alternate take; anything else (a
knock, a false start shorter than MIN_NOTE) only ends the note before it. A note runs from 2 ms before its pluck to
GUARD before the next event, or to where its level meets the file's noise floor.

    python music/instruments/guitars/guitars_iowa.py            # print the cut list of every file
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE.parents[1]), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np
import soundfile as sf
from scipy import signal

from core.paths import library
from core.theory import midi_to_hz, midi_to_name, name_to_midi

STRINGS = {"sulE": 6, "sulA": 5, "sulD": 4, "sulG": 3, "sulB": 2, "sul_E": 1}      # guitar string numbers
OPEN = {6: 40, 5: 45, 4: 50, 3: 55, 2: 59, 1: 64}
STEP_DB = 14.0          # a pluck: the 5 ms level rises this much over the loudest of the 45 ms before it
MIN_GAP = 0.25          # s between two plucks
MIN_NOTE = 1.0          # s: shorter segments are false starts or knocks
GUARD = 0.012           # s kept free before the next event
PRE = 0.002             # s kept before the pluck
FLAT = 0.2              # semitones: the recorded guitar is flat (measured -45..+13 cents), centre of the window
PITCH_TOL = 48.0        # cents around (note - FLAT)


def files() -> list[Path]:
    return sorted((library("iowa_guitar") / "1644mono").glob("Guitar.*.aif"))


def parse(name: str) -> dict:
    _, dyn, string, rng = Path(name).stem.split(".")
    ns = re.findall(r"[A-G]b?\d", rng)
    s = STRINGS[string]
    return {"dyn": dyn, "string": s, "lo": name_to_midi(ns[0]), "hi": name_to_midi(ns[-1])}


def _env(x: np.ndarray, sr: int, win: float) -> np.ndarray:
    w = int(win * sr)
    n = len(x) // w
    return 10 * np.log10((x[: n * w].reshape(n, w) ** 2).mean(axis=1) + 1e-13)


def pitch_ac(seg: np.ndarray, sr: int, lo_hz: float, hi_hz: float) -> float:
    """Pitch by autocorrelation inside [lo_hz, hi_hz], on 0.5 s from 30 ms after the pluck."""
    s = seg[int(0.03 * sr): int(0.53 * sr)]
    if len(s) < 2048:
        return float("nan")
    s = s - s.mean()
    n = 1 << int(np.ceil(np.log2(2 * len(s))))
    ac = np.fft.irfft(np.abs(np.fft.rfft(s * np.hanning(len(s)), n)) ** 2)
    a, b = int(sr / hi_hz), int(sr / lo_hz) + 2
    k = a + int(np.argmax(ac[a:b]))
    for div in (4, 3, 2):                     # a period two or three times too long scores as well: take the shortest
        k2 = int(round(k / div))
        if k2 - 2 >= a:
            j = k2 - 2 + int(np.argmax(ac[k2 - 2: k2 + 3]))
            if ac[j] >= 0.85 * ac[k]:
                k = j
                break
    y0, y1, y2 = ac[k - 1], ac[k], ac[k + 1]
    den = y0 - 2 * y1 + y2
    return sr / (k + (0.5 * (y0 - y2) / den if den else 0.0))


def cut_file(path: Path) -> dict:
    """{"file", "dyn", "string", "sr", "notes": [{"midi", "fret", "start", "end", "cents", "take"}...],
    "events": [...every pluck found, with what it was taken for...]} (start/end in samples at the file's rate)."""
    info = parse(path.name)
    x, sr = sf.read(str(path), dtype="float64")
    hp = signal.sosfiltfilt(signal.butter(4, 55.0, "high", fs=sr, output="sos"), x)
    pad = int(0.1 * sr)
    e = _env(np.concatenate([np.zeros(pad), hp]), sr, 0.005)
    w = int(0.005 * sr)
    floor = float(np.percentile(e[e > -125], 2)) if np.any(e > -125) else -130.0
    top = float(e.max())
    ons: list[int] = []
    for k in range(10, len(e) - 3):
        cur = e[k: k + 3].max()
        if cur - e[k - 9: k].max() >= STEP_DB and cur > top - 50.0 and (not ons or (k - ons[-1]) * 0.005 > MIN_GAP):
            ons.append(k)
    ons = [max(0, k * w - pad) for k in ons]
    exp = list(range(info["lo"], info["hi"] + 1))
    notes: list[dict] = []
    events: list[dict] = []
    for j, s in enumerate(ons):
        nxt = ons[j + 1] if j + 1 < len(ons) else len(x)
        seg = hp[s:nxt]
        f = pitch_ac(seg, sr, midi_to_hz(info["lo"] - 2), midi_to_hz(info["hi"] + 2))
        m = 69 + 12 * np.log2(f / 440.0) if np.isfinite(f) and f > 0 else float("nan")
        length = (nxt - s) / sr
        # the guitar is flat by 0..45 cents everywhere: the note is the semitone at or above the measured pitch
        midi = int(round(m + FLAT)) if np.isfinite(m) else -1
        kind = "note" if (midi in exp and abs(100 * (m - midi) + 100 * FLAT) <= PITCH_TOL and length >= MIN_NOTE) else "noise"
        ev = {"t": round(s / sr, 3), "len": round(length, 2), "kind": kind,
              "pitch": None if not np.isfinite(m) else round(float(m), 2)}
        events.append(ev)
        if kind == "noise":
            continue
        # end: GUARD before the next event, or where the 50 ms level first comes within 3 dB of the floor
        end = nxt - int(GUARD * sr) if j + 1 < len(ons) else len(x)
        e50 = _env(hp[s:end], sr, 0.05)
        ip = int(np.argmax(e50[:20])) if len(e50) else 0
        low = np.nonzero(e50[ip:] < max(floor + 3.0, -100.0))[0]
        if len(low):
            end = min(end, s + int((ip + low[0] + 1) * 0.05 * sr))
        if (end - s) / sr < MIN_NOTE:
            ev["kind"] = "noise"
            continue
        # a knock or a buzz inside the note: the 20 ms level rising again after the first 150 ms
        e20 = _env(hp[s:end], sr, 0.02)[8:]
        rise = e20 - np.minimum.accumulate(e20) if len(e20) else np.zeros(1)
        loud = e20 > e20.max() - 45.0 if len(e20) else np.zeros(1, bool)
        take = sum(1 for q in notes if q["midi"] == midi)
        if take:
            ev["kind"] = "repeat"
        notes.append({"midi": midi, "fret": midi - OPEN[info["string"]], "start": max(0, s - int(PRE * sr)), "end": int(end),
                      "cents": round(float(100 * (m - midi)), 1), "take": take,
                      "rise_db": round(float((rise * loud).max()), 1),
                      "peak_db": round(float(20 * np.log10(np.abs(x[s:end]).max() + 1e-12)), 1)})
    return {"file": path.name, "dyn": info["dyn"], "string": info["string"], "sr": sr, "expected": len(exp),
            "floor_db": round(floor, 1), "notes": notes, "events": events}


def cut_all() -> list[dict]:
    return [cut_file(p) for p in files()]


if __name__ == "__main__":
    only = sys.argv[1:]
    tot = 0
    for p in files():
        if only and not any(o in p.name for o in only):
            continue
        c = cut_file(p)
        first = [n for n in c["notes"] if n["take"] == 0]
        tot += len(c["notes"])
        missing = sorted(set(range(parse(p.name)["lo"], parse(p.name)["hi"] + 1)) - {n["midi"] for n in first})
        odd = [ev for ev in c["events"] if ev["kind"] != "note"]
        print(f"{p.name:30s} string {c['string']} expect {c['expected']:2d} got {len(first):2d} (+{len(c['notes']) - len(first)} repeats)"
              f" floor {c['floor_db']:6.1f}  cents {min(n['cents'] for n in c['notes']):+5.1f}..{max(n['cents'] for n in c['notes']):+5.1f}"
              f"  len {min((n['end'] - n['start']) / c['sr'] for n in c['notes']):4.1f}..{max((n['end'] - n['start']) / c['sr'] for n in c['notes']):4.1f}s"
              + (f"  MISSING {[midi_to_name(m) for m in missing]}" if missing else ""))
        for ev in odd:
            print(f"      {ev['kind']:6s} at {ev['t']:7.2f}s len {ev['len']:5.2f} pitch {ev['pitch']}")
    print("notes:", tot)
