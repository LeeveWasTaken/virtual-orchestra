"""Measures Karoryfer's legato vocal (CC0) and writes legato_takes.json (committed): labels and tuning.

    python -I music/instruments/voice/voice_legato_cal.py

The library's file names are an octave above what sounds ("vowel_a_c4.wav" is the C below middle C, 130 Hz), and
the singer is up to 60 cents flat on the held notes and up to a semitone and a half sharp on the short ones. So
every recording gets the semitone it really is nearest to and its distance from it, measured here:
  * sustains (23): mean pitch, how much it wanders, vibrato, where the note begins and ends, level, roughness;
  * shorts (92): mean pitch of the sounding part, level;
  * transitions (396): the pitch the take starts on, the pitch it arrives on, when it is halfway (the glide's
    middle), when the glide begins and ends.
Nothing in the library is executed; the .sfz files in Programs/ were read as text (how the transitions are joined).
"""
from __future__ import annotations

import json
import re
import site
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
site.addsitedir(site.getusersitepackages())
for _p in (str(HERE), str(HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from core.paths import library  # noqa: E402
from voice_dsp import k_level  # noqa: E402
from voice_track import track, track_near  # noqa: E402

NAMES = {"c": 0, "db": 1, "d": 2, "eb": 3, "e": 4, "f": 5, "gb": 6, "g": 7, "ab": 8, "a": 9, "bb": 10, "b": 11}


def root() -> Path:
    return next(library("legato_vocal").glob("legato_vocal_tutorial*")) / "Samples"


def sounding(name: str) -> int:
    """MIDI number of what sounds in a file named for this note: one octave under the name."""
    m = re.fullmatch(r"([a-g]b?)(\d)", name)
    return 12 * int(m.group(2)) + NAMES[m.group(1)]


def hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def read(p: Path):
    x, sr = sf.read(str(p), dtype="float64", always_2d=True)
    return x, sr


def sustain(p: Path) -> dict:
    x, sr = read(p)
    m = x.mean(axis=1)
    nom = sounding(p.stem.split("_")[2])
    f, ap, rms, t = track(m, sr, 45.0, 520.0, hop=0.01)                  # where is it, roughly
    v = (ap < 0.3) & (rms > rms.max() * 0.1)
    rough = 69 + 12 * np.log2(np.median(f[v]) / 440.0)
    key = int(round(rough))
    f, ap, rms, t = track_near(m, sr, hz(key), 3.5, 0.005)
    ok = (ap < 0.35) & (rms > rms.max() * 10 ** (-26 / 20))
    c = 1200 * np.log2(f[ok] / hz(key))
    tt = t[ok]
    q = len(c) // 4
    y = c - np.polyval(np.polyfit(np.arange(len(c)), c, 2), np.arange(len(c)))
    w = np.hanning(len(y))
    sp = np.abs(np.fft.rfft(y * w, 16384)) / (w.sum() / 2)
    fr = np.fft.rfftfreq(16384, 0.005)
    band = (fr > 3.5) & (fr < 9)
    kk = int(np.argmax(sp * band))
    slow = np.convolve(c, np.ones(100) / 100, mode="valid")              # 0.5 s averages: the wander
    return {"file": f"vowel_sustain/a/{p.name}", "name_midi": nom + 12, "midi": key,
            "cents": round(float(np.mean(c)), 1), "cents_sd": round(float(np.std(c)), 1),
            "quarters": [round(float(np.mean(c[i * q:(i + 1) * q])), 1) for i in range(4)],
            "wander": round(float(slow.max() - slow.min()), 1) if len(slow) else 0.0,
            "vib_hz": round(float(fr[kk]), 2), "vib_cents": round(float(sp[kk]), 1),
            "seconds": round(len(m) / sr, 3), "voiced_from": round(float(tt[0]), 3), "voiced_to": round(float(tt[-1]), 3),
            "voiced_share": round(float(ok.mean()), 3), "ap": round(float(np.median(ap[ok])), 4),
            "lk": round(k_level(m, sr), 2), "peak": round(float(20 * np.log10(np.abs(x).max())), 2),
            "lr_corr": round(float(np.corrcoef(x[:, 0], x[:, 1])[0, 1]), 3)}


def short(p: Path) -> dict | None:
    x, sr = read(p)
    m = x.mean(axis=1)
    toks = p.stem.split("_")
    nom = sounding(toks[2])
    f, ap, rms, t = track(m, sr, 45.0, 520.0, hop=0.005)
    v = (ap < 0.3) & (rms > rms.max() * 0.25)
    if v.sum() < 8:
        return None
    key = int(round(69 + 12 * np.log2(np.median(f[v]) / 440.0)))
    f, ap, rms, t = track_near(m, sr, hz(key), 3.5, 0.005)
    ok = (ap < 0.35) & (rms > rms.max() * 0.25)
    if ok.sum() < 8:
        return None
    c = 1200 * np.log2(f[ok] / hz(key))
    return {"file": f"vowel_short/a/{p.name}", "name_midi": nom + 12, "rr": int(toks[-1][2:]), "midi": key,
            "cents": round(float(np.mean(c)), 1), "cents_sd": round(float(np.std(c)), 1),
            "from": round(float(t[ok][0]), 3), "to": round(float(t[ok][-1]), 3), "seconds": round(len(m) / sr, 3),
            "lk": round(k_level(m[int(t[ok][0] * sr):int(t[ok][-1] * sr)], sr), 2),
            "peak": round(float(20 * np.log10(np.abs(x).max())), 2)}


def transition(p: Path) -> dict | None:
    x, sr = read(p)
    m = x.mean(axis=1)
    mt = re.fullmatch(r"vowel_a_([a-g]b?\d)_from([a-g]b?\d)", p.stem)
    to, frm = sounding(mt.group(1)), sounding(mt.group(2))
    f, ap, rms, t = track(m, sr, 45.0, 520.0, hop=0.005)
    v = (ap < 0.35) & (rms > rms.max() * 0.05) & (f > 0)
    if v.sum() < 60:
        return None
    mm = 69 + 12 * np.log2(np.maximum(f, 1.0) / 440.0)
    tv, mv = t[v], mm[v]
    mv = np.convolve(np.pad(mv, 2, mode="edge"), np.ones(5) / 5, mode="valid")
    dst = float(np.median(mv[(tv > tv[-1] - 0.55) & (tv < tv[-1] - 0.05)]))
    src = float(np.median(mv[tv < tv[0] + 0.06]))
    if abs(dst - to) > 1.2 or abs(src - frm) > 1.6 or (dst - src) * (to - frm) <= 0:
        return {"file": f"vowel_transition/a/{p.name}", "from": frm, "to": to, "ok": False,
                "src": round(src, 2), "dst": round(dst, 2)}
    prog = (mv - src) / (dst - src)
    i_mid = int(np.argmax(prog >= 0.5))
    i_10 = int(np.argmax(prog >= 0.1))
    i_90 = int(np.argmax(prog >= 0.9))
    return {"file": f"vowel_transition/a/{p.name}", "from": frm, "to": to, "ok": True,
            "src_cents": round(100 * (src - frm), 1), "dst_cents": round(100 * (dst - to), 1),
            "t10": round(float(tv[i_10]), 3), "t_mid": round(float(tv[i_mid]), 3), "t90": round(float(tv[i_90]), 3),
            "seconds": round(len(m) / sr, 3), "lk_end": round(k_level(m[int((tv[-1] - 0.5) * sr):int(tv[-1] * sr)], sr), 2),
            "peak": round(float(20 * np.log10(np.abs(x).max())), 2)}


def main() -> None:
    r = root()
    sus = sorted((sustain(p) for p in (r / "vowel_sustain" / "a").glob("*.wav")), key=lambda d: d["name_midi"])
    sh = sorted((d for d in (short(p) for p in (r / "vowel_short" / "a").glob("*.wav")) if d),
                key=lambda d: (d["name_midi"], d["rr"]))
    tr = sorted((d for d in (transition(p) for p in (r / "vowel_transition" / "a").glob("*.wav")) if d),
                key=lambda d: (d["from"], d["to"]))
    out = {"format": 1, "source_sr": 44100,
           "about": "Karoryfer legato vocal tutorial samples (CC0), commit fac6461. name_midi: the note in the file "
                    "name; midi: the semitone the recording is nearest to (it sounds an octave under its name); "
                    "cents: its mean distance from that semitone. Transitions: from and to are the sounding notes "
                    "the names stand for, src_cents and dst_cents how far the take is from them at its start and "
                    "end, t10, t_mid and t90 when the glide has covered that share of the interval (seconds).",
           "sustains": sus, "shorts": sh, "transitions": tr}
    txt = json.dumps(out, separators=(",", ":")).replace('},{"file"', '},\n{"file"')
    (HERE / "legato_takes.json").write_text(txt, encoding="utf-8", newline="\n")
    print(len(sus), "sustains,", len(sh), "shorts,", len(tr), "transitions,", sum(1 for d in tr if d["ok"]), "usable")
    for d in sus:
        print(f"  {d['file'][15:]:22s} sounds {d['midi']} {d['cents']:+6.1f} c sd {d['cents_sd']:5.1f} wander {d['wander']:5.1f} "
              f"vib {d['vib_cents']:4.1f} c  {d['seconds']:.2f} s voiced {d['voiced_from']:.2f}..{d['voiced_to']:.2f} "
              f"({d['voiced_share']:.2f}) ap {d['ap']:.3f} lk {d['lk']} peak {d['peak']} LR {d['lr_corr']}")
    c = np.array([d["cents"] for d in sh])
    print("shorts: cents", c.min(), np.median(c), c.max(), "| moved to another semitone:",
          sum(1 for d in sh if d["midi"] != d["name_midi"] - 12))
    ok = [d for d in tr if d["ok"]]
    print("transitions: glide 10-90 % median", np.median([d["t90"] - d["t10"] for d in ok]), "t_mid median",
          np.median([d["t_mid"] for d in ok]), "range", min(d["t_mid"] for d in ok), max(d["t_mid"] for d in ok),
          "| src cents", np.percentile([d["src_cents"] for d in ok], [5, 50, 95]),
          "dst cents", np.percentile([d["dst_cents"] for d in ok], [5, 50, 95]))
    iv = {}
    for d in ok:
        iv[d["to"] - d["from"]] = iv.get(d["to"] - d["from"], 0) + 1
    print("intervals:", dict(sorted(iv.items())))
    print("not usable:", [(d["file"][19:], d["src"], d["dst"]) for d in tr if not d["ok"]][:20])


if __name__ == "__main__":
    main()
