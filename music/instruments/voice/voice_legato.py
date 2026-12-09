"""The legato voice: Karoryfer's legato vocal (CC0), one low man's voice on "a" with RECORDED slurs.

Every slur between two of its 21 notes within an octave was sung and recorded (the singer holds the old note,
glides, and arrives on the new one). A slurred note here is that recording, not a crossfade:
  * the old note's sound is crossfaded (60 ms) into the beginning of the transition take, which is still on the
    old note; the take is first moved by less than a period so that the two waveforms lie on each other,
  * the take glides (its middle is put 30 ms after the new note's start: offline, the glide can sit on the beat,
    where a live sampler is late by the 0.1 to 0.25 s the singer held the old note),
  * once it has arrived, it is crossfaded (100 ms, again in phase) into the new note's long sustain.
What the measurement showed and what is done about it (legato_takes.json, voice_legato_cal.py):
  * everything sounds an octave under its file name; held notes are up to 59 cents flat and wander by 14 to 79
    cents within a note: each sustain is read against its own slow pitch curve (0.4 s average), which puts it
    on its semitone and takes the wander out, and leaves what is faster (jitter, the little vibrato there is);
  * each transition starts and arrives off pitch by its own amounts (-62 to +85 and -58 to +38 cents): it is read
    so that its start is exactly the old note and its end exactly the new one, the correction following the glide;
  * the short notes are up to a semitone and a half off and bend: each one is filed under the semitone it is
    nearest to and read against its own pitch curve.
One recorded dynamic: soft and loud are gain and a tilt (said in the README; the VocalSet voices have layers).
"""
from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf
from numba import njit

from core import SR
from core.events import NoteEvent
from core.paths import cache_dir, library
from voice_dsp import best_lag, highpass, kweight, raised, shelf_split, varispeed
from voice_track import track, track_near

HERE = Path(__file__).resolve().parent
SRC_SR = 44100
K_REF = -22.32
LOW, HIGH = 38, 58                 # D2 .. Bb3: the two notes below are vocal fry (41 % and 71 % of them voiced)
XF_IN = 0.060                      # s: old note -> transition take
XF_OUT = 0.100                     # s: transition take -> the new note's sustain
GLIDE_AT = 0.030                   # s after the new note's start: the middle of the glide
SUS_FROM = 1.0                     # s into a sustain where a slurred note joins it (past its onset)
SHELF_HZ = 1500.0


@lru_cache(maxsize=1)
def cal() -> dict:
    return json.loads((HERE / "legato_takes.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def code_key() -> str:
    h = hashlib.sha1()
    for name in ("voice_legato.py", "voice_dsp.py", "voice_track.py"):
        h.update((HERE / name).read_bytes().replace(b"\r\n", b"\n"))
    return "leg" + h.hexdigest()[:12]


def root() -> Path:
    return next(library("legato_vocal").glob("legato_vocal_tutorial*")) / "Samples"


def hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def k2(x: np.ndarray) -> float:
    """K-weighted level of a stereo signal, per channel mean (dB): -22.32 reads -20 LUFS."""
    return float(10 * np.log10(np.mean(kweight(x[:, 0]) ** 2 + kweight(x[:, 1]) ** 2) / 2 + 1e-20))


@njit(cache=True)
def _warp(curve, r0, hop_in, n_in):
    """Read positions (input samples) for output samples: speed r0 * 2^(curve(t_in) / 12), curve in semitones on
    a grid of hop_in input samples."""
    est = int(n_in / r0 * 1.2) + 16
    pos = np.empty(est)
    p = 0.0
    k = 0
    nc = len(curve)
    while p < n_in - 1 and k < est:
        pos[k] = p
        g = p / hop_in
        i = int(g)
        if i >= nc - 1:
            c = curve[nc - 1]
        else:
            c = curve[i] + (curve[i + 1] - curve[i]) * (g - i)
        p += r0 * 2.0 ** (c / 12.0)
        k += 1
    return pos[:k]


def _read(rel: str) -> np.ndarray:
    x, sr = sf.read(str(root() / rel), dtype="float64", always_2d=True)
    assert sr == SRC_SR
    return x if x.shape[1] == 2 else np.repeat(x, 2, axis=1)


def _fill(c: np.ndarray, ok: np.ndarray) -> np.ndarray:
    idx = np.nonzero(ok)[0]
    return np.interp(np.arange(len(c)), idx, c[idx]) if len(idx) else np.zeros(len(c))


def _smooth(c: np.ndarray, frames: int) -> np.ndarray:
    w = np.hanning(frames + 2)[1:-1]
    return np.convolve(np.pad(c, frames, mode="edge"), w / w.sum(), mode="same")[frames:-frames]


def _vari2(x: np.ndarray, pos: np.ndarray) -> np.ndarray:
    return np.stack([varispeed(x[:, 0], pos), varispeed(x[:, 1], pos)], axis=1)


# ------------------------------------------------------------------------------------------ prepared audio
def _cached(name: str, row: dict, build):
    key = hashlib.sha1(json.dumps(row, sort_keys=True).encode()).hexdigest()[:10]
    path = cache_dir("voice", code_key()) / f"{name}.{key}.npz"
    if path.exists():
        try:
            with np.load(path) as z:
                return {k: z[k] for k in z.files}
        except Exception:
            pass
    d = build()
    tmp = path.with_suffix(f".{os.getpid()}.tmp.npz")
    np.savez(tmp, **d)
    try:
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
    return d


def _build_sustain(row: dict) -> dict:
    key = row["name_midi"] - 12
    x = _read(row["file"])
    x = np.stack([highpass(x[:, 0], 0.6 * hz(key), SRC_SR), highpass(x[:, 1], 0.6 * hz(key), SRC_SR)], axis=1)
    m = x.mean(axis=1)
    hop = 0.005
    f, ap, rms, t = track_near(m, SRC_SR, hz(key), 3.5, hop)
    ok = (ap < 0.35) & (rms > rms.max() * 10 ** (-26 / 20))
    c = _fill(12 * np.log2(np.maximum(f, 1e-6) / hz(key)), ok)             # semitones from the note
    slow = _smooth(c, 80)                                                  # 0.4 s
    # the curve on a grid from input time 0 (the tracker's first frame is at t[0])
    grid = np.interp(np.arange(0, len(m) / SRC_SR, hop), t, slow)
    pos = _warp(-grid, SRC_SR / SR, hop * SRC_SR, len(m))
    # a second pass: what a 0.25 s average still shows on the result (the sag after the onset, mostly) comes out
    y1 = varispeed(m, pos)
    f, ap, rms, t1 = track_near(y1, SR, hz(key), 2.5, hop)
    ok = (ap < 0.35) & (rms > rms.max() * 10 ** (-26 / 20))
    c1 = _smooth(_fill(12 * np.log2(np.maximum(f, 1e-6) / hz(key)), ok), 50)
    t_in = np.interp(t1 * SR, np.arange(len(pos)), pos) / SRC_SR          # where in the file each frame came from
    grid2 = grid + np.interp(np.arange(0, len(m) / SRC_SR, hop), t_in, c1)
    pos = _warp(-grid2, SRC_SR / SR, hop * SRC_SR, len(m))
    y = _vari2(x, pos)
    k = int(0.005 * SR)
    y[:k] *= raised(k, True)[:, None]
    ym = y.mean(axis=1)
    # loop: from about 1.3 s to about 0.5 s before the end, the two points at the same level, then in phase
    n = len(y)
    per = int(round(SR / hz(key)))
    xf = int(0.040 * SR)
    win = int(0.050 * SR)
    cs = np.concatenate([[0.0], np.cumsum(ym ** 2)])

    def lvl(i):
        return 10 * np.log10((cs[i] - cs[i - win]) / win + 1e-20)
    cand_s = np.arange(int(1.0 * SR), int(1.6 * SR), per)
    cand_e = np.arange(n - int(0.9 * SR), n - int(0.3 * SR), per)
    ls_, le_ = np.meshgrid(lvl(cand_s), lvl(cand_e), indexing="ij")
    diff = np.abs(ls_ - le_)
    # among the twenty pairs nearest in level (within 0.5 dB if there are that many): the one whose waveforms
    # lie best on each other
    order = np.argsort(diff, axis=None)[:20]
    best = None
    for o in order:
        i, j = np.unravel_index(int(o), diff.shape)
        if best is not None and diff[i, j] > 0.5:
            break
        a, b = int(cand_s[i]), int(cand_e[j])
        lag, corr = best_lag(ym[a - xf:a], ym[b - xf - per:b + per], per)
        if best is None or corr > best[2]:
            best = (a, b + lag, corr)
    ls, le, corr = best
    # what the loop's end is louder than its start comes out as a ramp over the loop
    step_db = float(np.clip(lvl(le) - lvl(ls), -4.0, 4.0))
    body = y[ls:le] * (10 ** (-step_db * np.arange(le - ls) / (le - ls) / 20))[:, None]
    w = raised(xf, True)[:, None]
    body[-xf:] = body[-xf:] * (1 - w) + y[ls - xf:ls] * w
    # one loudness for every note: its mean level, or its loudest 400 ms less 1.5 dB if those are louder
    k_mean = k2(y[int(0.3 * SR):le])
    kw = (kweight(y[:le, 0]) ** 2 + kweight(y[:le, 1]) ** 2) / 2
    win4 = int(0.4 * SR)
    c4 = np.concatenate([[0.0], np.cumsum(kw)])
    k_max = float(10 * np.log10(np.max(c4[win4::2400] - c4[:-win4:2400]) / win4 + 1e-20))
    g = 10 ** ((K_REF - max(k_mean, k_max - 1.5)) / 20)
    # what is left of the pitch error after the reading (for the test and the README)
    f2, ap2, rms2, t2 = track_near(ym[: le], SR, hz(key), 2.0, hop)
    ok2 = (ap2 < 0.35) & (t2 > 0.15)
    c2 = 1200 * np.log2(f2[ok2] / hz(key))
    return {"pre": (y[:ls] * g).astype(np.float32), "body": (body * g).astype(np.float32),
            "resid_cents": np.float64(np.mean(c2)), "resid_sd": np.float64(np.std(c2)), "loop_corr": np.float64(corr),
            "loop_step_db": np.float64(lvl(le) - lvl(ls))}


def _build_short(row: dict) -> dict:
    """A short note is read against its own pitch curve (25 ms average), twice: a short sung "ha" bends by tens of
    cents between its beginning, its middle and its end, and where it is "on pitch" then depends on who measures
    what. Afterwards it stands on its semitone from its first voiced frame to its last."""
    key = row["midi"]
    x = _read(row["file"])
    x = np.stack([highpass(x[:, 0], 0.6 * hz(key), SRC_SR), highpass(x[:, 1], 0.6 * hz(key), SRC_SR)], axis=1)
    m = x.mean(axis=1)
    hop = 0.005
    grid_t = np.arange(0, len(m) / SRC_SR, hop)
    grid = np.zeros(len(grid_t))
    pos = _warp(-grid, SRC_SR / SR, hop * SRC_SR, len(m))
    resid = 0.0
    for _ in range(2):
        y1 = varispeed(m, pos)
        f, ap, rms, t1 = track_near(y1, SR, hz(key), 3.5, hop)
        ok = (ap < 0.35) & (rms > rms.max() * 10 ** (-30 / 20))
        if ok.sum() < 5:
            break
        c = _smooth(_fill(12 * np.log2(np.maximum(f, 1e-6) / hz(key)), ok), 5)
        t_in = np.interp(t1 * SR, np.arange(len(pos)), pos) / SRC_SR
        grid = grid + np.interp(grid_t, t_in, c)
        pos = _warp(-grid, SRC_SR / SR, hop * SRC_SR, len(m))
    y = _vari2(x, pos)
    f, ap, rms, t1 = track_near(y.mean(axis=1), SR, hz(key), 3.5, hop)
    ok = (ap < 0.35) & (rms > rms.max() * 10 ** (-30 / 20))
    if ok.sum() >= 5:
        resid = float(np.mean(1200 * np.log2(f[ok] / hz(key))))
    a, b = (int(t1[ok][0] * SR), int(t1[ok][-1] * SR)) if ok.sum() >= 5 else (0, len(y))
    g = 10 ** ((K_REF - k2(y[a:b])) / 20)
    k = int(0.004 * SR)
    y[:k] *= raised(k, True)[:, None]
    y[-k:] *= raised(k, False)[:, None]
    return {"audio": (y * g).astype(np.float32), "from": np.float64(a / SR), "to": np.float64(b / SR),
            "resid_cents": np.float64(resid)}


def _build_transition(row: dict) -> dict:
    A, B = row["from"], row["to"]
    x = _read(row["file"])
    fl = 0.6 * hz(min(A, B))
    x = np.stack([highpass(x[:, 0], fl, SRC_SR), highpass(x[:, 1], fl, SRC_SR)], axis=1)
    m = x.mean(axis=1)
    hop = 0.005
    f, ap, rms, t = track(m, SRC_SR, 45.0, 520.0, hop=hop)
    ok = (ap < 0.35) & (rms > rms.max() * 0.05) & (f > 0)
    mm = _fill(69 + 12 * np.log2(np.maximum(f, 1.0) / 440.0), ok)
    # single frames far off the two notes are the tracker's slips
    lo, hi = min(A, B) - 2.0, max(A, B) + 2.0
    mm = _fill(mm, (mm > lo) & (mm < hi))
    sm = _smooth(mm, 6)                                                    # 30 ms
    src, dst = A + row["src_cents"] / 100.0, B + row["dst_cents"] / 100.0
    s = np.clip((sm - src) / (dst - src), 0.0, 1.0)
    i_mid = int(np.argmax(s >= 0.5))
    s[: max(0, i_mid - 40)] = 0.0                                          # 0.2 s before the middle: the old note
    s[i_mid + 24:] = 1.0                                                   # 0.12 s after it: arrived
    s = _smooth(s, 6)
    corr = (A - src) + ((B - dst) - (A - src)) * s                         # semitones to add
    # wander on the two plateaus (as on the sustains): what a 0.15 s average shows beside the two targets (the
    # singer often lands 20 to 30 cents off and settles over a quarter of a second: a fast line would be out of tune)
    target = src + (dst - src) * s
    wander = _smooth(sm - target, 30)
    corr = corr - wander
    grid = np.interp(np.arange(0, len(m) / SRC_SR, hop), t, corr)
    pos = _warp(grid, SRC_SR / SR, hop * SRC_SR, len(m))
    y = _vari2(x, pos)
    t_in = pos / SRC_SR
    sg = np.interp(t_in, t, s)

    def t_out(share: float) -> float:
        return float(np.argmax(sg >= share)) / SR
    t10, tm, t90 = t_out(0.1), t_out(0.5), t_out(0.9)
    # the sustains' level all the way: the singer is 3 to 6 dB louder on the higher of the two notes, and a
    # line of slurs would pump. The gain is the take's own level over 50 ms, averaged over 150 ms: it follows
    # the change from one note to the other and leaves a dip that is shorter than that (the glide's own) in.
    kw = (kweight(y[:, 0]) ** 2 + kweight(y[:, 1]) ** 2) / 2
    w50 = int(0.050 * SR)
    cs = np.concatenate([[0.0], np.cumsum(kw)])
    ii = np.arange(len(y))
    a_, b_ = np.maximum(ii - w50 // 2, 0), np.minimum(ii + w50 // 2, len(y))
    env = 10 * np.log10((cs[b_] - cs[a_]) / (b_ - a_) + 1e-20)
    hopg = 240
    eg = env[::hopg]
    slow = _smooth(eg, 30)                                                 # 150 ms
    gain = np.clip(K_REF - np.interp(ii, ii[::hopg], slow), -15.0, 15.0)
    ga, gb = float(gain[int(0.03 * SR)]), float(gain[-int(0.2 * SR)])
    y = y * (10 ** (gain / 20))[:, None]
    k = int(0.003 * SR)
    y[:k] *= raised(k, True)[:, None]
    y[-k:] *= raised(k, False)[:, None]
    return {"audio": y.astype(np.float32), "t10": np.float64(t10), "t_mid": np.float64(tm), "t90": np.float64(t90),
            "gain_a": np.float64(ga), "gain_b": np.float64(gb)}


_MEM: dict = {}


def sustain(key: int) -> dict:
    if ("s", key) not in _MEM:
        row = next(r for r in cal()["sustains"] if r["name_midi"] - 12 == key)
        _MEM[("s", key)] = _cached(f"sus{key}", row, lambda: _build_sustain(row))
    return _MEM[("s", key)]


def shorts(key: int) -> list[dict]:
    """The short takes nearest to this semitone (the singer's own aim was up to a semitone and a half off)."""
    rows = cal()["shorts"]
    d = min(abs(r["midi"] - key) for r in rows)
    out = []
    for r in sorted((r for r in rows if abs(r["midi"] - key) == d), key=lambda r: r["file"]):
        if ("h", r["file"]) not in _MEM:
            _MEM[("h", r["file"])] = dict(_cached("short_" + Path(r["file"]).stem, r, lambda r=r: _build_short(r)), midi=r["midi"])
        out.append(_MEM[("h", r["file"])])
    return out


@lru_cache(maxsize=1)
def pairs() -> dict:
    return {(r["from"], r["to"]): r for r in cal()["transitions"]
            if r["ok"] and LOW <= r["from"] <= HIGH and LOW <= r["to"] <= HIGH}


def transition(a: int, b: int) -> dict | None:
    row = pairs().get((a, b))
    if row is None:
        return None
    if ("t", a, b) not in _MEM:
        _MEM[("t", a, b)] = _cached(f"tr{a}_{b}", row, lambda: _build_transition(row))
    return _MEM[("t", a, b)]


def stream(s: dict, start: int, n: int) -> np.ndarray:
    """n stereo samples of a sustain from sample `start`: the recording, then its loop."""
    pre, body = s["pre"], s["body"]
    if start + n <= len(pre):
        return pre[start:start + n].astype(np.float64)
    if start >= len(pre):
        off = (start - len(pre)) % len(body)
        reps = int(np.ceil((off + n) / len(body)))
        return np.concatenate([body] * reps)[off:off + n].astype(np.float64)
    reps = int(np.ceil((start + n - len(pre)) / len(body)))
    return np.concatenate([pre[start:]] + [body] * reps)[:n].astype(np.float64)


def gain_db(d):
    v = np.maximum(np.asarray(d, dtype=float) * 127.0, 1.0)
    return np.where(v <= 96.0, 26.0 * np.log10(v / 96.0), 1.5 * (v - 96.0) / 31.0)


# ------------------------------------------------------------------------------------------ rendering
def render(notes: list[NoteEvent], n: int, rng: np.random.Generator, level_db: float = 0.0,
           report: list | None = None) -> np.ndarray:
    out = np.zeros((n, 2))
    notes = sorted(notes, key=lambda e: (e.start, e.pitch))
    rr = int(rng.integers(0, 1000))
    i = 0
    while i < len(notes):
        e = notes[i]
        if e.articulation == "staccato":
            takes = shorts(int(round(e.pitch)))
            tk = takes[(rr + i) % len(takes)]
            y = tk["audio"].astype(np.float64)
            semis = e.pitch - tk["midi"]
            if abs(semis) > 1e-6:
                y = _vari2(y, 2.0 ** (semis / 12.0) * np.arange(int((len(y) - 2) / 2.0 ** (semis / 12.0))))
            d = float(e.velocity) / 127.0
            G = 3.0 * float(np.clip((d * 127.0 - 80.0) / 45.0, -1.0, 1.0))
            y = y + (10 ** (G / 20.0) - 1.0) * np.stack([shelf_split(y[:, 0], SHELF_HZ), shelf_split(y[:, 1], SHELF_HZ)], axis=1)
            y = y * 10 ** ((float(gain_db(d)) + level_db) / 20.0)
            a = int(round((e.start - float(tk["from"]) + 0.01) * SR))       # its voiced part 10 ms after the start
            _add(out, y, a)
            if report is not None:
                report.append({"pitch": float(e.pitch), "start": float(e.start), "kind": "short", "shift": float(semis)})
            i += 1
            continue
        # a phrase: this note and every note slurred to it
        j = i
        while (j + 1 < len(notes) and (notes[j + 1].articulation == "legato" or notes[j + 1].params.get("legato"))
               and notes[j + 1].start - notes[j].end <= 0.040 + 1e-9 and notes[j + 1].start > notes[j].start + 0.03):
            j += 1
        _phrase(out, notes[i:j + 1], level_db, report)
        i = j + 1
    return out


def _add(out: np.ndarray, y: np.ndarray, a: int) -> None:
    if a < 0:
        y, a = y[-a:], 0
    m = min(len(y), len(out) - a)
    if m > 0:
        out[a:a + m] += y[:m]


def _phrase(out: np.ndarray, ph: list[NoteEvent], level_db: float, report: list | None) -> None:
    t0 = ph[0].start
    rel = 0.14
    total = int(round((ph[-1].end - t0 + rel) * SR)) + 8
    buf = np.zeros((total + int(0.5 * SR), 2))
    keys = [int(round(e.pitch)) for e in ph]
    # the first note: its sustain from the recorded onset
    end0 = (ph[1].start if len(ph) > 1 else ph[0].end + rel) - t0
    cur = stream(sustain(keys[0]), 0, int((end0 + 0.6) * SR))
    cur_at = 0                                                              # buffer index of cur[0]
    if report is not None:
        report.append({"pitch": float(ph[0].pitch), "start": float(ph[0].start), "kind": "sustain"})
    for k in range(1, len(ph)):
        e, A, B = ph[k], keys[k - 1], keys[k]
        tb = e.start - t0
        nxt = (ph[k + 1].start if k + 1 < len(ph) else e.end + rel) - t0
        need = int((nxt - tb + 0.8) * SR)
        tr = transition(A, B) if A != B else None
        sus = sustain(B)
        per = int(round(SR / hz(B)))
        if tr is not None:
            T = tr["audio"].astype(np.float64)
            tm, t10, t90 = float(tr["t_mid"]), float(tr["t10"]), float(tr["t90"])
            tau1 = max(0.02, t10 - 0.10)
            # a very short old note: the take may not begin before the old note has sounded for 50 ms
            earliest = (ph[k - 1].start - t0) + 0.05
            tau1 = max(tau1, tm - (tb + GLIDE_AT - earliest))
            tau1 = min(tau1, tm - 0.02)
            tau3 = min(t90 + 0.15, len(T) / SR - XF_OUT - 0.02)
            i3, nx = int(tau3 * SR), int(XF_OUT * SR)
            # the sustain joins in phase: its read offset moved by up to half a period
            base = int(SUS_FROM * SR)
            ref = stream(sus, base - per, nx + 2 * per).mean(axis=1)
            lag, _ = best_lag(T[i3:i3 + nx].mean(axis=1), ref, per)
            S = stream(sus, base + lag, need)
            w = ((np.arange(nx) + 0.5) / nx)[:, None]
            i1 = int(tau1 * SR)
            V = np.concatenate([T[i1:i3], T[i3:i3 + nx] * (1 - w) + S[:nx] * w, S[nx:]])
            v_at = int(round((tb + GLIDE_AT - tm + tau1) * SR))            # buffer index of V[0]
            nin = int(XF_IN * SR)
            h = int(np.ceil(0.5 * SR / hz(A)))
            # in phase with the old note: the take begins up to one period of the old note later
            a_seg = cur[v_at - cur_at:v_at - cur_at + nin]
            if len(a_seg) == nin and len(V) > nin + 2 * h + 8:
                lag2, _ = best_lag(a_seg.mean(axis=1), V[:nin + 2 * h].mean(axis=1), h)
                V = V[h + lag2:]
            w = ((np.arange(nin) + 0.5) / nin)[:, None]
            kind = "recorded"
        else:
            # no recording of this slur (more than an octave, or the same note again): the new note's sustain
            # arrives from the old one's side (up to two semitones, 80 ms), equal power
            nin = int(0.080 * SR)
            dp = float(np.clip(A - B, -2.0, 2.0))
            v_at = int(round((tb + GLIDE_AT) * SR)) - nin // 2
            a_seg = cur[v_at - cur_at:v_at - cur_at + nin]
            if A == B:
                # the same note again under a slur: its sustain from further in, in phase, no glide
                base = int(SUS_FROM * SR)
                lag = 0
                if len(a_seg) == nin:
                    lag, _ = best_lag(a_seg.mean(axis=1), stream(sus, base - per, nin + 2 * per).mean(axis=1), per)
                V = stream(sus, base + lag, need)
                w = ((np.arange(nin) + 0.5) / nin)[:, None]
                kind = "same note"
            else:
                semis = np.zeros(need)
                semis[:nin] = dp * (1.0 - raised(nin, True))
                pos = int(SUS_FROM * SR) + np.concatenate([[0.0], np.cumsum(2.0 ** (semis[:-1] / 12.0))])
                src = stream(sus, 0, int(pos[-1]) + 80)
                V = _vari2(src, pos)
                w = np.sin(0.5 * np.pi * (np.arange(nin) + 0.5) / nin)[:, None]
                kind = "crossfade"
        # the old sound up to the junction goes into the buffer, the junction is the crossfade
        upto = v_at - cur_at
        _add(buf, cur[:upto], cur_at)
        if len(a_seg) == nin:
            wa = np.cos(0.5 * np.pi * (np.arange(nin) + 0.5) / nin)[:, None] if kind == "crossfade" else (1 - w)
            V[:nin] = a_seg * wa + V[:nin] * w
        cur, cur_at = V, v_at
        if report is not None:
            report.append({"pitch": float(e.pitch), "start": float(e.start), "kind": kind, "from": A})
    last = int(round((ph[-1].end - t0) * SR))
    seg = cur[: last + int(rel * SR) - cur_at].copy()
    nr = int(rel * SR)
    seg[-nr:] *= raised(nr, False)[:, None]
    _add(buf, seg, cur_at)
    buf = buf[:total]
    # dynamics over the phrase: each note's own (velocity and expression), led into the next over 80 ms
    tt = np.arange(total) / SR
    d = np.zeros(total)
    for k, e in enumerate(ph):
        a = int(round((e.start - t0) * SR))
        b = total if k + 1 == len(ph) else int(round((ph[k + 1].start - t0) * SR))
        d[a:b] = e.dynamic_at(np.minimum(tt[a:b] - (e.start - t0), e.duration))
    if len(ph) > 1:
        kk = int(0.08 * SR)
        d = np.convolve(np.pad(d, kk, mode="edge"), np.ones(kk) / kk, mode="same")[kk:-kk]
    G = 3.0 * np.clip((d * 127.0 - 80.0) / 45.0, -1.0, 1.0)
    hp = np.stack([shelf_split(buf[:, 0], SHELF_HZ), shelf_split(buf[:, 1], SHELF_HZ)], axis=1)
    buf = buf + (10 ** (G / 20.0) - 1.0)[:, None] * hp
    buf *= (10 ** ((gain_db(d) + level_db) / 20.0))[:, None]
    _add(out, buf, int(round(t0 * SR)))
