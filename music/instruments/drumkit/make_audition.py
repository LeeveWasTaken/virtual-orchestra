"""Render the drumkit auditions (CONTRACT section 7):

    python music/instruments/drumkit/make_audition.py              # current version (VERSION below), all three ids
    python music/instruments/drumkit/make_audition.py v3 drumkit   # explicit tag / ids

drumkit: every key alone at three dynamics (velocity 40, 80, 118), then a rock beat, a swing pattern on the ride,
a fill round the toms and a crescendo roll on the snare. drumkit_brushes: every key at three dynamics, sweeps of
three lengths on the snare and the floor tom, a fluttered crescendo, then a swing pattern with sweeps and taps.
drumkit_jazz: every sound alone at three dynamics (one key per sound), then a swing pattern with ride, hi-hat foot
and comping snare, a bossa with the cross-stick, a triplet fill round the toms, press rolls and a long crescendo roll.
Writes audition/<id>_<tag>.wav (with the hall), _dry.wav, .png (spectrogram and loudness) and .json (measurements)
through core.audition.render_audition; the WAVs are git-ignored.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR                                      # noqa: E402
from core.analysis import find_clicks, loudness_curve, lufs_momentary_max, peak_db   # noqa: E402
from core.audition import render_audition               # noqa: E402
from core.events import NoteEvent                        # noqa: E402

import drumkit_patterns as pat                           # noqa: E402
from instrument import INSTRUMENTS                       # noqa: E402

VERSION = "v3"


def sticks_events(inst):
    ev, marks, t = pat.every_sound(inst.KEYMAP)
    sections = []
    for name, make, gap in (("rock beat 104 BPM", lambda t0: pat.rock_beat(t0), 3.5), ("swing on the ride 138 BPM", lambda t0: pat.swing_ride(t0), 3.0),
                            ("fill round the toms", lambda t0: pat.tom_fill(t0), 3.5), ("crescendo roll", lambda t0: pat.snare_roll(t0), 4.0)):
        t += 0.5
        part = make(t)
        marks.append((t, name))
        end = max(e.end for e in part)
        sections.append((name, t, end))
        ev += part
        t = end + gap
    return sorted(ev, key=lambda e: e.start), marks, sections


def brushes_events(inst):
    ev, marks, t = pat.every_sound(inst.KEYMAP)
    marks.append((t, "sweeps: snare, floor tom"))
    for k in (38, 43):
        for d, v in ((0.5, 70), (1.0, 96), (2.5, 118)):
            ev.append(NoteEvent(k, t, d, v, "swish"))
            t += d + 0.9
    marks.append((t, "flutter pp to ff"))
    ev.append(NoteEvent(38, t, 4.0, 120, "roll", expr=[[0.0, 0.15], [3.8, 1.0], [4.0, 1.0]]))
    ev.append(NoteEvent(38, t + 4.0, 0.1, 110, "hit"))
    t += 6.0
    sections = []
    part = pat.brush_swing(t)
    marks.append((t, "brush swing 120 BPM"))
    sections.append(("brush swing 120 BPM", t, max(e.end for e in part)))
    ev += part
    return sorted(ev, key=lambda e: e.start), marks, sections


def jazz_events(inst):
    first = {}
    for k, spec in inst.KEYS.items():                    # one key per sound: the one that is not "the same as" another
        if spec.stroke not in first or ("the same" in inst.KEYS[first[spec.stroke]].name and "the same" not in spec.name):
            first[spec.stroke] = k
    ev, marks, t = pat.every_sound({k: inst.KEYMAP[k] for k in sorted(first.values())})
    sections = []
    for name, make, gap in (("swing 132 BPM: ride, hi-hat foot, comping snare", lambda t0: pat.jazz_swing(t0), 4.0),
                            ("bossa 126 BPM with cross-stick", lambda t0: pat.jazz_bossa(t0), 4.0),
                            ("triplet fill round the toms", lambda t0: pat.jazz_fill(t0), 4.0),
                            ("press rolls", lambda t0: pat.jazz_press_rolls(t0), 2.0),
                            ("crescendo roll pp to ff", lambda t0: pat.snare_roll(t0, 6.0), 4.0)):
        t += 0.5
        part = make(t)
        marks.append((t, name))
        end = max(e.end for e in part)
        sections.append((name, t, end))
        ev += part
        t = end + gap
    return sorted(ev, key=lambda e: e.start), marks, sections


def clicks_outside_strokes(wav, ev, kit: str = "") -> list:
    """Isolated spikes on the dry audition that no stroke explains (hits: 2 ms before to 60 ms after; rolls and
    sweeps: their whole span; chokes: where the hand lands; the jazz kit's flam: from its grace note on, its buzz
    stroke: the 300 ms it buzzes)."""
    import soundfile as sf
    y, _ = sf.read(str(wav), always_2d=True)
    excl = [(e.start - 0.002, e.start + (e.duration + 0.1 if e.articulation in ("roll", "swish") else 0.06)) for e in ev]
    excl += [(e.end - 0.01, e.end + 0.05) for e in ev if e.articulation == "choke"]
    if kit == "drumkit_jazz":
        excl += [(e.start - 0.06, e.start + 0.06) for e in ev if e.pitch == 67]
        excl += [(e.start, e.start + 0.3) for e in ev if e.pitch == 68]
        excl += [(e.start, e.end + 0.15) for e in ev if e.articulation == "roll"]
    return [(round(t, 3), round(x, 1)) for t, x in find_clicks(y) if not any(a <= t <= b for a, b in excl)]


def main(tag: str, ids: list[str]) -> None:
    import soundfile as sf
    out = HERE / "audition"
    for iid in ids:
        inst = INSTRUMENTS[iid]()
        ev, marks, sections = {"drumkit": sticks_events, "drumkit_brushes": brushes_events, "drumkit_jazz": jazz_events}[iid](inst)
        meas = render_audition(inst, ev, marks, out, tag=tag)
        meas["events"] = len(ev)
        meas["voices"] = inst.last_voices
        meas["bus_limiter_gain_reduction_db"] = round(inst.last_gain_reduction_db, 2)
        meas["bus_limiter_share_of_samples"] = round(inst.last_limited_share, 5)
        meas["clicks_outside_strokes"] = clicks_outside_strokes(out / f"{iid}_{tag}_dry.wav", ev, iid)
        dry, _ = sf.read(str(out / f"{iid}_{tag}_dry.wav"), always_2d=True)
        meas["sections"] = {}
        for name, t0, t1 in sections:
            seg = dry[int(t0 * SR): int((t1 + 1.0) * SR)]
            t, lk = loudness_curve(seg, 3.0, 0.5)
            meas["sections"][name] = {"start_s": round(t0, 2), "lufs_momentary_max": round(lufs_momentary_max(seg), 2),
                                      "lufs_short_term_max": round(float(lk.max()), 2), "peak_dbfs": round(peak_db(seg), 2)}
        (out / f"{iid}_{tag}.json").write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
        d = meas["dry"]
        print(f"{iid} {tag}: {meas['seconds']:.1f} s, {len(ev)} events  M max {d['lufs_momentary_max']:.1f} LUFS  int {d['lufs_integrated']:.1f}  "
              f"peak {d['peak_dbfs']:.1f} dBFS  TP {d['true_peak_dbtp']:.1f}  clicks outside strokes {len(meas['clicks_outside_strokes'])}  "
              f"bus limiter {meas['bus_limiter_gain_reduction_db']:.1f} dB on {100 * meas['bus_limiter_share_of_samples']:.2f} % of the samples")
        for name, v in meas["sections"].items():
            print(f"    {name}: M max {v['lufs_momentary_max']:.1f} LUFS, short-term max {v['lufs_short_term_max']:.1f}, peak {v['peak_dbfs']:.1f} dBFS")


if __name__ == "__main__":
    tag = sys.argv[1] if len(sys.argv) > 1 else VERSION
    ids = sys.argv[2:] or ["drumkit", "drumkit_brushes", "drumkit_jazz"]
    main(tag, ids)
