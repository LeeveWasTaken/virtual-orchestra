"""Tests for the drumkit folder (drumkit, drumkit_brushes, drumkit_jazz). Run from the repo root:

    python music/instruments/drumkit/test_drumkit.py        (or: python music/vo.py test drumkit)

What is checked (every number lands in test_results.json; calibration.json holds the measured tables):
  key maps      both ids are registered, every key is named in describe(), the General MIDI keys are there,
                unmapped keys and impossible articulations are refused
  battery       core.testkit.standard_battery once per key (through a one-key view): reference level (drums),
                dynamics, headroom, DC, clicks at note-off, release tails
  timing        the first arrival of every key at four velocities within 0.5 ms of the event (the brief: 2 ms)
  levels        velocity 96 on the key's target, drums on the CONTRACT's -20 +-2 LUFS, velocity 127 peak <= -3 dBFS
  velocity      ten velocities per key: loudness never steps down, and louder strokes use louder recordings
  repeats       sixteenth-note runs: no take twice in a row, several takes in play, attacks differ, level steady
  hi-hat        a closed stroke or the pedal stops an open hat; the rules between all degrees of openness
  cymbals       choke (articulation and params), a choke damps earlier strokes, ringing strokes are limited
  roll, swish   level, evenness, crescendo, stroke rate; the brush sweep's shape, expr, taking over
  stereo        kick and snare centred, hi-hat and crash right, toms and ride left; the mirrored picture
  grooves       determinism, another seed differs, headroom, DC, no clicks outside strokes
  drumkit_jazz  (section 12, after the rows of the two kits above) the same checks for the jazz kit, and its own:
                the key map against drumkit's, the microphone mix (time relation, cancellation, polarity), the
                hi-hat pedal's and the flam's arrival, the ride of a swing pattern, ghost notes, the feathered
                kick, the recorded rolls (levels, crescendo, joins)
Exits 1 on any failure.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np                                                     # noqa: E402
from scipy import signal                                               # noqa: E402

from core import SR                                                    # noqa: E402
from core.analysis import (click_score, dc_offset, find_clicks, loudness_curve, lufs_momentary_max,  # noqa: E402
                           peak_db, true_peak_db)
from core.events import NoteEvent                                      # noqa: E402
from core.instrument import Instrument, PlayabilityError               # noqa: E402
from core.registry import available, create                            # noqa: E402
from core.resample import convert_rate                                 # noqa: E402
from core.testkit import Report, standard_battery                      # noqa: E402

import drumkit_patterns as pat                                         # noqa: E402
import drumkit_prep as prep                                            # noqa: E402
from drumkit_engine import CEIL_DB, REF_LUFS, Stop, Voice, plan_cuts, pool, vel_db   # noqa: E402
from instrument import INSTRUMENTS, allowed_crest                      # noqa: E402

T0 = time.time()
rep = Report("drumkit")
N = NoteEvent
GM = [36, 37, 38, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 55, 57]     # the brief's list
LADDER = [8, 16, 32, 48, 64, 80, 96, 108, 120, 127]


class KeyView(Instrument):
    """One key of a kit seen as an instrument whose ranges are that key only (for the standard battery)."""

    def __init__(self, inst, key):
        super().__init__()
        self.inst, self.key = inst, key
        self.id = f"{inst.id}[{key}]"
        self.ranges = {a: (key, key) for a in inst.KEYS[key].arts}
        self.max_polyphony = inst.max_polyphony
        self.tail = inst.tail
        self.unpitched = True

    def render(self, notes, seed=0, strict=True):
        return self.inst.render(notes, seed=seed, strict=strict)


def mono(y):
    return np.asarray(y, dtype=np.float64).mean(axis=1)


def onset_ms(y, t_event, rel_db=-30.0, look=0.06):
    """First arrival relative to the event: first sample above rel_db re the maximum of [event - 10 ms,
    event + look]."""
    s0 = int(round(t_event * SR)) - int(0.01 * SR)
    seg = np.abs(np.asarray(y[max(0, s0): int(round(t_event * SR)) + int(look * SR)], dtype=np.float64)).max(axis=1)
    i = int(np.argmax(seg > seg.max() * 10 ** (rel_db / 20)))
    return (max(0, s0) + i - t_event * SR) / SR * 1000.0


def attack_ms(y, t_event, look=0.01):
    """When the stroke has arrived: the half-millisecond frame in which the level first comes within 6 dB of the
    loudest frame of the first 10 ms (ms after the event). The first arrival is the close microphone's; for a
    cymbal most of the sound is in the overheads, which the recording has 1 to 3 ms later."""
    s = int(round(t_event * SR))
    m = np.abs(np.asarray(y[s: s + int(look * SR)], dtype=np.float64)).max(axis=1)
    w = 24
    e = np.array([np.mean(m[i: i + w] ** 2) for i in range(0, len(m) - w, 6)])
    return (int(np.argmax(e >= e.max() * 10 ** (-6 / 10))) * 6 + w / 2) / SR * 1000.0


def release_rise(y, t_off=1.0, win=0.25, floor_db=-75.0):
    """Largest rise (dB) of the RMS envelope after t_off, in windows of `win` s stepped 25 ms, while it is above
    floor_db. The battery's 50 ms windows read the slow beating of a two-headed tom or of a cymbal's close
    partials as rises of 4 to 8 dB (the recordings do that; nothing here adds gain over time); a quarter of a
    second averages the beating and still shows a real swell."""
    m = mono(y)
    w, h = int(win * SR), int(0.025 * SR)
    starts = np.arange(int(t_off * SR), len(m) - w, h)
    e = np.array([10 * np.log10(np.mean(m[a: a + w] ** 2) + 1e-20) for a in starts])
    below = np.nonzero(e < floor_db)[0]
    e = e[: below[0]] if len(below) else e
    return float(np.max(e - np.minimum.accumulate(e))) if len(e) > 1 else 0.0


def lufs_hit(inst, key, vel, seeds=(1, 2, 3), art="hit"):
    vals = [lufs_momentary_max(inst.render([N(key, 0.0, 0.2, vel, art)], seed=s)[: int(2.5 * SR)]) for s in seeds]
    return float(np.mean(vals))


def level_at(y, t0, t1):
    seg = mono(y)[int(t0 * SR): int(t1 * SR)]
    return float(10 * np.log10(np.mean(seg ** 2) + 1e-20))


def stereo_lean(y, t0=0.2, win=0.3):
    s = np.asarray(y[int(t0 * SR): int((t0 + win) * SR)], dtype=np.float64)
    return float(10 * np.log10(((s[:, 1] ** 2).sum() + 1e-20) / ((s[:, 0] ** 2).sum() + 1e-20)))    # + = right


def limiting_db(inst, k, vel, level_db=None):
    """Headroom limiting (dB off the peak) of the four loudest takes of key k at this velocity (mean), and the
    most any take of the key gets. level_db: the key's level re REF_LUFS at velocity 96 (default: as built)."""
    key = inst.KEYS[k]
    p = pool(key.stroke)
    off = inst.offset_db(key) if level_db is None else level_db
    crest = allowed_crest(REF_LUFS + off + float(vel_db(vel)))
    cut = []
    for i in range(len(p.entries)):
        thr = p.capped(i, crest)[0]
        cut.append(float(p.peak[i] - 20 * np.log10(thr)) if thr > 0 else 0.0)
    return float(np.mean(cut[-4:])), float(max(cut))


def unique_keys(inst):
    """One key per different stroke (45 and 47, 48 and 50 are the same drum)."""
    seen, out = set(), []
    for k, spec in inst.KEYS.items():
        if spec not in seen:
            seen.add(spec)
            out.append(k)
    return out


kits = {iid: INSTRUMENTS[iid]() for iid in ("drumkit", "drumkit_brushes")}
SHARED = {35, 36, 37, 44, 64}                 # the same recordings in both ids: measured once per id where levels differ


def keys_to_test(iid):
    ks = unique_keys(kits[iid])
    return ks if iid == "drumkit" else [k for k in ks if k not in (35, 36)]     # the kicks are identical in both


# ====================================================================================== 1. key maps
reg = available()
for iid, inst in kits.items():
    rep.check(f"{iid} registered in folder drumkit", reg.get(iid), reg.get(iid) == "drumkit")
    d = create(iid).describe()
    km = d.get("keymap", {})
    named = all(v.get("name") and v.get("articulations") for v in km.values())
    rep.check(f"{iid} describe(): every key named with its articulations", len(km), bool(km) and named and set(km) == set(inst.KEYS),
              "all keys")
    rep.check(f"{iid} describe(): family percussion, unpitched", f"{d['family']}, {d['unpitched']}",
              d["family"] == "percussion" and d["unpitched"] is True)
    lo = d["ranges"]["hit"][0]
    rep.check(f"{iid} lowest key of the hit range is mapped (tools/dynamic_tables.py measures it)", lo,
              lo in inst.KEYS and "hit" in inst.KEYS[lo].arts)
missing = [k for k in GM if k not in kits["drumkit"].KEYS]
rep.check("drumkit has the General MIDI keys of the brief", len(GM) - len(missing), not missing, "all 19", str(missing))
bad = {"drumkit": [(54, "hit"), (38.5, "hit"), (36, "roll"), (42, "choke"), (38, "swish"), (67, "hit"), (34, "hit")],
       "drumkit_brushes": [(40, "hit"), (53, "hit"), (55, "hit"), (66, "hit"), (39, "swish"), (41, "swish"), (36, "choke")]}
for iid, cases in bad.items():
    for k, a in cases:
        try:
            kits[iid].render([N(k, 0.0, 0.5, 90, a)])
            ok = False
        except PlayabilityError:
            ok = True
        rep.check(f"{iid} refuses key {k} '{a}'", ok, ok, "PlayabilityError")

# ====================================================================================== 2. standard battery per key
for iid, inst in kits.items():
    for k in keys_to_test(iid):
        skip = ["pitch", "determinism", "release", "loudness"]        # levels and release: sections 4 and below
        n0 = len(rep.rows)
        standard_battery(rep, KeyView(inst, k), pitched=[], sustained=[], reference_art="hit", skip=tuple(skip))
        for r in rep.rows[n0:]:
            r["check"] = f"{iid}[{k}] {r['check']}"
        y = inst.render([N(k, 0.0, 1.0, 100, "hit")], seed=7)
        end = float(20 * np.log10(np.abs(y[-int(0.05 * SR):]).max() + 1e-12))
        rep.check(f"{iid}[{k}] release: tail reaches silence (dBFS)", round(end, 1), end < -70.0, "end < -70 dBFS")
        rise = release_rise(y)
        if (iid, k) == ("drumkit_brushes", 57):       # rivets rattle in bursts while the cymbal settles, 55-75 dB down
            rep.check(f"{iid}[{k}] release: no re-swell (250 ms RMS, dB; exception: the rivets rattle in bursts)", round(rise, 2),
                      rise < 8.0, "rise < 8 dB", "in the recordings: up to 7.6 dB, 3-4.4 s after the stroke, below -60 dBFS")
        else:
            rep.check(f"{iid}[{k}] release: no re-swell (250 ms RMS, dB)", round(rise, 2), rise < 4.0, "rise < 4 dB")

# ====================================================================================== 3. timing
T_EV = 0.4371
for iid, inst in kits.items():
    worst, worst_at, late = 0.0, "", []
    for k in keys_to_test(iid):
        for v in (20, 64, 96, 127):
            y = inst.render([N(k, T_EV, 0.2, v, "hit")], seed=3)
            on = onset_ms(y, T_EV)
            if abs(on) > abs(worst):
                worst, worst_at = on, f"key {k} v{v}"
            if abs(on) > 0.5:
                late.append((k, v, round(on, 2)))
    rep.check(f"{iid} first arrival of every key on the event (worst, ms)", round(worst, 3), not late,
              "|t| <= 0.5 ms (brief: 2 ms)", f"{worst_at}; {late[:4]}")
attack = {}
for iid, inst in kits.items():
    for k in keys_to_test(iid):
        attack[(iid, k)] = float(np.mean([attack_ms(inst.render([N(k, T_EV, 0.2, v, "hit")], seed=3), T_EV) for v in (64, 110)]))
    grp = {"kick": (35, 36), "snare": (37, 38, 39, 40), "toms": (41, 43, 45, 48), "hi-hat": (42, 44, 46, 60, 61, 62, 63, 64),
           "cymbals": (49, 51, 52, 53, 55, 57, 59, 65, 66)}
    for name, ks in grp.items():
        vals = [attack[(iid, k)] for k in ks if (iid, k) in attack]
        if vals:
            rep.info(f"{iid} {name}: level within 6 dB of the first 10 ms' loudest half millisecond (ms after the event)",
                     f"{min(vals):.2f} .. {max(vals):.2f}", "the overheads arrive 1.0-2.9 ms after the close microphone, as recorded")
y = kits["drumkit"].render([N(38, T_EV, 1.0, 100, "roll")], seed=3)
on = onset_ms(y, T_EV)
rep.check("drumkit[38] roll: first stroke on the event (ms)", round(on, 3), abs(on) <= 0.5, "|t| <= 0.5 ms")
for k, art in ((38, "swish"), (43, "swish"), (38, "roll")):
    y = kits["drumkit_brushes"].render([N(k, T_EV, 1.0, 110, art)], seed=3)
    pre = 20 * np.log10(np.abs(y[: int(T_EV * SR) - 2]).max() + 1e-12)
    rep.check(f"drumkit_brushes[{k}] {art}: silent before the event (dBFS)", round(pre, 1), pre < -100.0, "< -100")

# the microphones' time relation survives the preparation: the prepared take is the library's files added with ONE
# common shift (rebuilt here from the files, independently of drumkit_prep.read_mix)
import soundfile as sf                                                 # noqa: E402

for name, tag in (("snare", "vl9_rr1"), ("tom15", "vl6_rr1"), ("crash", "vl5_rr1"), ("hat_open", "vl5_rr1"), ("b_snare", "vl7_rr2")):
    st = prep.STROKES[name]
    piece = prep.PIECES[st.piece]
    root = prep.library(prep.LIB) / "Samples" / piece.folder / st.art
    mix, firsts = None, {}
    for mic, g_db in st.mics:
        x, sr = sf.read(str(root / mic / f"{st.stem}_{tag}.{st.ext}"), dtype="float64", always_2d=True)
        a_ = np.abs(x).max(axis=1)
        firsts[mic] = int(np.argmax(a_ > a_[: int(0.06 * sr)].max() * 10 ** (-30 / 20))) / sr * 1000.0
        g = 10 ** (g_db / 20)
        if x.shape[1] == 1:
            th = (piece.pan + 1) * np.pi / 4
            part = np.stack([x[:, 0] * np.cos(th), x[:, 0] * np.sin(th)], axis=1) * np.sqrt(2) * g
        else:
            h = 10 ** (piece.oh_lean_db / 40)
            part = np.stack([x[:, 1] * h, x[:, 0] / h], axis=1) * g
        mix = part if mix is None else mix + part[: len(mix)] if len(part) >= len(mix) else np.pad(part, ((0, len(mix) - len(part)), (0, 0))) + mix
    ref = np.asarray(convert_rate(mix, 44100, SR), dtype=np.float64)
    L_, R_ = int(tag[2:tag.index("_")]), int(tag[tag.index("rr") + 2:])
    pr = prep.prepared(name)
    e = next(e for e in pr.entries if e["layer"] == L_ and e["take"] == R_)
    take = np.asarray(pr.take(e), dtype=np.float64)
    n = int(0.08 * SR)
    seg = take[prep.PRE: prep.PRE + n]
    c = signal.correlate(ref[: 2 * n].sum(axis=1), seg.sum(axis=1), mode="valid")
    lag = int(np.argmax(c))
    res = seg - ref[lag: lag + n]
    err = float(10 * np.log10((res ** 2).sum() / (seg ** 2).sum() + 1e-20))
    oh_after = firsts["oh"] - min(v for m_, v in firsts.items() if m_ != "oh")
    rep.check(f"{name} {tag}: the prepared take is the microphones added with one common shift (difference, dB)", round(err, 1),
              err < -50.0, "< -50 dB", f"overheads {oh_after:.2f} ms after the first close microphone, as in the files")

# ====================================================================================== 4. velocity ladder, levels, headroom
tables: dict = {}
for iid, inst in kits.items():
    tables[iid] = {}
    for k in keys_to_test(iid):
        key = inst.KEYS[k]
        L = [lufs_hit(inst, k, v) for v in LADDER]
        tables[iid][str(k)] = {"name": key.name, "target_v96": round(inst.level_lufs(k, 96), 2),
                               "lufs": {str(v): round(x, 2) for v, x in zip(LADDER, L)}}
        target, got = inst.level_lufs(k, 96), L[LADDER.index(96)]
        rep.check(f"{iid}[{k}] {key.name[:32]}: velocity 96 on its target (LUFS)", round(got, 2), abs(got - target) <= 1.0,
                  f"{target:.1f} +-1")
        if key.drum and abs(target + 20.0) <= 2.0:
            rep.check(f"{iid}[{k}] a drum: inside the CONTRACT's reference window at velocity 96 (LUFS)", round(target, 2),
                      abs(target + 20.0) <= 2.0 and abs(got - target) <= 0.5, "-20 +-2 LUFS(M max), measured within 0.5 dB of it",
                      f"measured {got:.2f}")
        elif key.drum:        # documented exception (README "Levels"): a short low drum, peak-matched to the snare
            pk96 = float(np.mean([peak_db(inst.render([N(k, 0.0, 0.2, 96, "hit")], seed=s_)) for s_ in (1, 2, 3)]))
            sn96 = float(np.mean([peak_db(inst.render([N(38, 0.0, 0.2, 96, "hit")], seed=s_)) for s_ in (1, 2, 3)]))
            rep.check(f"{iid}[{k}] a short low drum: under the CONTRACT's window, its peak level with the snare's instead (dB re snare, v96)",
                      round(pk96 - sn96, 2), -24.0 <= target < -22.0 and abs(pk96 - sn96) <= 2.0, "|d| <= 2 dB, level -24 .. -22 LUFS",
                      f"level {got:.1f} LUFS, peak {pk96:.1f} dBFS; at the snare's level its attack would lose "
                      f"{limiting_db(inst, k, 127, inst.KIT_DB)[0]:.1f} dB at velocity 127")
        lim = limiting_db(inst, k, 127)
        allow = 4.5 if (iid, k) == ("drumkit_brushes", 38) else 3.0
        rep.check(f"{iid}[{k}] headroom limiting at velocity 127 (dB off the peak, the four loudest takes)", round(lim[0], 2),
                  lim[0] <= allow, f"<= {allow} dB", f"at v112: {limiting_db(inst, k, 112)[0]:.1f} dB, at v96: {limiting_db(inst, k, 96)[0]:.1f} dB")
        pk = max(peak_db(inst.render([N(k, 0.0, 0.2, 127, "hit")], seed=s_)) for s_ in (1, 2, 3, 4))
        rep.check(f"{iid}[{k}] velocity 127 peak (worst of 4)", round(pk, 2), pk <= -3.0, "<= -3 dBFS")
        steps = [b_ - a_ for a_, b_ in zip(L, L[1:])]
        rep.check(f"{iid}[{k}] loudness rises with every velocity step (smallest step, dB)", round(min(steps), 2),
                  min(steps) > 0.0, "> 0", f"v8 {L[0]:.1f} .. v127 {L[-1]:.1f} LUFS, range {L[-1] - L[0]:.1f} dB")
        p = pool(key.stroke)
        lay = []
        for v in (24, 120):
            got_ = []
            for s_ in (1, 2):
                inst.render([N(k, 0.0, 0.2, v, "hit")], seed=s_)
                got_.append(p.entries[inst.last_takes[0][1]]["lufs"])
            lay.append(float(np.mean(got_)))
        rep.check(f"{iid}[{k}] a harder stroke plays a louder recording (dB between v24 and v120 takes)", round(lay[1] - lay[0], 1),
                  lay[1] - lay[0] >= min(6.0, 0.45 * (p.lufs[-1] - p.lufs[0])), ">= 6 dB, or 45 % of what was recorded",
                  f"{len(p.entries)} takes, recorded span {p.lufs[-1] - p.lufs[0]:.1f} dB")

# ====================================================================================== 5. repeated hits
HP1K = signal.butter(4, 1000, "high", fs=SR, output="sos")


def attack_xcorr(a, b, lag=48):
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    best = 0.0
    for l in range(-lag, lag + 1, 2):
        x, y_ = (a[l:], b[: n - l]) if l >= 0 else (a[:l], b[-l:])
        best = max(best, float(np.dot(x, y_) / (np.linalg.norm(x) * np.linalg.norm(y_) + 1e-20)))
    return best


for iid, k, label in (("drumkit", 38, "snare"), ("drumkit", 42, "closed hat"), ("drumkit", 36, "kick"), ("drumkit", 45, "tom"),
                      ("drumkit", 51, "ride"), ("drumkit_brushes", 38, "brush tap"), ("drumkit_brushes", 42, "brush hat")):
    inst = kits[iid]
    ev = pat.sixteenths(k, t0=0.2, n=16, bpm=100.0, vel=92)
    y = inst.render(ev, seed=4)
    takes = [t for _, t in inst.last_takes]
    same = sum(1 for a, b in zip(takes, takes[1:]) if a == b)
    rep.check(f"{iid}[{k}] {label} sixteenths: a take twice in a row", same, same == 0, "0")
    rep.check(f"{iid}[{k}] {label} sixteenths: different takes among 16 hits", len(set(takes)), len(set(takes)) >= 4, ">= 4")
    m = mono(y)
    segs = [signal.sosfilt(HP1K, m[int(e.start * SR) - 480: int(e.start * SR) + int(0.03 * SR)])[480:] for e in ev]
    xc = [attack_xcorr(segs[i], segs[i + 1]) for i in range(15)]
    rep.check(f"{iid}[{k}] {label} sixteenths: successive attacks alike (worst correlation)", round(max(xc), 3), max(xc) < 0.98,
              "< 0.98 (the same sample again: 1.0)", f"mean {np.mean(xc):.2f}")
    t, lk = loudness_curve(y, 0.1, 0.005)
    lv = [float(lk[(t >= e.start + 0.02) & (t <= e.start + 0.12)].max()) for e in ev[2:]]
    rep.check(f"{iid}[{k}] {label} sixteenths: level spread of the hits (dB)", round(max(lv) - min(lv), 2), max(lv) - min(lv) <= 3.0,
              "<= 3 dB")

# ====================================================================================== 6. the hi-hat is one instrument
for iid in kits:
    inst = kits[iid]
    a = inst.render([N(46, 0.2, 0.1, 104, "hit")], seed=5)
    ref = level_at(a, 1.6, 2.0)
    for closer, label in ((42, "a closed stroke"), (44, "the pedal"), (60, "a looser closed stroke")):
        b = inst.render([N(46, 0.2, 0.1, 104, "hit"), N(closer, 0.7, 0.1, 80, "hit")], seed=5)
        c = inst.render([N(closer, 0.7, 0.1, 80, "hit")], seed=5)
        own = level_at(c, 1.6, 2.0)                              # what the closing stroke itself still sounds like
        got = level_at(b, 1.6, 2.0)
        rep.check(f"{iid} open hi-hat stopped by {label}: ring 0.9-1.3 s later (dB re left ringing)", round(got - ref, 1),
                  got - ref <= -30.0 or got <= own + 3.0, "<= -30 dB, or no more than the closing stroke's own tail",
                  f"open alone {ref:.1f} dBFS, closing stroke alone {own:.1f}")
        cut = level_at(b, 0.7 + 0.15, 0.7 + 0.2) - level_at(a, 0.7 + 0.15, 0.7 + 0.2)
        rep.info(f"{iid} open hi-hat, {label}: level 150-200 ms after the closing stroke re left ringing (dB)", round(cut, 1),
                 "includes the closing stroke itself")
    b = inst.render([N(46, 0.2, 0.1, 104, "hit"), N(46, 0.7, 0.1, 104, "hit")], seed=5)
    got = level_at(b, 1.6, 2.0)
    rep.check(f"{iid} a second open stroke does not stop the first (dB re one stroke)", round(got - ref, 1), got - ref >= 0.0, ">= 0")
    b = inst.render([N(42, 0.2, 0.1, 104, "hit"), N(46, 0.25, 0.1, 104, "hit")], seed=5)
    c = inst.render([N(42, 0.2, 0.1, 104, "hit")], seed=5)
    d0 = level_at(b, 0.2, 0.245) - level_at(c, 0.2, 0.245)
    rep.check(f"{iid} an open stroke does not stop a closed one (dB)", round(d0, 2), abs(d0) < 0.5, "|d| < 0.5")


def _v(start, rank=0.0, group="hat", limit=0, stroke="x", n=SR):
    return Voice(start + prep.PRE, np.zeros((n, 2), dtype=np.float32), 1.0, group=group, rank=rank, limit=limit, stroke=stroke)


RANK = {"tight": 0.0, "closed": 1.0, "loose": 2.0, "quarter": 3.0, "half": 4.0, "open": 5.0, "foot splash": 5.5}
wrong = []
for ringing, r1 in RANK.items():
    for later, r2 in list(RANK.items()) + [("pedal", -1.0)]:
        v = _v(0, r1)
        if later == "foot splash":
            stop = Stop(4800, "hat")
        elif later == "open":
            stop = None
        else:
            stop = Stop(4800, "hat", below=r2 if r2 >= 0 else -1.0)
        plan_cuts([v], [stop] if stop else [])
        should = later in ("pedal", "foot splash") or (later != "open" and r2 < r1)
        if (v.cut is not None) != should:
            wrong.append((ringing, later))
rep.check("hi-hat rules: a more closed stroke, the pedal or a foot splash stops what rings; nothing else does", len(wrong),
          not wrong, "0 wrong of 56 pairs", str(wrong[:4]))
v1, v2 = _v(0, group="kick"), _v(9600, group="kick")
plan_cuts([v1, v2], [Stop(0, "kick"), Stop(9600, "kick")])
rep.check("a kick stroke damps the one before it, not itself", str((v1.cut is not None, v2.cut is not None)),
          v1.cut is not None and v2.cut is None, "(True, False)")
vs = [_v(i * 12000, group="ride", limit=5, stroke="ride", n=8 * SR) for i in range(8)]
plan_cuts(vs, [])
cuts = [v.cut[0] if v.cut else None for v in vs]
ok = all(cuts[i] is not None and abs(cuts[i] - (5 * 12000 + prep.PRE)) < 2 for i in range(3)) and all(c is None for c in cuts[3:])
rep.check("a cymbal carries at most its limit of ringing strokes (ride: 5)", str([c is not None for c in cuts]), ok,
          "the first three of eight give way when the sixth, seventh and eighth land")

# ====================================================================================== 7. cymbals: choke
kit = kits["drumkit"]
for k, label in ((49, "crash"), (52, "china"), (51, "ride"), (57, "second crash"), (55, "splash")):
    a = kit.render([N(k, 0.2, 0.6, 112, "hit")], seed=6)
    b = kit.render([N(k, 0.2, 0.6, 112, "choke")], seed=6)
    d = level_at(b, 1.15, 1.35) - level_at(a, 1.15, 1.35)
    rep.check(f"drumkit[{k}] {label} choke: 350-550 ms after the hand (dB re ringing)", round(d, 1), d <= -40.0, "<= -40 dB")
    sc = click_score(b, 0.8)
    rep.check(f"drumkit[{k}] {label} choke: click where the hand lands", round(sc, 2), sc < 12.0, "< 12 dB")
    same = np.array_equal(a[: int(0.79 * SR)], b[: int(0.79 * SR)])
    rep.check(f"drumkit[{k}] {label} choke: untouched until the hand lands", same, same)
a = kit.render([N(49, 0.2, 0.6, 112, "choke")], seed=6)
b = kit.render([N(49, 0.2, 2.0, 112, "hit", params={"choke": 0.6})], seed=6)
c = kit.render([N(49, 0.2, 0.6, 112, "hit", params={"choke": True})], seed=6)
n = int(1.6 * SR)
rep.check("drumkit[49] params {'choke': seconds} and {'choke': true} equal the articulation", bool(np.array_equal(a[:n], b[:n]) and np.array_equal(a[:n], c[:n])),
          bool(np.array_equal(a[:n], b[:n]) and np.array_equal(a[:n], c[:n])))
a = kit.render([N(49, 0.2, 0.2, 112, "hit"), N(49, 1.2, 0.3, 112, "hit")], seed=6)
b = kit.render([N(49, 0.2, 0.2, 112, "hit"), N(49, 1.2, 0.3, 112, "choke")], seed=6)
d = level_at(b, 1.85, 2.05) - level_at(a, 1.85, 2.05)
rep.check("drumkit[49] a choke also damps the stroke still ringing (dB re ringing)", round(d, 1), d <= -35.0, "<= -35 dB")
a = kit.render([N(49, 0.2, 0.2, 112, "hit"), N(51, 0.4, 0.3, 100, "hit")], seed=6)
b = kit.render([N(49, 0.2, 0.2, 112, "hit"), N(51, 0.4, 0.3, 100, "choke")], seed=6)
d = level_at(b, 1.6, 2.0) - level_at(a, 1.6, 2.0)
rep.check("drumkit: choking the ride leaves the crash ringing (dB)", round(d, 1), d >= -3.0, ">= -3 dB")
bk = kits["drumkit_brushes"]
a = bk.render([N(51, 0.2, 0.5, 112, "hit")], seed=6)
b = bk.render([N(51, 0.2, 0.5, 112, "choke")], seed=6)
d = level_at(b, 1.05, 1.25) - level_at(a, 1.05, 1.25)
rep.check("drumkit_brushes[51] ride choke (dB re ringing)", round(d, 1), d <= -30.0, "<= -30 dB")

# ====================================================================================== 8. the stick roll
for v in (64, 96, 120):
    dd, ww = [], []
    for s in (1, 2):
        y = kit.render([N(38, 0.0, 5.0, v, "roll")], seed=s)
        t, lk = loudness_curve(y[: int(5 * SR)], 0.4, 0.05)
        mid = lk[(t > 0.6) & (t < 4.6)]
        dd.append(float(np.median(mid)) - lufs_hit(kit, 38, v))
        ww.append(float(mid.max() - mid.min()))
    rep.check(f"drumkit[38] roll v{v}: steady level re a hit of the same velocity (dB)", round(float(np.mean(dd)), 2),
              abs(np.mean(dd) + 1.0) <= 1.5, "-1 +-1.5 dB")
    rep.check(f"drumkit[38] roll v{v}: evenness (momentary loudness, max - min, dB)", round(float(np.mean(ww)), 2), np.mean(ww) <= 3.0, "<= 3 dB")
y = kit.render([N(38, 0.0, 5.0, 96, "roll")], seed=1)
hp = signal.sosfilt(signal.butter(4, 1500, "high", fs=SR, output="sos"), mono(y))[SR: 4 * SR]
env = np.sqrt((hp[: len(hp) // 48 * 48].reshape(-1, 48) ** 2).mean(axis=1))
E = np.abs(np.fft.rfft((env - env.mean()) * np.hanning(len(env)), 1 << 16))
f = np.fft.rfftfreq(1 << 16, 0.001)
band = (f >= 5) & (f <= 60)
line = float(f[band][np.argmax(E[band])])
rep.check("drumkit[38] roll: strongest pulse of the envelope (Hz)", round(line, 2), abs(line - kit.ROLL_HAND_RATE) <= 0.5,
          f"{kit.ROLL_HAND_RATE} +-0.5 (hand strokes per second; a recorded closed roll: 17.4)")
half = float(20 * np.log10(E[np.argmin(np.abs(f - kit.ROLL_HAND_RATE / 2))] / np.median(E[band])))
rep.info("drumkit[38] roll: pulse at half the stroke rate, the weaker hand (dB over the median line)", round(half, 1),
         "recorded closed roll: +17 to +25 dB at 8.7 Hz")
D = 4.0
y = kit.render([N(38, 0.0, D, 120, "roll", expr=[[0.0, 0.14], [D, 1.0]])], seed=7)
t, lk = loudness_curve(y, 0.4, 0.05)
seg = lk[(t > 0.4) & (t < D - 0.1)]
rep.check("drumkit[38] crescendo roll: rise (dB)", round(float(seg[-5:].mean() - seg[:5].mean()), 1), seg[-5:].mean() - seg[:5].mean() >= 12.0, ">= 12 dB")
dip = float(np.max(np.maximum.accumulate(seg) - seg))
rep.check("drumkit[38] crescendo roll: no dip (dB under the running maximum)", round(dip, 2), dip <= 3.0, "<= 3 dB")
y = kit.render(pat.snare_roll(0.0, 3.0), seed=8)
t, lk = loudness_curve(y, 0.1, 0.01)
sag = float(lk[(t > 2.4) & (t < 2.95)].max() - lk[(t > 2.75) & (t < 2.95)].min())
rep.check("drumkit[38] roll into a rimshot: no gap before the hit (dB sag in the last 250 ms)", round(sag, 2), sag <= 6.0, "<= 6 dB")
y2 = kit.render(pat.snare_roll(0.0, 3.0)[:1], seed=8)              # the roll alone: same strokes, same seed
on = onset_ms(y[: len(y2)] - y2[: len(y)], 3.0, look=0.02)
rep.check("drumkit: the strokes after the roll on their event (ms; roll subtracted)", round(on, 3), abs(on) <= 0.5, "|t| <= 0.5 ms")
for v in (40, 127):
    y = kit.render([N(38, 0.2, 1.7, v, "roll")], seed=9)
    end = 20 * np.log10(np.abs(y[-int(0.05 * SR):]).max() + 1e-12)
    rep.check(f"drumkit[38] roll v{v}: tail ends silent (dBFS)", round(float(end), 1), end < -70, "< -70")

# ====================================================================================== 9. brushes: flutter and sweep
flut_off = pool("b_flutter_snare").top - pool("b_snare").top
_fl = pool("b_flutter_snare")
raw_wander = 0.0
for i_ in range(len(_fl.entries)):                                 # a hand fluttering a brush is not a machine
    _t, _lk = loudness_curve(np.asarray(_fl.audio(i_), dtype=np.float64), 0.4, 0.05)
    raw_wander = max(raw_wander, float(_lk[6:-6].max() - _lk[6:-6].min()))
for v in (64, 110):
    y = bk.render([N(38, 0.0, 4.0, v, "roll")], seed=1)
    t, lk = loudness_curve(y[: int(4 * SR)], 0.4, 0.05)
    mid = lk[(t > 0.5) & (t < 3.6)]
    d = float(np.median(mid)) - lufs_hit(bk, 38, v)
    rep.check(f"drumkit_brushes[38] flutter v{v}: level re a tap of the same velocity (dB)", round(d, 2), abs(d - flut_off) <= 1.5,
              f"{flut_off:.1f} +-1.5 dB (as recorded)")
    rep.check(f"drumkit_brushes[38] flutter v{v}: evenness (max - min, dB)", round(float(mid.max() - mid.min()), 2),
              mid.max() - mid.min() <= raw_wander + 0.5, f"<= the recording's own {raw_wander:.1f} + 0.5 dB")
y = bk.render([N(38, 0.0, 9.0, 100, "roll")], seed=2)        # longer than the 6 s recording: stitched
t, lk = loudness_curve(y[: int(9 * SR)], 0.4, 0.05)
mid = lk[(t > 0.5) & (t < 8.6)]
rep.check("drumkit_brushes[38] flutter 9 s (longer than the recording): evenness (dB)", round(float(mid.max() - mid.min()), 2),
          mid.max() - mid.min() <= raw_wander + 0.5, f"<= the recording's own {raw_wander:.1f} + 0.5 dB")
cl = [c for c in find_clicks(y[int(0.3 * SR): int(8.7 * SR)], threshold_db=18.0)]
rep.info("drumkit_brushes[38] flutter 9 s: isolated spikes found (brush wires are spiky by nature)", len(cl))
y = bk.render([N(38, 0.0, 3.0, 120, "roll", expr=[[0.0, 0.2], [3.0, 1.0]])], seed=3)
t, lk = loudness_curve(y, 0.4, 0.05)
seg = lk[(t > 0.4) & (t < 2.9)]
rep.check("drumkit_brushes[38] flutter crescendo: rise (dB)", round(float(seg[-4:].mean() - seg[:4].mean()), 1), seg[-4:].mean() - seg[:4].mean() >= 10.0, ">= 10 dB")
for k in (38, 43):
    for Dn in (0.5, 1.0, 2.5):
        y = bk.render([N(k, 0.3, Dn, 104, "swish")], seed=4)
        t, lk = loudness_curve(y, 0.1, 0.01)
        tp = float(t[int(np.argmax(lk))] - 0.3)
        rep.check(f"drumkit_brushes[{k}] swish {Dn} s: loudest inside the event (s after its start)", round(tp, 2),
                  0.08 * Dn <= tp <= 0.8 * Dn, f"{0.08 * Dn:.2f} .. {0.8 * Dn:.2f}")
        end = 20 * np.log10(np.abs(y[-int(0.05 * SR):]).max() + 1e-12)
        gone = level_at(y, 0.3 + Dn + 0.65, 0.3 + Dn + 0.75)
        rep.check(f"drumkit_brushes[{k}] swish {Dn} s: gone 0.65 s after its end (dBFS)", round(gone, 1), gone < -100.0, "< -100")
    L = [float(np.mean([lufs_momentary_max(bk.render([N(k, 0.0, 1.5, v, "swish")], seed=s_)) for s_ in (5, 6, 7, 8)]))
         for v in (30, 50, 70, 90, 110, 127)]            # the loud sweeps are uneven by nature: mean of four
    steps = [b_ - a_ for a_, b_ in zip(L, L[1:])]
    rep.check(f"drumkit_brushes[{k}] swish: louder with velocity (smallest step, dB)", round(min(steps), 2), min(steps) > 0.0, "> 0",
              f"v30 {L[0]:.1f} .. v127 {L[-1]:.1f} LUFS")
    tables["drumkit_brushes"][f"{k} swish"] = {"name": f"{bk.KEYS[k].name}: sweep 1.5 s", "lufs": {str(v): round(x, 2) for v, x in zip((30, 50, 70, 90, 110, 127), L)}}
y = bk.render([N(38, 0.0, 2.0, 120, "swish", expr=[[0.0, 0.2], [2.0, 1.0]])], seed=6)
d = level_at(y, 1.5, 1.95) - level_at(y, 0.1, 0.55)
rep.check("drumkit_brushes[38] swish with expr follows it (second half re first, dB)", round(d, 1), d >= 8.0, ">= 8 dB")
a = bk.render([N(38, 0.0, 2.0, 110, "swish")], seed=7)
b = bk.render([N(38, 0.0, 2.0, 110, "swish"), N(38, 0.6, 0.1, 1, "swish")], seed=7)       # a whisper takes over
d = level_at(b, 0.95, 1.2) - level_at(a, 0.95, 1.2)
rep.check("drumkit_brushes[38] a new swish takes over from the last (old sweep 350-600 ms later, dB)", round(d, 1), d <= -20.0, "<= -20 dB")

# ====================================================================================== 10. where the kit sits
LEAN = {}
for iid, inst in kits.items():
    for k in keys_to_test(iid):
        LEAN[(iid, k)] = float(np.mean([stereo_lean(inst.render([N(k, 0.2, 0.2, v, "hit")], seed=1)) for v in (70, 110)]))
calib_lean = {iid: {str(k): round(v, 2) for (i2, k), v in LEAN.items() if i2 == iid} for iid in kits}
for iid in kits:
    g = lambda k: LEAN[(iid if (iid, k) in LEAN else "drumkit", k)]
    rep.check(f"{iid} kick centred (right - left, dB)", round(g(36), 2), abs(g(36)) <= 0.3, "|d| <= 0.3")
    rep.check(f"{iid} snare centred (right - left, dB)", round(g(38), 2), abs(g(38)) <= 1.0, "|d| <= 1")
    rep.check(f"{iid} hi-hat to the right (closed, open, pedal; smallest lean, dB)", round(min(g(42), g(46), g(44)), 2),
              min(g(42), g(46), g(44)) >= 0.5, ">= +0.5")
    toms = [g(41), g(43), g(45), g(48)]
    rep.check(f"{iid} toms to the left, the lower the further (22, 18, 15, 14 in; dB)", str([round(x, 1) for x in toms]),
              toms[0] <= toms[1] + 1.0 and toms[1] <= toms[2] + 1.0 and toms[2] < toms[3] < 0.0 and toms[0] <= -6.0, "ordered, 22 in <= -6")
    rep.check(f"{iid} ride to the left, crash to the right (dB)", f"{g(51):+.1f} / {g(49):+.1f}", g(51) < -0.5 and g(49) > 0.3, "< -0.5 / > +0.3")
rep.check("drumkit snare strokes all centred (edge, rimshot, sidestick; largest lean, dB)",
          round(max(abs(LEAN[("drumkit", k)]) for k in (37, 39, 40)), 2), max(abs(LEAN[("drumkit", k)]) for k in (37, 39, 40)) <= 1.0, "<= 1")
ev = pat.rock_beat(bars=1) + pat.tom_fill(t0=2.5)
a = kits["drumkit"].render(ev, seed=2)
b = INSTRUMENTS["drumkit"](perspective="drummer").render(ev, seed=2)
rep.check("perspective='drummer' is the same performance with the channels swapped", bool(np.array_equal(a[:, ::-1], b)), bool(np.array_equal(a[:, ::-1], b)))
try:
    INSTRUMENTS["drumkit"](perspective="sideways")
    ok = False
except ValueError:
    ok = True
rep.check("an unknown perspective is refused", ok, ok, "ValueError")

# ====================================================================================== 11. grooves
GROOVES = {"drumkit": {"rock beat": pat.rock_beat(), "swing on the ride": pat.swing_ride(), "tom fill": pat.tom_fill(),
                       "crescendo roll": pat.snare_roll()},
           "drumkit_brushes": {"brush swing": pat.brush_swing(), "rock beat with brushes": [e for e in pat.rock_beat() if True]}}
groove_stats = {}
for iid, gs in GROOVES.items():
    inst = kits[iid]
    for name, ev in gs.items():
        a = inst.render(ev, seed=11)
        gr, share = inst.last_gain_reduction_db, inst.last_limited_share
        b = inst.render(ev, seed=11)
        c = inst.render(ev, seed=12)
        rep.check(f"{iid} {name}: same seed, same samples", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
        rep.check(f"{iid} {name}: another seed differs", not np.array_equal(a, c), not np.array_equal(a, c))
        pk, tp = peak_db(a), true_peak_db(a)
        rep.check(f"{iid} {name}: peak", round(pk, 2), pk < -1.0, "< -1 dBFS")
        rep.check(f"{iid} {name}: true peak", round(tp, 2), tp < -0.5, "< -0.5 dBTP")
        dc = float(np.max(np.abs(dc_offset(a))))
        rep.check(f"{iid} {name}: DC", dc, dc < 1e-3, "< 1e-3")
        excl = [(e.start - 0.002, e.start + (e.duration + 0.1 if e.articulation in ("roll", "swish") else 0.06)) for e in ev]
        excl += [(e.end - 0.01, e.end + 0.05) for e in ev if e.articulation == "choke"]
        cl = [x for x in find_clicks(a) if not any(x0 <= x[0] <= x1 for x0, x1 in excl)]
        rep.check(f"{iid} {name}: clicks outside strokes", len(cl), len(cl) == 0, "0", str(cl[:3]))
        end = 20 * np.log10(np.abs(a[-int(0.05 * SR):]).max() + 1e-12)
        rep.check(f"{iid} {name}: ends silent (dBFS)", round(float(end), 1), end < -70.0, "< -70")
        groove_stats[f"{iid}: {name}"] = {"events": len(ev), "seconds": round(len(a) / SR, 2), "lufs_m_max": round(lufs_momentary_max(a), 2),
                                          "peak_dbfs": round(pk, 2), "bus_limiter_db": round(gr, 2), "bus_limiter_share": round(share, 5)}
        rep.info(f"{iid} {name}: bus limiter deepest reduction (dB) / share of samples", f"{gr:.2f} / {100 * share:.3f} %")
ev = [N(k, 0.2, 0.3, 127, "hit") for k in (36, 38, 49, 46, 41, 43, 51, 40)]
y = kit.render(ev, seed=13)
pk, tp = peak_db(y), true_peak_db(y)
rep.check("drumkit eight strokes at once at velocity 127: peak", round(pk, 2), pk < -1.0, "< -1 dBFS", f"bus limiter {kit.last_gain_reduction_db:.1f} dB")
rep.check("drumkit eight strokes at once at velocity 127: true peak", round(tp, 2), tp < -0.5, "< -0.5 dBTP")

# ====================================================================================== 12. drumkit_jazz
# The jazz kit (Virtuosity Drums) has its own catalogue, cache and microphone mix (drumkit_jazz_prep.py). Its rows
# follow the rows of the two Big Rusty kits, which are untouched above.
import drumkit_jazz_prep as jprep                                      # noqa: E402

F3 = [50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000]
SOS3 = [signal.butter(3, [f_ / 2 ** (1 / 6), f_ * 2 ** (1 / 6)], "band", fs=SR, output="sos") for f_ in F3]


def third_octaves(x):
    return np.array([10 * np.log10((signal.sosfilt(s_, x, axis=0) ** 2).sum() + 1e-20) for s_ in SOS3])


def level_ms(y):
    """Level of the louder channel in frames of 1 ms (dB)."""
    a_ = np.abs(np.asarray(y, dtype=np.float64)).max(axis=1)
    nf = len(a_) // 48
    return 10 * np.log10((a_[: nf * 48].reshape(nf, 48) ** 2).mean(axis=1) + 1e-20)


def jazz_microphones(st, tag, close_sign=None, n=None):
    """The microphones of one take as the kit mixes them, read from the library here (not through
    drumkit_jazz_prep.read_mix): {"overheads", "room", "close"} at their gains, and each file's first arrival (ms)."""
    lib = jprep.library(jprep.LIB) / "Samples"

    def rd(mic):
        x, sr = sf.read(str(lib / mic / st.folder / f"{mic}_{st.folder}_{st.art}{tag}.{st.ext}"), dtype="float64", always_2d=True)
        a_ = np.abs(x).max(axis=1)
        return x, int(np.argmax(a_ > a_[: int(0.06 * sr)].max() * 10 ** (-30 / 20))) / sr * 1000.0

    oh, t_oh = rd("oh")
    room, t_room = rd("room")
    if st.cymbal:
        room = signal.sosfiltfilt(signal.butter(2, jprep.RUMBLE_HZ, "high", fs=SR, output="sos"), room, axis=0)
    parts = {"overheads": oh * 10 ** (jprep.G_OH_DB / 20), "room": room * 10 ** (jprep.G_ROOM_DB / 20)}
    firsts = {"overheads": t_oh, "room": t_room}
    if st.close:
        c, firsts["close"] = rd(st.close)
        parts["close"] = np.repeat(c, 2, axis=1) * ((jprep.CLOSE_SIGN if close_sign is None else close_sign) * 10 ** (jprep.G_CLOSE_DB / 20))
    return ({k_: v_[:n] for k_, v_ in parts.items()} if n else parts), firsts


def jazz_section():
    iid = "drumkit_jazz"
    jz = INSTRUMENTS[iid]()
    sticks = kits["drumkit"]
    first = {}
    for k, spec in jz.KEYS.items():                      # one key per different stroke: the one that is not "the same as" another
        if spec.stroke not in first or ("the same" in jz.KEYS[first[spec.stroke]].name and "the same" not in spec.name):
            first[spec.stroke] = k
    uniq = sorted(first.values())
    SOFT, FLAM = (44, 64), 67                            # two cymbals closing have no impact; a flam has two

    # ---------------------------------------------------------------- key map
    rep.check(f"{iid} registered in folder drumkit", reg.get(iid), reg.get(iid) == "drumkit")
    d = create(iid).describe()
    km = d.get("keymap", {})
    named = all(v.get("name") and v.get("articulations") for v in km.values())
    rep.check(f"{iid} describe(): every key named with its articulations", len(km), bool(km) and named and set(km) == set(jz.KEYS), "all keys")
    rep.check(f"{iid} describe(): family percussion, unpitched", f"{d['family']}, {d['unpitched']}", d["family"] == "percussion" and d["unpitched"] is True)
    lo = d["ranges"]["hit"][0]
    rep.check(f"{iid} lowest key of the hit range is mapped (tools/dynamic_tables.py measures it)", lo, lo in jz.KEYS and "hit" in jz.KEYS[lo].arts)
    absent = sorted(set(sticks.KEYS) - set(jz.KEYS))
    rep.check(f"{iid} has every key of drumkit but the china and the stack", str(absent), absent == [52, 66], "[52, 66]")
    less = [k for k in jz.KEYS if k in sticks.KEYS and not set(sticks.KEYS[k].arts) <= set(jz.KEYS[k].arts)]
    rep.check(f"{iid} every shared key has drumkit's articulations", len(less), not less, "0", str(less))
    missing = [k for k in GM if k not in jz.KEYS]
    rep.check(f"{iid} has the General MIDI keys of the brief", len(GM) - len(missing), missing == [52], "18 of 19 (no china)", str(missing))
    own = sorted(k for k in jz.KEYS if k not in sticks.KEYS)
    rep.check(f"{iid} its own sounds lie above drumkit's keys", f"{own[0]}..{own[-1]} ({len(own)} keys)", own[0] > max(sticks.KEYS), "> 66")
    for name, ev in (("rock beat", pat.rock_beat()), ("swing on the ride", pat.swing_ride()), ("tom fill", pat.tom_fill()), ("crescendo roll", pat.snare_roll())):
        try:
            ok = bool(np.abs(jz.render(ev, seed=11)).max() > 0.01)
        except PlayabilityError:
            ok = False
        rep.check(f"{iid} plays a part written for drumkit: {name}", ok, ok, "renders")
    for k, a in [(52, "hit"), (66, "hit"), (54, "hit"), (38.5, "hit"), (36, "roll"), (42, "choke"), (67, "roll"), (81, "hit"), (34, "hit")]:
        try:
            jz.render([N(k, 0.0, 0.5, 90, a)])
            ok = False
        except PlayabilityError:
            ok = True
        rep.check(f"{iid} refuses key {k} '{a}'", ok, ok, "PlayabilityError")

    # ---------------------------------------------------------------- standard battery per key
    for k in uniq:
        n0 = len(rep.rows)
        standard_battery(rep, KeyView(jz, k), pitched=[], sustained=[], reference_art="hit", skip=("pitch", "determinism", "release", "loudness"))
        for r in rep.rows[n0:]:
            r["check"] = f"{iid}[{k}] {r['check']}"
        y = jz.render([N(k, 0.0, 1.0, 100, "hit")], seed=7)
        end = float(20 * np.log10(np.abs(y[-int(0.05 * SR):]).max() + 1e-12))
        rep.check(f"{iid}[{k}] release: tail reaches silence (dBFS)", round(end, 1), end < -70.0, "end < -70 dBFS")
        rise = release_rise(y)
        rep.check(f"{iid}[{k}] release: no re-swell (250 ms RMS, dB)", round(rise, 2), rise < 4.0, "rise < 4 dB")

    # ---------------------------------------------------------------- timing
    worst, worst_at, late = 0.0, "", []
    for k in uniq:
        if k in SOFT or k == FLAM:
            continue
        for v in (20, 64, 96, 127):
            on = onset_ms(jz.render([N(k, T_EV, 0.2, v, "hit")], seed=3), T_EV)
            if abs(on) > abs(worst):
                worst, worst_at = on, f"key {k} v{v}"
            if abs(on) > 0.5:
                late.append((k, v, round(on, 2)))
    rep.check(f"{iid} first arrival of every impact on the event (worst, ms)", round(worst, 3), not late, "|t| <= 0.5 ms (brief: 2 ms)", f"{worst_at}; {late[:4]}")
    vals = [onset_ms(jz.render([N(k, T_EV, 0.2, v, "hit")], seed=s), T_EV) for k in SOFT for v in (20, 64, 96, 127) for s in (3, 4)]
    w = max(vals, key=abs)
    rep.check(f"{iid} hi-hat pedal and foot splash begin on the event (worst, ms)", round(w, 3), abs(w) <= 2.0, "|t| <= 2 ms (the brief)",
              "two cymbals closing have no impact: the take is cut where its level first comes within 12 dB of its loudest, and "
              "the 1 ms fade into a sound that is already there reads as a start before the event")
    i0 = int(T_EV * 1000)
    for k in SOFT:
        t6, tp = [], []
        for s in (1, 2, 3, 4):
            e = level_ms(jz.render([N(k, T_EV, 0.2, 100, "hit")], seed=s))[i0: i0 + 60]
            t6.append(int(np.argmax(e > e.max() - 6.0)))
            tp.append(int(np.argmax(e)))
        rep.info(f"{iid}[{k}] {jz.KEYS[k].name[:20]}: level within 6 dB of its loudest / loudest millisecond (ms after the event)",
                 f"{min(t6)}-{max(t6)} / {min(tp)}-{max(tp)}", "the cymbals close over some milliseconds; the foot's noise before they touch is dropped")
    mains, graces, single = [], [], []
    for v in (30, 45, 64, 80, 96, 110, 127):
        for s in (3, 4):
            e = level_ms(jz.render([N(FLAM, T_EV, 0.2, v, "hit")], seed=s))[i0 - 4: i0 + 16]
            mains.append(int(np.argmax(e > e.max() - 6.0)) - 4)
            graces.append(pool("j_flam").entries[jz.last_takes[0][1]]["lead"] / 48.0)
            e = level_ms(jz.render([N(38, T_EV, 0.2, v, "hit")], seed=s))[i0 - 4: i0 + 16]
            single.append(int(np.argmax(e > e.max() - 6.0)) - 4)
    rep.check(f"{iid}[67] flam: the main stroke on the event (first millisecond within 6 dB of its loudest, ms after the event)",
              f"{min(mains)} .. {max(mains)}", 0 <= min(mains) and max(mains) <= 4, "0 .. 4 ms",
              f"a single snare stroke: {min(single)} .. {max(single)} ms")
    rep.info(f"{iid}[67] flam: the grace note sounds before the event (ms)", f"{min(g for g in graces if g > 0):.0f} .. {max(graces):.0f}",
             f"as recorded; {sum(1 for g in graces if g == 0)} of {len(graces)} strokes played the softest take, which is one stroke")
    att = {k: float(np.mean([attack_ms(jz.render([N(k, T_EV, 0.2, v, "hit")], seed=3), T_EV) for v in (64, 110)])) for k in uniq if k not in SOFT and k != FLAM}
    grp = {"kick": (35, 36), "snare": (37, 38, 39, 40, 68, 69, 70, 71, 72, 73, 74), "toms": (41, 48, 75, 76, 77, 78, 79, 80), "hi-hat": (42, 46, 62, 63),
           "cymbals": (49, 51, 53, 55, 57, 59, 65)}
    for name, ks in grp.items():
        vals = [att[k] for k in ks]
        rep.info(f"{iid} {name}: level within 6 dB of the first 10 ms' loudest half millisecond (ms after the event)", f"{min(vals):.2f} .. {max(vals):.2f}",
                 "the overheads arrive 1.6 ms after the close microphone, the room pair 6 ms after the overheads, as recorded")
    for k in (38, 73):
        ons, pks = [], []
        for s in (3, 4, 5, 6):
            y = jz.render([N(k, T_EV, 1.0, 100, "roll")], seed=s)
            ons.append(onset_ms(y, T_EV))
            e = level_ms(signal.sosfilt(signal.butter(4, 1500, "high", fs=SR, output="sos"), np.asarray(y, dtype=np.float64), axis=0))[i0: i0 + 45]
            pks.append(int(np.argmax(e)))
        w = max(ons, key=abs)
        rep.check(f"{iid}[{k}] roll: it begins on the event (worst of 4, ms)", round(w, 3), abs(w) <= 2.0, "|t| <= 2 ms (the brief)",
                  "a roll begins in the hollow before a stroke of the recording: the 1 ms fade into a buzz that is already there reads as a start before the event")
        rep.info(f"{iid}[{k}] roll: its first stroke is loudest (ms after the event, level above 1.5 kHz)", f"{min(pks)} .. {max(pks)}",
                 "a stroke of a closed roll swells: 11 to 22 ms from its hollow to its peak in the recordings")

    # ---------------------------------------------------------------- the microphone mix
    for name, tag in (("j_snare", "_vl30"), ("j_kick", "_vl4_rr1"), ("j_tom_lo", "_vl12"), ("j_ride", "_vl3_rr2"), ("j_hat_open", "_vl4_rr1")):
        st = jprep.STROKES[name]
        parts, firsts = jazz_microphones(st, tag)
        ref = sum(parts.values())
        L_ = int(tag[3:].split("_")[0])
        R_ = int(tag.split("rr")[1]) if "rr" in tag else 1
        pr = jprep.prepared(name)
        e = next(e for e in pr.entries if e["layer"] == L_ and e["take"] == R_)
        n = int(0.08 * SR)
        seg = np.asarray(pr.take(e), dtype=np.float64)[jprep.PRE: jprep.PRE + n]
        lag = int(np.argmax(signal.correlate(ref[: 3 * n].sum(axis=1), seg.sum(axis=1), mode="valid")))
        res = seg - ref[lag: lag + n]
        err = float(10 * np.log10((res ** 2).sum() / (seg ** 2).sum() + 1e-20))
        note = f"room pair {firsts['room'] - firsts['overheads']:.2f} ms after the overheads"
        if "close" in firsts:
            note += f", overheads {firsts['overheads'] - firsts['close']:.2f} ms after the close microphone"
        rep.check(f"{name} {tag[1:]}: the prepared take is the microphones added with one common shift (difference, dB)", round(err, 1),
                  err < -50.0, "< -50 dB", note + ", as in the files")
    worst, at = 0.0, ""
    for name, tag in (("j_snare", "_vl34"), ("j_snare", "_vl18"), ("j_snare", "_vl4"), ("j_snare_off", "_vl30"), ("j_rimshot", "_vl11"), ("j_cross", "_vl14"),
                      ("j_kick", "_vl4_rr1"), ("j_kick", "_vl2_rr2"), ("j_tom_hi", "_vl15"), ("j_tom_lo", "_vl15"), ("j_hat_closed", "_vl4_rr1"),
                      ("j_ride", "_vl3_rr2"), ("j_crash", "_vl3_rr2")):
        parts, _ = jazz_microphones(jprep.STROKES[name], tag, n=SR)
        bm = third_octaves(sum(parts.values()))
        dd = bm - 10 * np.log10(sum(10 ** (third_octaves(p_) / 10) for p_ in parts.values()))
        i = int(np.argmin(np.where(bm > bm.max() - 25.0, dd, 9.0)))
        if dd[i] < worst:
            worst, at = float(dd[i]), f"{name}{tag} at {F3[i]} Hz"
    worst_cancel = (worst, at)
    rep.check(f"{iid} microphones: nothing cancels (worst third octave of a mix re the summed energy of its microphones, dB)", round(worst, 1),
              worst >= -5.0, ">= -5 dB (13 takes; the bands within 25 dB of a take's loudest)", at)
    body = {}
    for label, name, tag, bands in (("snare", "j_snare", "_vl34", (200, 250)), ("kick", "j_kick", "_vl4_rr1", (80, 100, 125))):
        out = []
        for sign in (jprep.CLOSE_SIGN, -jprep.CLOSE_SIGN):
            parts, _ = jazz_microphones(jprep.STROKES[name], tag, close_sign=sign, n=SR)
            dd = third_octaves(sum(parts.values())) - 10 * np.log10(sum(10 ** (third_octaves(p_) / 10) for p_ in parts.values()))
            out.append(float(np.mean([dd[F3.index(f_)] for f_ in bands])))
        body[label] = {"bands_hz": list(bands), "inverted_db": round(out[0], 2), "as_recorded_db": round(out[1], 2)}
        rep.check(f"{iid} {label} microphone inverted: the drum's body adds up (third octaves {bands} Hz, mix re the summed energy of its microphones, dB)",
                  round(out[0], 2), out[0] > out[1] and out[0] > -1.0, "> -1 dB, and more than as recorded", f"as recorded: {out[1]:+.1f} dB")

    # ---------------------------------------------------------------- velocity ladder, levels, headroom
    jt = {}
    for k in uniq:
        key = jz.KEYS[k]
        L = [lufs_hit(jz, k, v) for v in LADDER]
        jt[str(k)] = {"name": key.name, "target_v96": round(jz.level_lufs(k, 96), 2), "lufs": {str(v): round(x, 2) for v, x in zip(LADDER, L)}}
        target, got = jz.level_lufs(k, 96), L[LADDER.index(96)]
        rep.check(f"{iid}[{k}] {key.name[:32]}: velocity 96 on its target (LUFS)", round(got, 2), abs(got - target) <= 1.0, f"{target:.1f} +-1")
        if key.drum:
            rep.check(f"{iid}[{k}] a drum: inside the CONTRACT's reference window at velocity 96 (LUFS, measured)", round(got, 2),
                      abs(got + 20.0) <= 2.0 and abs(got - target) <= 0.5, "-20 +-2 LUFS(M max), and within 0.5 dB of its target", f"target {target:.2f}")
        lim = limiting_db(jz, k, 127)
        rep.check(f"{iid}[{k}] headroom limiting at velocity 127 (dB off the peak, the four loudest takes)", round(lim[0], 2), lim[0] <= 3.0, "<= 3.0 dB",
                  f"at v112: {limiting_db(jz, k, 112)[0]:.1f} dB, at v96: {limiting_db(jz, k, 96)[0]:.1f} dB; the spikiest take at v127: {lim[1]:.1f} dB")
        pk = max(peak_db(jz.render([N(k, 0.0, 0.2, 127, "hit")], seed=s)) for s in (1, 2, 3, 4))
        rep.check(f"{iid}[{k}] velocity 127 peak (worst of 4)", round(pk, 2), pk <= -3.0, "<= -3 dBFS")
        steps = [b - a for a, b in zip(L, L[1:])]
        rep.check(f"{iid}[{k}] loudness rises with every velocity step (smallest step, dB)", round(min(steps), 2), min(steps) > 0.0, "> 0",
                  f"v8 {L[0]:.1f} .. v127 {L[-1]:.1f} LUFS, range {L[-1] - L[0]:.1f} dB")
        p = pool(key.stroke)
        span = float(p.lufs[-1] - p.lufs[0])
        if span >= 6.0:
            lay = []
            for v in (24, 120):
                got_ = []
                for s in (1, 2):
                    jz.render([N(k, 0.0, 0.2, v, "hit")], seed=s)
                    got_.append(p.entries[jz.last_takes[0][1]]["lufs"])
                lay.append(float(np.mean(got_)))
            rep.check(f"{iid}[{k}] a harder stroke plays a louder recording (dB between v24 and v120 takes)", round(lay[1] - lay[0], 1),
                      lay[1] - lay[0] >= min(6.0, 0.45 * span), ">= 6 dB, or 45 % of what was recorded", f"{len(p.entries)} takes, recorded span {span:.1f} dB")
        else:
            rep.info(f"{iid}[{k}] recorded at one dynamic: velocity sets the level only (span of its takes, dB)", round(span, 1), f"{len(p.entries)} takes")
    tables[iid] = jt

    # ---------------------------------------------------------------- repeated hits; the ride; ghost notes; feathering
    for k, label, need in ((38, "snare", 4), (51, "ride", 3), (42, "closed hat", 3), (36, "kick", 3), (48, "rack tom", 3), (41, "floor tom", 3), (37, "cross-stick", 3)):
        ev = pat.sixteenths(k, t0=0.2, n=16, bpm=100.0, vel=92)
        y = jz.render(ev, seed=4)
        takes = [t for _, t in jz.last_takes]
        same = sum(1 for a, b in zip(takes, takes[1:]) if a == b)
        rep.check(f"{iid}[{k}] {label} sixteenths: a take twice in a row", same, same == 0, "0")
        rep.check(f"{iid}[{k}] {label} sixteenths: different takes among 16 hits", len(set(takes)), len(set(takes)) >= need, f">= {need}")
        m = mono(y)
        segs = [signal.sosfilt(HP1K, m[int(e.start * SR) - 480: int(e.start * SR) + int(0.03 * SR)])[480:] for e in ev]
        xc = [attack_xcorr(segs[i], segs[i + 1]) for i in range(15)]
        rep.check(f"{iid}[{k}] {label} sixteenths: successive attacks alike (worst correlation)", round(max(xc), 3), max(xc) < 0.98,
                  "< 0.98 (the same sample again: 1.0)", f"mean {np.mean(xc):.2f}")
        t, lk = loudness_curve(y, 0.1, 0.005)
        lv = [float(lk[(t >= e.start + 0.02) & (t <= e.start + 0.12)].max()) for e in ev[2:]]
        rep.check(f"{iid}[{k}] {label} sixteenths: level spread of the hits (dB)", round(max(lv) - min(lv), 2), max(lv) - min(lv) <= 3.0, "<= 3 dB")
    ride = sorted([e for e in pat.jazz_swing(t0=0.2) if e.pitch == 51], key=lambda e: e.start)
    y = jz.render(ride, seed=11)
    takes = [t for _, t in jz.last_takes]
    same = sum(1 for a, b in zip(takes, takes[1:]) if a == b)
    rep.check(f"{iid} swing, the ride alone ({len(ride)} strokes): a take twice in a row", same, same == 0, "0")
    rep.check(f"{iid} swing, the ride alone: different takes in play", len(set(takes)), len(set(takes)) >= 6, ">= 6 of 12")
    m = mono(y)
    segs = [signal.sosfilt(HP1K, m[int(e.start * SR) - 480: int(e.start * SR) + int(0.03 * SR)])[480:] for e in ride]
    xc = [attack_xcorr(segs[i], segs[i + 1]) for i in range(len(segs) - 1)]
    rep.check(f"{iid} swing, the ride alone: successive strokes alike (worst correlation of two attacks)", round(max(xc), 3), max(xc) < 0.98,
              "< 0.98 (the same sample again: 1.0)", f"mean {np.mean(xc):.2f}")
    t, lk = loudness_curve(y, 0.1, 0.005)
    lv = [float(lk[(t >= e.start + 0.02) & (t <= e.start + 0.12)].max()) for e in ride]
    again = [abs(lv[i] - lv[j]) for i in range(len(ride)) for j in range(i + 1, len(ride)) if takes[i] == takes[j]]
    rep.info(f"{iid} swing, the ride alone: strokes that share a take, and the nearest two of them in level (dB)", f"{len(again)} pairs / {min(again):.2f}",
             "the ride has 12 takes (3 dynamics x 4): in 24 strokes takes come again, at another level and never next to each other")
    back = sum(1 for i in range(2, len(takes)) if takes[i] == takes[i - 2])
    rep.info(f"{iid} swing, the ride alone: the take before the last one again", back, "avoided where two or more other takes stand at that level")
    rep.check(f"{iid} swing, the ride alone: it breathes (loudest stroke re softest, dB)", round(max(lv) - min(lv), 1), 4.0 <= max(lv) - min(lv) <= 14.0, "4 .. 14 dB",
              f"written velocities {min(e.velocity for e in ride):.0f} .. {max(e.velocity for e in ride):.0f}")
    p = pool("j_snare")
    gh, acc = lufs_hit(jz, 38, 16), lufs_hit(jz, 38, 110)
    rep.check(f"{iid}[38] a ghost note (velocity 16) under an accent (velocity 110) (dB)", round(gh - acc, 1), gh - acc <= -24.0, "<= -24 dB", f"{gh:.1f} LUFS")
    soft = []
    for v in (8, 12, 16, 20, 24):
        for s in (1, 2, 3):
            jz.render([N(38, 0.0, 0.2, v, "hit")], seed=s)
            soft.append(p.entries[jz.last_takes[0][1]])
    d = max(e["lufs"] for e in soft) - p.lufs[-1]
    rep.check(f"{iid}[38] ghost notes are softly played recordings (the loudest take used at velocity 8 to 24, re the hardest take, dB)", round(float(d), 1),
              d <= -20.0, "<= -20 dB", f"{len({e['layer'] for e in soft})} different recorded dynamics among 15 strokes, of 36")
    used = set()
    for v in range(8, 128, 4):
        for s in (1, 2, 3):
            jz.render([N(38, 0.0, 0.2, v, "hit")], seed=s)
            used.add(p.entries[jz.last_takes[0][1]]["layer"])
    rep.check(f"{iid}[38] recorded dynamics of the snare in play over the velocity range", len(used), len(used) >= 30, ">= 30 of 36")
    lay = []
    for v in (14, 16, 18):
        for s in (1, 2, 3, 4):
            jz.render([N(36, 0.0, 0.2, v, "hit")], seed=s)
            lay.append(pool("j_kick").entries[jz.last_takes[0][1]]["layer"])
    rep.check(f"{iid}[36] a feathered kick (velocity 14 to 18) plays the softest recorded dynamic (dynamics used)", str(sorted(set(lay))), set(lay) == {1}, "[1] of 4",
              f"{lufs_hit(jz, 36, 16):.1f} LUFS at velocity 16, {lufs_hit(jz, 36, 16) - lufs_hit(jz, 51, 96):+.1f} dB re the ride at velocity 96")

    # ---------------------------------------------------------------- the hi-hat is one instrument
    a = jz.render([N(46, 0.2, 0.1, 104, "hit")], seed=5)
    ref = level_at(a, 1.6, 2.0)
    for closer, label in ((42, "a closed stroke"), (44, "the pedal"), (62, "a half-open stroke")):
        b = jz.render([N(46, 0.2, 0.1, 104, "hit"), N(closer, 0.7, 0.1, 80, "hit")], seed=5)
        c = jz.render([N(closer, 0.7, 0.1, 80, "hit")], seed=5)
        own, got = level_at(c, 1.6, 2.0), level_at(b, 1.6, 2.0)
        rep.check(f"{iid} open hi-hat stopped by {label}: ring 0.9-1.3 s later (dB re left ringing)", round(got - ref, 1),
                  got - ref <= -30.0 or got <= own + 3.0, "<= -30 dB, or no more than the closing stroke's own tail", f"open alone {ref:.1f} dBFS, closing stroke alone {own:.1f}")
    b = jz.render([N(46, 0.2, 0.1, 104, "hit"), N(46, 0.7, 0.1, 104, "hit")], seed=5)
    got = level_at(b, 1.6, 2.0)
    rep.check(f"{iid} a second open stroke does not stop the first (dB re one stroke)", round(got - ref, 1), got - ref >= 0.0, ">= 0")
    b = jz.render([N(42, 0.2, 0.1, 104, "hit"), N(46, 0.25, 0.1, 104, "hit")], seed=5)
    c = jz.render([N(42, 0.2, 0.1, 104, "hit")], seed=5)
    d0 = level_at(b, 0.2, 0.245) - level_at(c, 0.2, 0.245)
    rep.check(f"{iid} an open stroke does not stop a closed one (dB)", round(d0, 2), abs(d0) < 0.5, "|d| < 0.5")
    a = jz.render([N(63, 0.2, 0.1, 104, "hit")], seed=5)
    b = jz.render([N(63, 0.2, 0.1, 104, "hit"), N(62, 0.7, 0.1, 80, "hit")], seed=5)
    c = jz.render([N(62, 0.7, 0.1, 80, "hit")], seed=5)
    got, own, ref = level_at(b, 1.6, 2.0), level_at(c, 1.6, 2.0), level_at(a, 1.6, 2.0)
    rep.check(f"{iid} a three-quarters open hi-hat is stopped by a half-open stroke: ring 0.9-1.3 s later (dB re left ringing)", round(got - ref, 1),
              got - ref <= -30.0 or got <= own + 3.0, "<= -30 dB, or no more than the closing stroke's own tail")

    # ---------------------------------------------------------------- cymbals: choke
    for k, label in ((49, "crash"), (51, "ride"), (57, "crash with the chain"), (65, "flat ride"), (55, "splash")):
        a = jz.render([N(k, 0.2, 0.6, 112, "hit")], seed=6)
        b = jz.render([N(k, 0.2, 0.6, 112, "choke")], seed=6)
        d = level_at(b, 1.15, 1.35) - level_at(a, 1.15, 1.35)
        rep.check(f"{iid}[{k}] {label} choke: 350-550 ms after the hand (dB re ringing)", round(d, 1), d <= -40.0, "<= -40 dB")
        sc = click_score(b, 0.8)
        rep.check(f"{iid}[{k}] {label} choke: click where the hand lands", round(sc, 2), sc < 12.0, "< 12 dB")
        same = np.array_equal(a[: int(0.79 * SR)], b[: int(0.79 * SR)])
        rep.check(f"{iid}[{k}] {label} choke: untouched until the hand lands", same, same)
    a = jz.render([N(49, 0.2, 0.2, 112, "hit"), N(57, 1.2, 0.3, 112, "hit")], seed=6)
    b = jz.render([N(49, 0.2, 0.2, 112, "hit"), N(57, 1.2, 0.3, 112, "choke")], seed=6)
    d = level_at(b, 1.85, 2.05) - level_at(a, 1.85, 2.05)
    rep.check(f"{iid}: choking the crash with the chain damps the crash stroke too: one cymbal (dB re ringing)", round(d, 1), d <= -35.0, "<= -35 dB")
    a = jz.render([N(49, 0.2, 0.2, 112, "hit"), N(51, 0.4, 0.3, 100, "hit")], seed=6)
    b = jz.render([N(49, 0.2, 0.2, 112, "hit"), N(51, 0.4, 0.3, 100, "choke")], seed=6)
    d = level_at(b, 1.6, 2.0) - level_at(a, 1.6, 2.0)
    rep.check(f"{iid}: choking the ride leaves the crash ringing (dB)", round(d, 1), d >= -3.0, ">= -3 dB")

    # ---------------------------------------------------------------- the recorded rolls
    roll_cal = {}
    for k, label in ((38, "snare"), (73, "snare, wires off")):
        key = jz.KEYS[k]
        p = pool(key.roll)
        wander = []
        for i in range(len(p.entries)):               # what the recordings do themselves, from 0.5 s to the end of the loop
            t, lk = loudness_curve(np.asarray(p.audio(i)[int(0.5 * SR): p.entries[i]["loop"][1]], dtype=np.float64), 0.4, 0.05)
            wander.append(float(lk[4:-4].max() - lk[4:-4].min()))
        Ls = []
        for v in (24, 48, 72, 96, 120, 127):
            dd, ww, tt, med = [], [], [], []
            for s in (1, 2):
                y = jz.render([N(k, 0.0, 5.0, v, "roll")], seed=s)
                t, lk = loudness_curve(y[: int(5 * SR)], 0.4, 0.05)
                mid = lk[(t > 0.6) & (t < 4.6)]
                med.append(float(np.median(mid)))
                tt.append(med[-1] - float(jz.roll_levels(key, np.array([float(v)]))[1][0]))
                dd.append(med[-1] - lufs_hit(jz, k, v))
                ww.append(float(mid.max() - mid.min()))
            Ls.append(float(np.mean(med)))
            if v in (48, 96, 120):
                rep.check(f"{iid}[{k}] roll v{v}: steady level on its target (dB)", round(float(np.mean(tt)), 2), abs(np.mean(tt)) <= 2.0, "+-2 dB")
                rep.check(f"{iid}[{k}] roll v{v}: evenness (momentary loudness, max - min, dB)", round(float(np.mean(ww)), 2), np.mean(ww) <= max(wander) + 0.5,
                          f"<= the recordings' own {max(wander):.1f} + 0.5 dB")
                rep.info(f"{iid}[{k}] roll v{v}: level re a single stroke of the same velocity (dB)", round(float(np.mean(dd)), 2),
                         "as recorded: a closed roll is softer than a stroke as hard")
        steps = [b - a for a, b in zip(Ls, Ls[1:])]
        rep.check(f"{iid}[{k}] roll: louder with velocity (smallest step, dB)", round(min(steps), 2), min(steps) > 0.0, "> 0", f"v24 {Ls[0]:.1f} .. v127 {Ls[-1]:.1f} LUFS")
        tables[iid][f"{k} roll"] = {"name": f"{key.name}: roll, steady level (median momentary loudness)",
                                    "lufs": {str(v): round(x, 2) for v, x in zip((24, 48, 72, 96, 120, 127), Ls)}}
        lines = []
        for v in (56, 124):
            y = jz.render([N(k, 0.0, 5.0, v, "roll")], seed=1)
            hp = signal.sosfilt(signal.butter(4, 1500, "high", fs=SR, output="sos"), mono(y))[SR: 4 * SR]
            env = np.sqrt((hp[: len(hp) // 48 * 48].reshape(-1, 48) ** 2).mean(axis=1))
            E = np.abs(np.fft.rfft((env - env.mean()) * np.hanning(len(env)), 1 << 16))
            f = np.fft.rfftfreq(1 << 16, 0.001)
            band = (f >= 5) & (f <= 60)
            lines.append(float(f[band][np.argmax(E[band])]))
        rep.info(f"{iid}[{k}] roll: strongest pulse of the envelope at velocity 56 / 124 (Hz)", f"{lines[0]:.1f} / {lines[1]:.1f}",
                 "the drummer's hands, as recorded")
        D = 4.0
        y = jz.render([N(k, 0.0, D, 120, "roll", expr=[[0.0, 0.14], [D, 1.0]])], seed=7)
        changes = jz.last_rolls[0]
        t, lk = loudness_curve(y, 0.4, 0.05)
        seg = lk[(t > 0.4) & (t < D - 0.1)]
        rise, dip = float(seg[-5:].mean() - seg[:5].mean()), float(np.max(np.maximum.accumulate(seg) - seg))
        rep.check(f"{iid}[{k}] crescendo roll: rise (dB)", round(rise, 1), rise >= 12.0, ">= 12 dB")
        rep.check(f"{iid}[{k}] crescendo roll: no dip (dB under the running maximum)", round(dip, 2), dip <= 3.0, "<= 3 dB")
        rep.check(f"{iid}[{k}] crescendo roll: recorded dynamics it moves through", len({c[1] for c in changes}), len({c[1] for c in changes}) >= 3, ">= 3 of 5",
                  f"changes at {[round(c[0] / SR, 2) for c in changes[1:]]} s")
        for v in (40, 127):
            y = jz.render([N(k, 0.2, 1.7, v, "roll")], seed=9)
            end = 20 * np.log10(np.abs(y[-int(0.05 * SR):]).max() + 1e-12)
            rep.check(f"{iid}[{k}] roll v{v}: tail ends silent (dBFS)", round(float(end), 1), end < -70, "< -70")
        y = jz.render([N(k, 0.0, 30.0, 84, "roll")], seed=3)          # longer than any recording's loop: it goes round
        t, lk = loudness_curve(y[: int(30 * SR)], 0.4, 0.05)
        mid = lk[(t > 0.6) & (t < 29.6)]
        rep.check(f"{iid}[{k}] roll 30 s (longer than the recording): evenness (dB)", round(float(mid.max() - mid.min()), 2), mid.max() - mid.min() <= max(wander) + 0.5,
                  f"<= the recordings' own {max(wander):.1f} + 0.5 dB")
        cl = find_clicks(y[int(0.3 * SR): int(29.7 * SR)], threshold_db=18.0)
        rep.check(f"{iid}[{k}] roll 30 s: isolated spikes where it is joined", len(cl), len(cl) == 0, "0")
        roll_cal[str(k)] = {"recorded_lufs": [round(float(x), 2) for x in p.lufs], "recorded_wander_db": [round(x, 1) for x in wander],
                            "loops_s": [[round(v_ / SR, 2) for v_ in e["loop"]] for e in p.entries], "pulse_hz_v56_v124": [round(x, 1) for x in lines],
                            "crescendo_rise_db": round(rise, 1), "crescendo_dip_db": round(dip, 2)}
    y = jz.render(pat.snare_roll(0.0, 3.0), seed=8)
    t, lk = loudness_curve(y, 0.1, 0.01)
    sag = float(lk[(t > 2.4) & (t < 2.95)].max() - lk[(t > 2.75) & (t < 2.95)].min())
    rep.check(f"{iid}[38] roll into a rimshot: no gap before the hit (dB sag in the last 250 ms)", round(sag, 2), sag <= 6.0, "<= 6 dB")
    y2 = jz.render(pat.snare_roll(0.0, 3.0)[:1], seed=8)
    on = onset_ms(y[: len(y2)] - y2[: len(y)], 3.0, look=0.02)
    rep.check(f"{iid}: the strokes after the roll on their event (ms; roll subtracted)", round(on, 3), abs(on) <= 0.5, "|t| <= 0.5 ms")
    b_ = 60.0 / 132.0
    y = jz.render([N(38, 0.5, 0.96 * b_, 92, "roll", expr=[[0.0, 0.4], [0.96 * b_, 1.0]]), N(38, 0.5 + b_, 0.1, 98, "hit")], seed=2)
    swell = level_at(y, 0.5 + 0.96 * b_ - 0.15, 0.5 + 0.96 * b_) - level_at(y, 0.5, 0.65)
    rep.check(f"{iid}[38] press roll, one beat at 132 BPM, into a stroke: it swells (its last 150 ms re its first, dB)", round(swell, 1), swell >= 6.0, ">= 6 dB")
    y = jz.render([N(68, 0.2, 0.2, 100, "hit")], seed=1)
    e = level_ms(y)[200:]
    rep.info(f"{iid}[68] buzz stroke: how long the stick buzzes (ms until the level stays 20 dB under its loudest)",
             int(len(e) - np.argmax(e[::-1] > e.max() - 20.0)), "a recording of one pressed stroke")

    # ---------------------------------------------------------------- where the kit sits
    lean = {k: float(np.mean([stereo_lean(jz.render([N(k, 0.2, 0.2, v, "hit")], seed=1)) for v in (70, 110)])) for k in uniq}
    rep.check(f"{iid} kick centred (right - left, dB)", round(lean[36], 2), abs(lean[36]) <= 0.5, "|d| <= 0.5")
    rep.check(f"{iid} snare centred (right - left, dB)", round(lean[38], 2), abs(lean[38]) <= 1.0, "|d| <= 1")
    hat = min(lean[42], lean[46], lean[44])
    rep.check(f"{iid} hi-hat to the right (closed, open, pedal; smallest lean, dB)", round(hat, 2), hat >= 1.0, ">= +1.0")
    rep.check(f"{iid} ride to the left, flat ride to the right (dB)", f"{lean[51]:+.1f} / {lean[65]:+.1f}", lean[51] <= -1.5 and lean[65] >= 1.0, "<= -1.5 / >= +1.0")
    rep.check(f"{iid} floor tom left of the rack tom (dB)", f"{lean[41]:+.1f} / {lean[48]:+.1f}", lean[41] < lean[48] - 1.0 and lean[41] < 0.0,
              "at least 1 dB further left, and left of centre")
    rep.info(f"{iid} the widest lean of any key (dB)", f"{max(lean.values(), key=abs):+.1f}", "the picture is the overheads' and the room's: nothing hard left or right")
    ev = pat.jazz_swing(bars=1) + pat.jazz_fill(t0=2.5)
    a = jz.render(ev, seed=2)
    b = INSTRUMENTS[iid](perspective="drummer").render(ev, seed=2)
    rep.check(f"{iid} perspective='drummer' is the same performance with the channels swapped", bool(np.array_equal(a[:, ::-1], b)), bool(np.array_equal(a[:, ::-1], b)))

    # ---------------------------------------------------------------- grooves
    G = {"swing with ride, hi-hat foot and comping snare": pat.jazz_swing(), "bossa with cross-stick": pat.jazz_bossa(), "triplet fill round the toms": pat.jazz_fill(t0=0.3),
         "press rolls": pat.jazz_press_rolls(), "crescendo roll": pat.snare_roll(0.0, 6.0)}
    for name, ev in G.items():
        a = jz.render(ev, seed=11)
        gr, share = jz.last_gain_reduction_db, jz.last_limited_share
        b = jz.render(ev, seed=11)
        c = jz.render(ev, seed=12)
        rep.check(f"{iid} {name}: same seed, same samples", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
        rep.check(f"{iid} {name}: another seed differs", not np.array_equal(a, c), not np.array_equal(a, c))
        pk, tp = peak_db(a), true_peak_db(a)
        rep.check(f"{iid} {name}: peak", round(pk, 2), pk < -1.0, "< -1 dBFS")
        rep.check(f"{iid} {name}: true peak", round(tp, 2), tp < -0.5, "< -0.5 dBTP")
        dc = float(np.max(np.abs(dc_offset(a))))
        rep.check(f"{iid} {name}: DC", dc, dc < 1e-3, "< 1e-3")
        excl = [(e.start - (0.06 if e.pitch == FLAM else 0.002), e.start + (e.duration + 0.15 if e.articulation == "roll" else 0.06)) for e in ev]
        excl += [(e.start, e.start + 0.3) for e in ev if e.pitch == 68]                    # a buzz stroke is many small strokes
        cl = [x for x in find_clicks(a) if not any(x0 <= x[0] <= x1 for x0, x1 in excl)]
        rep.check(f"{iid} {name}: clicks outside strokes", len(cl), len(cl) == 0, "0", str(cl[:3]))
        end = 20 * np.log10(np.abs(a[-int(0.05 * SR):]).max() + 1e-12)
        rep.check(f"{iid} {name}: ends silent (dBFS)", round(float(end), 1), end < -70.0, "< -70")
        groove_stats[f"{iid}: {name}"] = {"events": len(ev), "seconds": round(len(a) / SR, 2), "lufs_m_max": round(lufs_momentary_max(a), 2),
                                          "peak_dbfs": round(pk, 2), "bus_limiter_db": round(gr, 2), "bus_limiter_share": round(share, 5)}
        rep.info(f"{iid} {name}: bus limiter deepest reduction (dB) / share of samples", f"{gr:.2f} / {100 * share:.3f} %")
    ev = [N(k, 0.2, 0.3, 127, "hit") for k in (36, 38, 49, 46, 41, 48, 51, 40)]
    y = jz.render(ev, seed=13)
    pk, tp = peak_db(y), true_peak_db(y)
    rep.check(f"{iid} eight strokes at once at velocity 127: peak", round(pk, 2), pk < -1.0, "< -1 dBFS", f"bus limiter {jz.last_gain_reduction_db:.1f} dB")
    rep.check(f"{iid} eight strokes at once at velocity 127: true peak", round(tp, 2), tp < -0.5, "< -0.5 dBTP")

    # ---------------------------------------------------------------- what goes into calibration.json
    keys = {}
    for k in sorted(jz.KEYS):
        key = jz.KEYS[k]
        p = pool(key.stroke)
        off = jz.offset_db(key)
        keys[str(k)] = {"name": key.name, "stroke": key.stroke, "articulations": list(key.arts), "takes": len(p.entries),
                        "recorded_dynamics": len(jprep.prepared(key.stroke).layers), "recorded_span_db": round(float(p.lufs[-1] - p.lufs[0]), 1),
                        "level_v96_lufs": round(REF_LUFS + off, 2), "offset_db": round(off, 2), "drum": key.drum,
                        "natural_offset_db": round(float(p.top - pool(jz.ANCHOR).top), 2),
                        "crest_loudest_take_db": round(float(p.peak[-1] - p.lufs[-1]), 1),
                        "limiting_db": {f"v{v}": round(limiting_db(jz, k, v)[0], 1) for v in (96, 112, 127)},
                        "right_minus_left_db": round(lean[first[key.stroke]], 2)}
    strokes_ = {}
    for name in jprep.STROKES:
        pr = jprep.prepared(name)
        strokes_[name] = {"layers": len(pr.layers), "takes": len(pr.entries), "seconds": round(sum(e["n"] for e in pr.entries) / SR, 1),
                          "lufs_softest_loudest_take": [round(min(e["lufs"] for e in pr.entries), 1), round(max(e["lufs"] for e in pr.entries), 1)],
                          "peak_loudest_dbfs": round(max(e["peak"] for e in pr.entries), 1)}
    size = sum(p_.stat().st_size for p_ in jprep.cache_folder().iterdir())
    rep.info(f"{iid} prepared strokes / takes / cache size (MB)", f"{len(strokes_)} / {sum(s['takes'] for s in strokes_.values())} / {size / 1e6:.0f}",
             f"music/.cache/drumkit/jazz_{jprep.fingerprint()}")
    return {"keys": keys, "strokes": strokes_,
            "kit": {"prep_fingerprint": jprep.fingerprint(), "kit_level_db": jz.KIT_DB,
                    "microphones_db": {"overheads": jprep.G_OH_DB, "room": jprep.G_ROOM_DB, "close": jprep.G_CLOSE_DB},
                    "close_inverted": jprep.CLOSE_SIGN < 0, "room_highpass_hz_cymbals": jprep.RUMBLE_HZ,
                    "worst_cancellation_db": round(worst_cancel[0], 1), "worst_cancellation_at": worst_cancel[1],
                    "close_microphone_polarity": body, "rolls": roll_cal}}


JZ = jazz_section()

# ====================================================================================== 13. bookkeeping
cal_keys = {}
for iid, inst in kits.items():
    cal_keys[iid] = {}
    for k in sorted(inst.KEYS):
        key = inst.KEYS[k]
        p = pool(key.stroke)
        off = inst.offset_db(key)
        cal_keys[iid][str(k)] = {"name": key.name, "stroke": key.stroke, "articulations": list(key.arts), "takes": len(p.entries),
                                 "recorded_span_db": round(float(p.lufs[-1] - p.lufs[0]), 1),
                                 "level_v96_lufs": round(REF_LUFS + off, 2), "offset_db": round(off, 2), "drum": key.drum,
                                 "trim_db": key.trim,
                                 "natural_offset_db": round(float(p.top - pool(inst.ANCHOR).top), 2),
                                 "crest_loudest_take_db": round(float(p.peak[-1] - p.lufs[-1]), 1),
                                 "limiting_db": {f"v{v}": round(limiting_db(inst, k, v)[0], 1) for v in (96, 112, 127)},
                                 "right_minus_left_db": calib_lean[iid].get(str(k), calib_lean["drumkit"].get(str(k)))}
strokes = {}
for name in prep.STROKES:
    pr = prep.prepared(name)
    strokes[name] = {"layers": len(pr.layers), "takes": len(pr.entries), "seconds": round(sum(e["n"] for e in pr.entries) / SR, 1),
                     "lufs_by_layer": [round(pr.level[L], 1) for L in pr.layers],
                     "lufs_softest_loudest_take": [round(min(e["lufs"] for e in pr.entries), 1), round(max(e["lufs"] for e in pr.entries), 1)],
                     "peak_loudest_dbfs": round(max(e["peak"] for e in pr.entries), 1)}
cache = prep.cache_dir("drumkit", prep.fingerprint())
size = sum(p.stat().st_size for p in cache.iterdir())
rep.info("prepared strokes / takes / cache size (MB)", f"{len(strokes)} / {sum(s['takes'] for s in strokes.values())} / {size / 1e6:.0f}",
         f"music/.cache/drumkit/{prep.fingerprint()}")
cal_keys["drumkit_jazz"] = JZ["keys"]
rep.check("the two preparations keep the same pre-roll (samples)", f"{prep.PRE} / {jprep.PRE}", prep.PRE == jprep.PRE, "equal")
(HERE / "calibration.json").write_text(json.dumps({
    "note": "measured by test_drumkit.py: the level of every key (velocity 96 target; offsets are what the recordings say about a "
            "stroke relative to the kit's snare), the headroom limiting, the stereo lean, the velocity-to-loudness tables (momentary-max "
            "LUFS, mean of 3 seeds) and the prepared strokes",
    "reference_lufs": REF_LUFS, "ceiling_dbfs": CEIL_DB, "prep_fingerprint": prep.fingerprint(),
    "keys": cal_keys, "velocity_lufs": tables, "grooves": groove_stats, "strokes": strokes,
    "drumkit_jazz": JZ["kit"], "jazz_strokes": JZ["strokes"]}, indent=1), encoding="utf-8", newline="\n")
dt = time.time() - T0
rep.check("test run time (s)", round(dt, 1), dt < 180.0, "< 180 s")
rep.finish(HERE / "test_results.json")
