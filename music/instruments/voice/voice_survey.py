"""The survey of VocalSet: what every singer recorded, found by pitch tracking (nobody labelled the notes).

    python -I music/instruments/voice/voice_survey.py track      # pitch tracks -> _work/tracks/ (about 10 min, 4 procs)
    python -I music/instruments/voice/voice_survey.py notes      # notes in every exercise -> _work/notes.json
    python -I music/instruments/voice/voice_survey.py plot f1_long_straight_a ...   # pictures of single files

Run with -I: the library is downloaded data, nothing in it is ever imported or executed (the WAV files are read as
samples). `excerpts` (songs with words) are left out.
"""
from __future__ import annotations

import json
import re
import site
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
site.addsitedir(site.getusersitepackages())          # -I leaves the user's packages out (soundfile lives there)
for _p in (str(HERE), str(HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from core.paths import library  # noqa: E402
from voice_track import HOP, track  # noqa: E402

WORK = HERE / "_work"
TRACKS = WORK / "tracks"
VOWELS = "aeiou"
TYPES = {"f1": "soprano", "f2": "soprano", "f3": "soprano", "f4": "soprano", "f5": "mezzo-soprano", "f6": "soprano",
         "f7": "soprano", "f8": "mezzo-soprano", "f9": "soprano", "m1": "baritone", "m2": "tenor", "m3": "tenor",
         "m4": "bass(?)", "m5": "baritone", "m6": "baritone", "m7": "tenor(?)", "m8": "bass", "m9": "countertenor",
         "m10": "bass-baritone", "m11": "tenor"}                 # readme-anon.txt


def inventory() -> list[dict]:
    """Every exercise file: singer, context (long_tones, scales, arpeggios), technique (the folder), key, vowel."""
    root = library("vocalset") / "FULL"
    out = []
    for p in sorted(root.rglob("*.wav")):
        if p.name.startswith("._"):
            continue
        singer_dir, ctx, tech = p.parts[-4], p.parts[-3], p.parts[-2]
        if ctx == "excerpts":
            continue
        singer = ("f" if singer_dir.startswith("female") else "m") + re.sub(r"\D", "", singer_dir)
        stem = re.sub(r"\(\d+\)$", "", p.stem.strip()).strip()
        toks = stem.split("_")
        vowel = toks[-1] if toks[-1] in VOWELS and len(toks[-1]) == 1 else None
        body = toks[1:-1] if vowel else toks[1:]
        key = next((t for t in body if t in ("c", "f")), None)
        if key is None and vowel is None and toks[-1] in ("c", "f"):
            key = toks[-1]
        take = next((t for t in body if t in ("1", "2")), None)
        out.append({"id": p.stem.strip(), "path": p.relative_to(root).as_posix(), "singer": singer, "context": ctx,
                    "technique": tech, "key": key, "vowel": vowel, "take": take, "dup": p.stem != stem})
    return out


def read(rel: str):
    x, sr = sf.read(str(library("vocalset") / "FULL" / rel), dtype="float64", always_2d=True)
    return x.mean(axis=1), sr


def frange(singer: str) -> tuple[float, float]:
    return (130.0, 1500.0) if singer.startswith("f") else (58.0, 1100.0)


def _track_one(item: dict) -> str:
    out = TRACKS / (item["path"].replace("/", "__")[:-4] + ".npz")
    if out.exists():
        return ""
    x, sr = read(item["path"])
    lo, hi = frange(item["singer"])
    f, ap, rms, t = track(x, sr, lo, hi)
    np.savez_compressed(out, f=f.astype(np.float32), ap=ap.astype(np.float32), rms=rms.astype(np.float32),
                        t0=np.float64(t[0] if len(t) else 0.0), sr=sr, n=len(x))
    return item["id"]


def load_track(item: dict):
    z = np.load(TRACKS / (item["path"].replace("/", "__")[:-4] + ".npz"))
    f = z["f"].astype(np.float64)
    t = float(z["t0"]) + np.arange(len(f)) * HOP
    return f, z["ap"].astype(np.float64), z["rms"].astype(np.float64), t, int(z["sr"]), int(z["n"])


# ------------------------------------------------------------------------------------------ notes in a file
def midi_of(f):
    return 69.0 + 12.0 * np.log2(np.maximum(f, 1e-6) / 440.0)


def smooth(m, voiced, frames: int):
    """Moving average of the pitch over `frames` frames, over voiced frames only (a vibrato period is about 18)."""
    if frames <= 1:
        return m.copy()
    k = np.ones(frames)
    num = np.convolve(np.where(voiced, m, 0.0), k, mode="same")
    den = np.convolve(voiced.astype(float), k, mode="same")
    return np.where(den > 0, num / np.maximum(den, 1e-9), m)


def segment(f, ap, rms, t, technique: str) -> tuple[list[dict], dict]:
    """Notes in one exercise. The pitch curve is first averaged over one vibrato period (180 ms; 50 ms in the fast
    exercises, whose notes last 150 ms and carry no vibrato): some of these singers swing a semitone to either side.
    Voiced frames (periodic and loud enough) are then assigned to semitones by a shortest path (staying on a note
    is free, changing costs a fixed price). The semitone grid is the singer's own in that file: its offset from
    A = 440 Hz is measured first and reported. Each note gets its steady core: the longest stretch in which the
    averaged pitch stays within 30 cents of the note's median (the slides between slurred notes are left out)."""
    n = len(f)
    if n < 5:
        return [], {}
    m = midi_of(f)
    ref = np.percentile(rms, 95) + 1e-9
    ap_max = 0.5 if technique in ("breathy", "vocal_fry", "inhaled", "lip_trill") else 0.35
    voiced = (ap < ap_max) & (rms > ref * 10 ** (-32 / 20)) & (f > 0)
    if voiced.sum() < 5:
        return [], {}
    # single frames an octave off (the tracker's slips) are not voiced notes: compare with a 70 ms median
    from scipy.ndimage import median_filter
    med = median_filter(np.where(voiced, m, np.nan_to_num(np.median(m[voiced]))), size=7, mode="nearest")
    voiced &= np.abs(m - med) < 5.0
    fast = technique.startswith("fast")
    ms = smooth(m, voiced, 5 if fast else 18)
    dm = np.abs(np.gradient(ms))
    steady = voiced & (dm < 0.02)
    sel = steady if steady.sum() > 20 else voiced
    ang = 2 * np.pi * (ms[sel] % 1.0)
    off = float(np.angle(np.mean(np.exp(1j * ang))) / (2 * np.pi))      # -0.5 .. 0.5 semitones
    conc = float(np.abs(np.mean(np.exp(1j * ang))))
    lo, hi = int(np.floor(ms[voiced].min())) - 1, int(np.ceil(ms[voiced].max())) + 1
    states = np.arange(lo, hi + 1) + off
    price = 2.5
    cost = np.minimum((ms[:, None] - states[None, :]) ** 2, 4.0)
    cost[~voiced] = 0.0
    S = len(states)
    acc = np.zeros(S)
    back = np.zeros((n, S), dtype=np.int32)
    idx = np.arange(S)
    for i in range(n):
        j = int(np.argmin(acc))
        jump = acc[j] + price
        take = jump < acc
        back[i] = np.where(take, j, idx)
        acc = np.where(take, jump, acc) + cost[i]
    path = np.zeros(n, dtype=np.int32)
    path[-1] = int(np.argmin(acc))
    for i in range(n - 1, 0, -1):
        path[i - 1] = back[i, path[i]]
    # runs of voiced frames on one state; gaps of up to 40 ms inside one note are bridged
    runs = []
    i = 0
    while i < n:
        if not voiced[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and voiced[j + 1] and path[j + 1] == path[i]:
            j += 1
        if runs and path[i] == runs[-1][2] and i - runs[-1][1] <= 4:
            runs[-1][1] = j + 1
        else:
            runs.append([i, j + 1, path[i]])
        i = j + 1
    notes = [{"i0": a, "i1": b, "state": float(states[s])} for a, b, s in runs if b - a >= (5 if fast else 8)]
    for k, nt in enumerate(notes):
        a, b = nt["i0"], nt["i1"]
        nt["gap_before"] = round(float(t[a] - (t[notes[k - 1]["i1"] - 1] if k else -9.0)), 3)
        nt["gap_after"] = round(float((t[notes[k + 1]["i0"]] if k + 1 < len(notes) else t[-1] + 9.0) - t[b - 1]), 3)
    for nt in notes:
        describe_note(nt, m, ms, ap, rms, t, voiced)
    return notes, {"offset_cents": round(100 * off, 1), "grid_concentration": round(conc, 3)}


def describe_note(nt: dict, m, ms, ap, rms, t, voiced) -> None:
    a, b = nt["i0"], nt["i1"]
    nt["t0"], nt["t1"] = round(float(t[a] - HOP / 2), 3), round(float(t[b - 1] + HOP / 2), 3)
    nt["dur"] = round(nt["t1"] - nt["t0"], 3)
    key = int(round(nt["state"]))
    nt["midi"] = key
    # the steady core: the longest stretch whose averaged pitch stays within 30 cents of the note's median
    seg = ms[a:b]
    medn = np.median(seg[voiced[a:b]])
    ok = (np.abs(seg - medn) < 0.30) & voiced[a:b]
    best, cur, c0, c1 = 0, 0, a, b
    for i, v in enumerate(ok):
        cur = cur + 1 if v else 0
        if cur > best:
            best, c0, c1 = cur, a + i + 1 - cur, a + i + 1
    nt["c0"], nt["c1"] = round(float(t[c0] - HOP / 2), 3), round(float(t[c1 - 1] + HOP / 2), 3)
    sel = np.arange(c0, c1)
    if len(sel) < 3:
        sel = np.arange(a, b)[voiced[a:b]]
    mm = m[sel]
    nt["cents"] = round(float(100 * (np.mean(mm) - key)), 1)
    nt["cents_std"] = round(float(100 * np.std(mm)), 1)
    nt["level_db"] = round(float(20 * np.log10(np.sqrt(np.mean(rms[sel] ** 2)) + 1e-12)), 1)
    nt["ap"] = round(float(np.mean(ap[sel])), 3)
    nt["drift"] = round(float(100 * np.polyfit(t[sel], mm, 1)[0]), 1) if len(sel) >= 8 else 0.0   # cents per second
    # vibrato: the strongest sinusoid between 3.5 and 9 Hz in the detrended pitch curve of the core, and half the
    # range between the 5th and 95th percentile (a vibrato that is not a sine still has a width)
    nt["vib_hz"], nt["vib_cents"], nt["half_range"] = 0.0, 0.0, 0.0
    if len(sel) >= 30:                                   # 0.3 s
        y = 100 * (mm - np.polyval(np.polyfit(np.arange(len(mm)), mm, 1), np.arange(len(mm))))
        w = np.hanning(len(y))
        nfft = 4096
        sp = np.abs(np.fft.rfft(y * w, nfft)) / (w.sum() / 2)
        fr = np.fft.rfftfreq(nfft, HOP)
        band = (fr >= 3.5) & (fr <= 9.0)
        k = int(np.argmax(sp * band))
        nt["vib_hz"], nt["vib_cents"] = round(float(fr[k]), 2), round(float(sp[k]), 1)
        nt["half_range"] = round(float((np.percentile(y, 95) - np.percentile(y, 5)) / 2), 1)
    del nt["i0"], nt["i1"], nt["state"]


# ------------------------------------------------------------------------------------------ commands
def cmd_track(procs: int = 4) -> None:
    from multiprocessing import Pool
    TRACKS.mkdir(parents=True, exist_ok=True)
    items = inventory()
    todo = [it for it in items if not (TRACKS / (it["path"].replace("/", "__")[:-4] + ".npz")).exists()]
    print(f"{len(items)} files, {len(todo)} to track", flush=True)
    with Pool(procs) as pool:
        for k, name in enumerate(pool.imap_unordered(_track_one, todo, chunksize=4)):
            if k % 200 == 0:
                print(k, name, flush=True)
    print("done")


def cmd_notes() -> None:
    items = inventory()
    rows = []
    for it in items:
        f, ap, rms, t, sr, n = load_track(it)
        notes, info = segment(f, ap, rms, t, it["technique"])
        rows.append({**it, "seconds": round(n / sr, 2), **info, "notes": notes})
    (WORK / "notes.json").write_text(json.dumps(rows), encoding="utf-8", newline="\n")
    print(len(rows), "files,", sum(len(r["notes"]) for r in rows), "notes")


NOTE_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def nn(m: int) -> str:
    return f"{NOTE_NAMES[m % 12]}{m // 12 - 1}"


def good(nt: dict, min_core: float) -> bool:
    return nt["c1"] - nt["c0"] >= min_core


def cmd_stats() -> None:
    """Per singer and technique: which pitches were sung (steady core of at least 0.25 s; 0.08 s in the fast
    exercises), how long, how in tune, how much vibrato, how loud. Printed and saved to _work/stats.json."""
    rows = json.loads((WORK / "notes.json").read_text(encoding="utf-8"))
    out = {}
    singers = sorted({r["singer"] for r in rows}, key=lambda s: (s[0], int(s[1:])))
    for sg in singers:
        mine = [r for r in rows if r["singer"] == sg and r["vowel"]]
        print(f"\n== {sg} ({TYPES[sg]}): {len(mine)} files, {sum(r['seconds'] for r in mine) / 60:.1f} min")
        out[sg] = {"type": TYPES[sg], "files": len(mine), "techniques": {}}
        for ctx in ("long_tones", "arpeggios", "scales"):
            for tech in sorted({r["technique"] for r in mine if r["context"] == ctx}):
                fs = [r for r in mine if r["context"] == ctx and r["technique"] == tech]
                mc = 0.08 if tech.startswith("fast") else 0.25
                ns = [n for r in fs for n in r["notes"] if good(n, mc)]
                if not ns:
                    continue
                core = np.array([n["c1"] - n["c0"] for n in ns])
                cents = np.array([n["cents"] for n in ns])
                vib = np.array([n["vib_cents"] for n in ns if n["vib_cents"] > 0] or [0.0])
                vhz = np.array([n["vib_hz"] for n in ns if n["vib_cents"] > 0] or [0.0])
                hr = np.array([n["half_range"] for n in ns if n["vib_cents"] > 0] or [0.0])
                lvl = np.array([n["level_db"] for n in ns])
                pitches = {}
                for n in ns:
                    pitches[n["midi"]] = pitches.get(n["midi"], 0) + 1
                # pitches sung in at least a third of the files (the rest are slides and slips)
                main = sorted(m for m, c in pitches.items() if c >= max(2, len(fs) / 3))
                d = {"files": len(fs), "notes": len(ns), "pitches": main, "core_s": round(float(np.median(core)), 2),
                     "cents_median": round(float(np.median(cents)), 1),
                     "cents_abs_median": round(float(np.median(np.abs(cents))), 1),
                     "cents_p90_abs": round(float(np.percentile(np.abs(cents), 90)), 1),
                     "vib_cents": round(float(np.median(vib)), 1), "vib_hz": round(float(np.median(vhz)), 2),
                     "half_range": round(float(np.median(hr)), 1), "level_db": round(float(np.median(lvl)), 1),
                     "ap": round(float(np.median([n["ap"] for n in ns])), 3)}
                out[sg]["techniques"][f"{ctx}/{tech}"] = d
                print(f"  {ctx[:5]:5s} {tech:11s} files {len(fs):2d} notes {len(ns):4d} core {d['core_s']:.2f}s  "
                      f"cents {d['cents_median']:+5.1f} |c| {d['cents_abs_median']:4.1f} p90 {d['cents_p90_abs']:4.1f}  "
                      f"vib {d['vib_cents']:5.1f}c ({d['half_range']:5.1f}) {d['vib_hz']:.1f}Hz  {d['level_db']:6.1f} dB  "
                      f"ap {d['ap']:.3f}  {' '.join(nn(m) for m in main)}")
    (WORK / "stats.json").write_text(json.dumps(out, indent=1), encoding="utf-8", newline="\n")


def cmd_plot(ids: list[str]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    items = {it["id"]: it for it in inventory()}
    (WORK / "plots").mkdir(parents=True, exist_ok=True)
    for i in ids:
        it = items[i]
        f, ap, rms, t, sr, n = load_track(it)
        notes, info = segment(f, ap, rms, t, it["technique"])
        fig, ax = plt.subplots(3, 1, figsize=(16, 8), sharex=True, gridspec_kw={"height_ratios": [3, 1, 1]})
        m = midi_of(f)
        ok = (f > 0) & (ap < 0.5)
        ax[0].plot(t[ok], m[ok], ".", ms=2, color="#444")
        for nt in notes:
            ax[0].plot([nt["t0"], nt["t1"]], [nt["midi"] + nt["cents"] / 100] * 2, color="#c33", lw=1)
            ax[0].plot([nt["c0"], nt["c1"]], [nt["midi"] + nt["cents"] / 100] * 2, color="#c33", lw=3)
            ax[0].text(nt["t0"], nt["midi"] + 0.6, f"{nt['midi']}\n{nt['cents']:+.0f}c\nv{nt['vib_cents']:.0f}", fontsize=6)
        ax[0].set_ylabel("MIDI")
        ax[0].set_title(f"{i}  {info}")
        ax[0].grid(alpha=0.3)
        ax[1].plot(t, 20 * np.log10(rms + 1e-9))
        ax[1].set_ylabel("dBFS")
        ax[1].grid(alpha=0.3)
        ax[2].plot(t, ap)
        ax[2].set_ylabel("aperiodicity")
        ax[2].set_ylim(0, 1)
        fig.tight_layout()
        fig.savefig(WORK / "plots" / f"{i}.png", dpi=80)
        plt.close(fig)
        print(i, len(notes), info)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "notes"
    if cmd == "track":
        cmd_track(int(sys.argv[2]) if len(sys.argv) > 2 else 4)
    elif cmd == "notes":
        cmd_notes()
    elif cmd == "stats":
        cmd_stats()
    elif cmd == "plot":
        cmd_plot(sys.argv[2:])
