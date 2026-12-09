"""Writes survey.json (committed): what the survey of VocalSet found, singer by singer, and what the choir rests on.

    python -I music/instruments/voice/voice_summary.py

From _work/stats.json (voice_survey.py stats: every technique of every singer) and _work/cuts/ (voice_cut.py: the
plain techniques, measured finely). Sections of survey.json:
  singers    per singer: voice type, files, minutes, takes per layer, the pitches sung, tuning, vibrato per layer
             and kind of exercise, noise, loop quality, what forte has more than piano
  techniques per singer and technique (all seventeen): notes found, steady length, tuning, vibrato, level
  vowels     how far apart two singers' spectra of ONE vowel are, against how far apart two vowels of ONE singer
             are (third-octave bands 200 Hz to 8 kHz, level taken out, rms of the differences in dB)
  unison     how far the singers of one part are from each other in pitch as recorded (straight tone)
"""
from __future__ import annotations

import json
import site
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
site.addsitedir(site.getusersitepackages())
for _p in (str(HERE), str(HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np  # noqa: E402

from voice_survey import TYPES, WORK, nn  # noqa: E402
from voice_tables import CHOIR, SOLO, passes  # noqa: E402

SR = 44100


def med(v, nd=1):
    return round(float(np.median(v)), nd) if len(v) else None


def main() -> None:
    stats = json.loads((WORK / "stats.json").read_text(encoding="utf-8"))
    rows = json.loads((WORK / "notes.json").read_text(encoding="utf-8"))
    cuts = {sg: json.loads((WORK / "cuts" / f"{sg}.json").read_text(encoding="utf-8")) for sg in TYPES}
    singers = {}
    for sg in TYPES:
        T = cuts[sg]
        mine = [r for r in rows if r["singer"] == sg]
        L = {l: [t for t in T if t["layer"] == l] for l in "fps"}
        d = {"type": TYPES[sg], "files": len(mine), "minutes": round(sum(r["seconds"] for r in mine) / 60, 1),
             "role": ("solo: " + SOLO[sg] if sg in SOLO else "") or None,
             "choir_part": next(p for p, m in CHOIR.items() if sg in m),
             "takes_measured": {l: len(L[l]) for l in "fps"},
             "takes_passing": {l: sum(1 for t in L[l] if passes(t)) for l in "fps"},
             "tuning_abs_cents_median": med([abs(t["cents"]) for t in T]),
             "snr_db_median": {l: med([t["raw"] - t["floor"] for t in L[l]]) for l in "fps"},
             "snr_db_p10": round(float(np.percentile([t["raw"] - t["floor"] for t in T], 10)), 1),
             "loop_corr_median": med([t["lcorr"] for t in T], 3),
             "loop_seconds_median": {c: med([(t["le"] - t["ls"]) / SR for t in T if t["ctx"] == c], 2)
                                     for c in ("long", "arp", "scale")},
             "vibrato_cents": {f"{l}_{c}": med([t["vib_cents"] for t in L[l] if t["ctx"] == c])
                               for l in "fps" for c in ("long", "arp", "scale")},
             "vibrato_hz": med([t["vib_hz"] for t in L["f"] if t["ctx"] == "arp" and t["vib_cents"] > 20], 2),
             "pitches": {l: [nn(p) for p in sorted({t["midi"] for t in L[l] if passes(t)})] for l in "fps"}}
        dl, db = [], []
        for v in "aeiou":
            for m in {t["midi"] for t in L["f"]}:
                a = [t for t in L["f"] if t["midi"] == m and t["vowel"] == v and t["ctx"] != "long"]
                b = [t for t in L["p"] if t["midi"] == m and t["vowel"] == v and t["ctx"] != "long"]
                if a and b:
                    dl.append(np.mean([t["lk"] for t in a]) - np.mean([t["lk"] for t in b]))
                    db.append(np.mean([t["bands"][3] for t in a]) - np.mean([t["bands"][3] for t in b]))
        d["forte_minus_piano_db"] = {"level": med(dl), "share_2_to_4_khz": med(db)}
        singers[sg] = d
    # vowels: third-octave spectra of straight and piano/forte takes on the same pitch
    def spec(sg, vowel, midi, layers="s"):
        v = [np.array(t["thirds"]) for t in cuts[sg] if t["vowel"] == vowel and t["midi"] == midi and t["layer"] in layers]
        if len(v) < 1:
            return None
        s = np.mean(v, axis=0)
        return s - s.mean()
    vowels = {}
    for part, members in CHOIR.items():
        pitches = (60, 64, 67, 72) if part in "SA" else (48, 52, 55, 60)
        same_v, same_s = [], []
        per_vowel = {v: [] for v in "aeiou"}
        for m in pitches:
            S = {(sg, v): spec(sg, v, m) for sg in members for v in "aeiou"}
            for v in "aeiou":
                have = [sg for sg in members if S[(sg, v)] is not None]
                for i in range(len(have)):
                    for j in range(i + 1, len(have)):
                        dd = float(np.sqrt(np.mean((S[(have[i], v)] - S[(have[j], v)]) ** 2)))
                        same_v.append(dd)
                        per_vowel[v].append(dd)
            for sg in members:
                vs = [v for v in "aeiou" if S[(sg, v)] is not None]
                for i in range(len(vs)):
                    for j in range(i + 1, len(vs)):
                        same_s.append(float(np.sqrt(np.mean((S[(sg, vs[i])] - S[(sg, vs[j])]) ** 2))))
        vowels[part] = {"pitches": [nn(m) for m in pitches],
                        "two_singers_one_vowel_db": {"median": med(same_v), "p90": round(float(np.percentile(same_v, 90)), 1), "pairs": len(same_v)},
                        "one_singer_two_vowels_db": {"median": med(same_s), "p90": round(float(np.percentile(same_s, 90)), 1), "pairs": len(same_s)},
                        "two_singers_by_vowel_db": {v: med(per_vowel[v]) for v in "aeiou"}}
    # unison as recorded: pitch of the part's singers on the same note, straight tone
    unison = {}
    for part, members in CHOIR.items():
        sds, spans = [], []
        for m in range(40, 84):
            per = [np.mean([t["cents"] for t in cuts[sg] if t["layer"] == "s" and t["midi"] == m and t["ctx"] != "scale"] or [np.nan])
                   for sg in members]
            per = [p for p in per if np.isfinite(p)]
            if len(per) >= 3:
                sds.append(float(np.std(per)))
                spans.append(float(max(per) - min(per)))
        unison[part] = {"singers": members, "notes": len(sds), "sd_cents_median": med(sds), "span_cents_median": med(spans),
                        "residual_vibrato_cents_median": med([t["vib_cents"] for sg in members for t in cuts[sg] if t["layer"] == "s" and t["ctx"] != "scale"])}
    out = {"format": 1,
           "about": "VocalSet 1.1, surveyed 2026-12-08: 3,474 exercise files (excerpts left out), "
                    f"{sum(len(r['notes']) for r in rows)} notes found by pitch tracking; the plain techniques measured "
                    f"finely: {sum(len(c) for c in cuts.values())} takes. Layers: f forte, p piano, s straight tone.",
           "singers": singers, "techniques": {sg: stats[sg]["techniques"] for sg in stats}, "vowels": vowels, "unison": unison}
    (HERE / "survey.json").write_text(json.dumps(out, indent=1), encoding="utf-8", newline="\n")
    for part in CHOIR:
        print(part, "vowels:", vowels[part]["two_singers_one_vowel_db"], "vs", vowels[part]["one_singer_two_vowels_db"], vowels[part]["two_singers_by_vowel_db"])
        print("   unison:", {k: v for k, v in unison[part].items() if k != "singers"})
    for sg in ("f3", "f5", "m3", "m8"):
        print(sg, {k: singers[sg][k] for k in ("takes_passing", "tuning_abs_cents_median", "snr_db_median", "vibrato_cents", "vibrato_hz", "forte_minus_piano_db", "loop_seconds_median")})


if __name__ == "__main__":
    main()
