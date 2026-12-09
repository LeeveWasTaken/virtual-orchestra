"""Tests of the streaming mixer (stream_dsp.py, stream_verify.py, stream_mix.py). Exit 0 when every check passes.

    python music/mix/test_stream_mix.py                  # everything below (about 1.5 minutes)
    python music/mix/test_stream_mix.py kernels verify   # only the groups named
    python music/mix/test_stream_mix.py bench --profile game [--minutes 32] [--tracks DIR]   # memory and speed

Groups (all but `bench` run on short synthetic tracks made here: no sample libraries needed):
  kernels    every state-carrying block against the whole-buffer function of mix_dsp.py / core.analysis
  verify     every verification accumulator against the whole-buffer measurement
  chunks     chunk sizes 4113, 2^18 and the whole buffer agree; 1 thread = many threads; run = run again
  reference  the mixer against a whole-buffer reference built from the frozen loop mixer's own functions
             (read_track, place_track, bus_process, master_gain_curve with periodic=False), both profiles
  units      a work of two units: one gain (classical), one set of thresholds and one normalisation (game)
  files      the FLAC files, dump.json and report.json as written; byte-identical from run to run; a piece folder
             with `mixer = "stream"` through mix_piece (what `vo mix` runs)
  bench      a synthetic long piece (30 tracks, 32 minutes by default): peak working set and speed, one profile
             per process; results go to stream_bench.json
Numbers go to stream_test_results.json.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import json
import shutil
import sys
import time
import traceback
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal

MIX = Path(__file__).resolve().parent
MUSIC = MIX.parent
ROOT = MUSIC.parent
for _p in (str(MIX), str(MUSIC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import stream_mix as X  # noqa: E402
import stream_verify as V  # noqa: E402
from stream_dsp import (SR, IRBank, LoudnessMeter, OlaState, Ride, SectionWeight, SideLows, StreamCompressor,  # noqa: E402
                        StreamLimiter, StreamSos, TruePeakStream, comp_kernel_state, db_to_amp, gated_loudness, ola,
                        release_db_state)
import mix as M  # noqa: E402
import mix_dsp as D  # noqa: E402
from core.analysis import band_balance, find_clicks, loudness_curve, lufs_integrated, true_peak_db  # noqa: E402
from core.dsp import raised_cosine  # noqa: E402

WORK = MIX / "_work" / "stream_test"
CHECKS: list = []
QUIET = lambda *a: None  # noqa: E731


def check(name: str, ok, value, target: str) -> bool:
    CHECKS.append({"check": name, "pass": bool(ok), "value": value, "target": target})
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: {value}  ({target})", flush=True)
    return bool(ok)


def res_db(a: np.ndarray, b: np.ndarray, ref: np.ndarray | None = None) -> float:
    """Energy of (a - b) re the energy of ref (default b), dB; exactly zero is -400."""
    ref = b if ref is None else ref
    e = float(np.sum((np.asarray(a, dtype=np.float64) - b) ** 2))
    r = float(np.sum(np.asarray(ref, dtype=np.float64) ** 2)) + 1e-300
    return -400.0 if e == 0 else float(10 * np.log10(e / r))


def run_chunked(fn, x: np.ndarray, c: int) -> np.ndarray:
    return np.concatenate([fn(x[s:s + c]) for s in range(0, len(x), c)], axis=0)


# ------------------------------------------------------------------------------------------ synthetic material
# track -> (instrument id, kind, lowest MIDI note, peak). Kinds: sustain (bowed / blown), pluck (struck strings and
# bars), hit (drums), noise (cymbals), low (sub). Every instrument id is in stream_config.json.
ORCHESTRA = {
    "violins1": ("violins", "sustain", 67, 0.22), "violins2": ("violins", "sustain", 62, 0.2), "violas": ("violas", "sustain", 55, 0.2),
    "cellos": ("cellos", "sustain", 43, 0.25), "basses": ("basses", "sustain", 31, 0.25), "flute": ("flute", "sustain", 74, 0.15),
    "oboe": ("oboe", "sustain", 69, 0.15), "clarinet": ("clarinet", "sustain", 62, 0.15), "bassoon": ("bassoon", "sustain", 45, 0.18),
    "horns": ("horns", "sustain", 50, 0.3), "trumpets": ("trumpets", "sustain", 62, 0.3), "trombones": ("trombones", "sustain", 45, 0.3),
    "tuba": ("tuba", "sustain", 33, 0.3), "timpani": ("timpani", "hit", 41, 0.6), "taiko": ("taiko", "hit", 33, 0.9),
    "bass_drum": ("bass_drum", "hit", 28, 0.7), "snare": ("snare", "noise", 60, 0.4), "cymbals": ("cymbals", "noise", 84, 0.35),
    "choir": ("choir", "sustain", 55, 0.25), "harp": ("harp", "pluck", 55, 0.35), "piano": ("piano_concert", "pluck", 48, 0.45),
    "organ": ("organ", "sustain", 48, 0.25), "organ_pedal": ("organ_pedal", "low", 26, 0.3), "celesta": ("celesta", "pluck", 79, 0.25),
    "glockenspiel": ("glockenspiel", "pluck", 84, 0.2), "sub": ("synth_sub", "low", 26, 0.35), "coins": ("coins", "pluck", 88, 0.2),
    "xylophone": ("xylophone", "pluck", 72, 0.3), "marimba": ("marimba", "pluck", 55, 0.3), "vibraphone": ("vibraphone", "pluck", 65, 0.25),
}
SCALE = [0, 2, 3, 5, 7, 8, 10, 12]


def synth_track(name: str, seconds: float, tail: float, seed: int, density: float = 0.8, rest: float = 0.0,
                cut: bool = False, start: float = 0.0) -> tuple[np.ndarray, list]:
    """A deterministic stand-in for a dry render: notes of the track's kind from `start` to `seconds`, then `tail`
    seconds of release and silence. rest: chance of a 2-6 s rest after a note (long tracks). cut: the last note is
    held through the end of the file (a render cut by --tail). Returns (stereo float64, note onsets in s)."""
    inst, kind, base, peak = ORCHESTRA[name]
    rng = np.random.default_rng(int(hashlib.sha1(f"{name}|{seed}".encode()).hexdigest()[:8], 16))
    n = int(round((seconds + tail) * SR))
    x = np.zeros((n, 2))
    onsets = []
    t = start
    while t < seconds:
        dur = float(rng.uniform(0.5, 1.6) if kind in ("sustain", "low") else rng.uniform(0.2, 0.7))
        if rng.random() < density:
            hold = cut and t + dur >= seconds
            a = int(t * SR)
            ln = (n - a) if hold else min(n - a, int((dur + (0.25 if kind in ("sustain", "low") else 1.2)) * SR))
            tt = np.arange(ln) / SR
            f0 = 440.0 * 2 ** ((base + int(rng.choice(SCALE)) - 69) / 12)
            v = float(rng.uniform(0.5, 1.0))
            y = np.zeros((ln, 2))
            if kind in ("sustain", "low"):
                gate = int(dur * SR)
                env = np.ones(ln)
                k = min(ln, int(0.04 * SR))
                env[:k] = raised_cosine(k, True)
                if not hold:
                    rel = min(ln - gate, int(0.2 * SR)) if ln > gate else 0
                    if rel > 0:
                        env[gate:gate + rel] = raised_cosine(rel, False)
                        env[gate + rel:] = 0.0
                for h in range(1, 3 if kind == "low" else 7):
                    for c in range(2):
                        ph = rng.uniform(0, 2 * np.pi)
                        vib = 1.0 + 0.002 * np.sin(2 * np.pi * 5.3 * tt + ph) if kind == "sustain" else 1.0
                        y[:, c] += np.sin(2 * np.pi * f0 * h * tt * vib + ph) / h ** (1.2 if kind == "sustain" else 2.0)
                y *= (env * v)[:, None]
            elif kind == "pluck":
                env = np.exp(-tt / 0.35)
                k = min(ln, int(0.003 * SR))
                env[:k] *= raised_cosine(k, True)
                for h in range(1, 6):
                    y += (np.sin(2 * np.pi * f0 * h * tt + rng.uniform(0, 2 * np.pi)) / h ** 1.5)[:, None] * np.array([1.0, rng.uniform(0.6, 1.0)])
                y *= (env * v)[:, None]
            elif kind == "hit":
                body = np.sin(2 * np.pi * f0 * tt * (1 + 0.5 * np.exp(-tt / 0.02))) * np.exp(-tt / 0.18)
                y = body[:, None] + rng.standard_normal((ln, 2)) * (0.5 * np.exp(-tt / 0.02))[:, None]
                k = min(ln, int(0.001 * SR))
                y[:k] *= raised_cosine(k, True)[:, None]
                y *= v
            else:                                      # noise: a filtered, decaying burst
                sos = signal.butter(2, 2500.0, "high", fs=SR, output="sos")
                y = signal.sosfilt(sos, rng.standard_normal((ln, 2)), axis=0) * (np.exp(-tt / 0.5) * v)[:, None]
                k = min(ln, int(0.002 * SR))
                y[:k] *= raised_cosine(k, True)[:, None]
            x[a:a + ln] += y
            onsets.append(t)
            if hold:
                break
        t += dur + (float(rng.uniform(2.0, 6.0)) if rest and rng.random() < rest else 0.0)
    pk = float(np.abs(x).max())
    if pk > 0:
        x *= peak / pk
    return x, onsets


def make_tracks(folder: Path, names: list, seconds: float = 6.0, tail: float = 1.0, seed: int = 3, gain_db: float = 0.0,
                rest: float = 0.0, special: bool = True) -> Path:
    """Write a folder like render.py's: one float32 WAV per track, tracks.json (with the score's meta) and
    events.json (note onsets). With `special`: `piano` is a mono file and shorter, `coins` starts late (a silent
    start), `trombones` is cut at the end (the tail-cut rule)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    q = seconds / 4
    meta = {"length_seconds": seconds,
            "sections": [{"name": "A opening", "role": "intro", "start_s": 0.0, "end_s": q},
                         {"name": "B rise", "role": "build", "start_s": q, "end_s": 2 * q},
                         {"name": "C peak", "role": "climax", "start_s": 2 * q, "end_s": 3 * q},
                         {"name": "D close", "role": "resolution", "start_s": 3 * q, "end_s": seconds}]}
    tracks, events = {}, []
    for name in names:
        inst, kind = ORCHESTRA[name][0], ORCHESTRA[name][1]
        sec = seconds * 0.7 if (special and name == "piano") else seconds
        x, on = synth_track(name, sec, 0.0 if (special and name == "trombones") else tail, seed, rest=rest,
                            cut=special and name == "trombones", start=seconds * 0.55 if (special and name == "coins") else 0.0)
        x *= db_to_amp(gain_db)
        if special and name == "piano":
            x = x.mean(axis=1, keepdims=True)
        sf.write(str(folder / f"{name}.wav"), x.astype(np.float32), SR, subtype="FLOAT")
        tracks[name] = {"instrument": inst, "file": f"{name}.wav", "events": len(on)}
        art = {"sustain": "sustain", "low": "sustain", "pluck": "hit", "hit": "hit", "noise": "hit"}[kind]
        events += [{"start": t, "duration": 0.5, "track": name, "instrument": inst, "articulation": art} for t in on]
    X.write_json(folder / "tracks.json", {"length_seconds": seconds, "total_seconds": seconds + tail, "sr": SR, "tracks": tracks, "meta": meta})
    X.write_json(folder / "events.json", {"meta": meta, "events": sorted(events, key=lambda e: e["start"])})
    return folder


SMALL = ["violins1", "cellos", "trombones", "choir", "piano", "organ_pedal", "sub", "coins", "taiko"]


def test_config() -> dict:
    """The defaults with what the tests must exercise: a short hall (fast FFTs at small chunks), section strips with
    another gain, another high-pass (its own IIR state) and another send, a fader ride, and levels that make the
    stem compressors and the limiter work."""
    cfg = X.load_config()
    cfg["hall"]["rt60"] = 0.9
    cfg["section_strips"] = {"sub": [{"sections": ["intro", "resolution"], "gain": -8.0}],
                             "organ_pedal": [{"sections": ["build", "climax"], "hpf": [60, 4]}],
                             "cellos": [{"sections": ["intro"], "gain": 1.5, "send": -6.0}]}
    cfg["rides"] = {"violins1": [[1.0, 0.0], [2.5, -4.0], [4.0, 1.0]]}
    cfg["instruments"]["taiko"]["gain"] = 3.0
    cfg["stem_bus"]["perc"]["eq"] = [["peak", 300, 1.0, -1.5]]
    cfg["master"]["eq"] = [["highshelf", 8000, 0.7, 0.5]]
    return cfg


def test_signal(seconds: float = 7.0) -> np.ndarray:
    """A dense signal for the kernels: five synthetic tracks summed, scaled to +6 dBFS peak so that compressor and
    limiter have work to do."""
    x = 0
    for name in ("cellos", "taiko", "choir", "violins1", "piano"):
        x = x + synth_track(name, seconds - 1.0, 1.0, 11)[0]
    return x * (2.0 / np.abs(x).max())


# ------------------------------------------------------------------------------------------ kernels
def kernels() -> dict:
    print("kernels: state-carrying blocks vs the whole-buffer functions", flush=True)
    x = test_signal()
    n = len(x)
    sizes = [4113, 1 << 18, n]
    out = {"signal_seconds": n / SR}
    sos = D.make_sos([40, 2], [["peak", 250, 1.0, -2.5], ["highshelf", 6000, 0.7, 1.5]], [110, 4])
    whole = signal.sosfilt(sos, x, axis=0)
    ok = all(np.array_equal(run_chunked(StreamSos(sos), x, c), whole) for c in [997] + sizes)
    check("sosfilt with carried zi == sosfilt (chunks 997, 4113, 2^18, whole)", ok, ok, "bit-identical")
    z = D.kweight_power(x, periodic=False)
    a = lambda t: float(np.exp(-1.0 / max(1.0, t * SR)))  # noqa: E731
    p = (a(0.05), -20.0, 1.5, 6.0, a(0.03), a(0.4))
    ref = D._comp_kernel(z, *p)
    oks = {}
    for c in [1, 7, 4113, 1 << 18, n]:
        st = np.zeros(3)
        oks[c] = bool(np.array_equal(run_chunked(lambda v: comp_kernel_state(v, *p, st), z, c), ref))
    check("comp_kernel_state == mix_dsp._comp_kernel (chunks 1, 7, 4113, 2^18, whole)", all(oks.values()), all(oks.values()), "bit-identical")
    lu = lufs_integrated(x)
    ref = D.compressor_gain_db(x, lu + 4.0, 1.4, 6.0, 0.04, 0.5, 0.08, periodic=False)
    ok = all(np.array_equal(run_chunked(StreamCompressor(lu + 4.0, 1.4, 6.0, 0.04, 0.5, 0.08), x, c), ref) for c in sizes)
    check("StreamCompressor == compressor_gain_db(periodic=False)", ok and ref.min() < -0.1, f"GR max {-ref.min():.2f} dB", "bit-identical, and it compresses")
    out["compressor_gr_max_db"] = float(-ref.min())
    env = D.true_peak_envelope(x, periodic=False)
    req = np.minimum(0.0, -1.35 - 20 * np.log10(np.maximum(env, 1e-12)))
    a_rel = float(np.exp(-1.0 / (0.12 * SR)))
    ref = D._release_db(req, a_rel)
    oks = {}
    for c in [1, 7, 4113, n]:
        st = np.zeros(2)
        oks[c] = bool(np.array_equal(run_chunked(lambda v: release_db_state(v, a_rel, st), req, c), ref))
    check("release_db_state == mix_dsp._release_db (chunks 1, 7, 4113, whole)", all(oks.values()), all(oks.values()), "bit-identical")
    ok_e = ok_p = True
    for c in [97] + sizes:
        tp = TruePeakStream(n, envelope=True)
        e = np.concatenate([tp.push(x[s:s + c]) for s in range(0, n, c)] + [tp.finish()])
        ok_e, ok_p = ok_e and np.array_equal(e, env), ok_p and tp.db() == true_peak_db(x)
    check("TruePeakStream envelope == true_peak_envelope(periodic=False), peak == true_peak_db", ok_e and ok_p,
          f"{true_peak_db(x):.3f} dBTP", "bit-identical (chunks 97, 4113, 2^18, whole)")
    ref = D.limiter_gain_db(env * db_to_amp(0.0), -1.35, 0.004, 0.12, periodic=False)
    outs = {}
    for c in sizes:
        lim = StreamLimiter(-1.35, 0.004, 0.12)
        outs[c] = np.concatenate([lim(env[s:min(n, s + c + lim.L - 1)], min(c, n - s), 0.0) for s in range(0, n, c)])
    same = all(np.array_equal(outs[c], outs[n]) for c in outs)
    check("StreamLimiter: chunk 4113 == 2^18 == whole", same, same, "bit-identical")
    dmax = float(np.abs(outs[n] - ref).max())
    check("StreamLimiter vs limiter_gain_db(periodic=False)", dmax < 1e-9 and ref.min() < -1.0, f"max |diff| {dmax:.2e} dB, GR max {-ref.min():.2f} dB",
          "< 1e-9 dB (direct FIR vs oaconvolve for the smoothing), and it limits")
    out.update({"limiter_gr_max_db": float(-ref.min()), "limiter_max_abs_diff_db": dmax})
    lu_ref = lufs_integrated(x)
    vals = {}
    for c in sizes + [997]:
        m = LoudnessMeter()
        for s in range(0, n, c):
            m.push(x[s:s + c])
        vals[c] = m.finish()
    check("LoudnessMeter == pyloudnorm integrated loudness (chunks 997, 4113, 2^18, whole)", all(v == lu_ref for v in vals.values()),
          f"{lu_ref:.6f} LUFS", "bit-identical")
    zb = m.blocks()
    d = abs(gated_loudness(np.concatenate([zb, zb], axis=1)) - lu_ref)
    quiet = LoudnessMeter()
    quiet.push(x * db_to_amp(-30.0))
    pooled = gated_loudness(np.concatenate([zb, quiet.blocks()], axis=1))
    check("pooled gating: a unit pooled with itself keeps its loudness; a unit 30 dB down is gated out of the work",
          d < 1e-9 and abs(pooled - lu_ref) < 0.5, f"{d:.1e} LU; pooled {pooled:.3f} vs {lu_ref:.3f} LUFS", "< 1e-9 LU; within 0.5 LU")
    cfg = X.load_config()
    hall = X.rooms(cfg)[0]
    ref = D.convolve_linear(x, hall.ir)[:n]
    worst = -400.0
    for c in sizes:
        st = OlaState(IRBank(hall.ir))
        worst = max(worst, res_db(np.concatenate([ola(st, x[s:s + c]) for s in range(0, n, c)]), ref))
    check("overlap-add hall convolution vs convolve_linear", worst < -250, f"{worst:.1f} dB", "< -250 dB (FFT rounding)")
    out["hall_ola_residual_db"] = worst
    ref = D.zero_phase_side_highpass(x, 120.0, periodic=False)
    worst = -400.0
    for c in sizes:
        sl = SideLows(120.0)
        parts = [sl.push(x[s:s + c])[1] for s in range(0, n, c)] + [sl.flush()[1]]
        worst = max(worst, res_db(np.concatenate(parts), ref))
    check(f"mono lows: two-sided FIR (D = {sl.D} samples) vs zero_phase_side_highpass(periodic=False)", worst < -250,
          f"{worst:.1f} dB", "< -250 dB")
    out.update({"mono_lows_residual_db": worst, "mono_lows_fir_half_length": sl.D})
    secs = [{"name": "a", "role": "intro", "start": 0.0, "end": 10.0}, {"name": "b", "role": "build", "start": 10.0, "end": 20.0},
            {"name": "c", "role": "climax", "start": 20.0, "end": 1e9}]
    nn = 30 * SR
    sw = SectionWeight(secs, ["build"], 1.0, nn)
    whole = sw(0, nn)
    ok = np.array_equal(np.concatenate([sw(s, min(nn, s + 4113)) for s in range(0, nn, 4113)]), whole)
    circ = M.section_weight(nn, [dict(s, end=min(s["end"], 30.0)) for s in secs], ["build"], 1.0)
    d = float(np.abs(circ[SR:-SR] - whole[SR:-SR]).max())
    first = SectionWeight(secs, ["intro"], 1.0, nn)(0, nn)
    last = SectionWeight(secs, ["climax"], 1.0, nn)(0, nn)
    check("section weight: chunked == whole; == mix.section_weight away from the ends; no wrap at the ends",
          ok and d < 1e-12 and first[0] == 1.0 and last[-1] == 1.0 and last[0] == 0.0, f"max |diff| {d:.1e}", "bit-identical; < 1e-12; 1 at its own end")
    pts = [[1.0, 0.0], [2.0, -4.5], [3.0, -1.0]]
    whole = M.ride_gain(n, pts)
    ok = np.array_equal(np.concatenate([Ride(pts)(s, min(n, s + 4113)) for s in range(0, n, 4113)]), whole)
    check("Ride == mix.ride_gain (chunk 4113)", ok, ok, "bit-identical")
    return out


# ------------------------------------------------------------------------------------------ verification accumulators
def verify() -> dict:
    print("verify: streaming accumulators vs the whole-buffer measurements", flush=True)
    x = test_signal() * 0.25
    for t in (3.5, 5.01, 6.4):                         # isolated clicks: single-sample spikes
        x[int(t * SR)] += 0.4
    n = len(x)
    out = {}
    secs = [{"name": "a", "start": 0.0, "end": 2.0}, {"name": "b", "start": 2.0, "end": 1e9}]
    worst = {"st": 0.0, "mom": 0.0, "sec": 0.0}
    clicks_ok = welch = bal = spec = dark = True
    ref_clicks = find_clicks(x)
    f_ref, p_ref = signal.welch(x.mean(axis=1), SR, nperseg=8192)
    bb_ref = band_balance(x)
    zk = D.kweight_power(x, periodic=False)
    _, _, S_ref = signal.spectrogram(x.mean(axis=1), SR, window="hann", nperseg=4096, noverlap=4096 - 1024, mode="magnitude", detrend=False)
    for c in (997, 4113, 1 << 18, n):
        st = V.SignalStats(n, true_peak=True, curves=True, clicks=True, full=True, sections=secs)
        for s in range(0, n, c):
            st.push(x[s:s + c])
        res = st.result(None)
        for (w, h, key) in ((3.0, 0.5, "st"), (0.4, 0.1, "mom")):
            t_ref, l_ref = loudness_curve(x, w, h)
            t, l = st.kb.curve(w, h)
            assert len(t) == len(t_ref) and np.allclose(t, t_ref), (len(t), len(t_ref))
            worst[key] = max(worst[key], float(np.abs(l - l_ref).max()))
        sl = st.kb.section_lufs()
        for sc in secs:
            ref = M.energy_lufs(zk[int(sc["start"] * SR):int(min(sc["end"], n / SR) * SR)])
            worst["sec"] = max(worst["sec"], abs(sl[sc["name"]] - ref))
        clicks_ok = clicks_ok and st.clicks.out == ref_clicks
        f, p = st.welch.result()
        welch = welch and np.allclose(p, p_ref, rtol=1e-9, atol=1e-30)
        bal = bal and max(abs(res["band_balance"][k] - bb_ref[k]) for k in bb_ref) < 1e-9
        dref = M.darkness(x)
        dark = dark and all(abs(res["darkness"][k] - dref[k]) < 1e-6 * max(1.0, abs(dref[k])) for k in dref)
        _, _, S = st.spec.result()
        spec = spec and S.shape == S_ref.shape and float(np.abs(S - 20 * np.log10(S_ref + 1e-10)).max()) < 1e-3
        ok_scalar = res["true_peak_dbtp"] == true_peak_db(x) and res["lufs_integrated"] == lufs_integrated(x) \
            and abs(res["peak_dbfs"] - 20 * np.log10(np.abs(x).max())) < 1e-12
        if not ok_scalar:
            break
    check("SignalStats: integrated loudness == pyloudnorm, true peak == true_peak_db, sample peak", ok_scalar, ok_scalar, "bit-identical")
    check("KBlocks: short-term (3 s / 0.5 s) and momentary (0.4 s / 0.1 s) curves vs loudness_curve", max(worst["st"], worst["mom"]) < 1e-6,
          f"max |diff| {worst['st']:.1e} / {worst['mom']:.1e} dB", "< 1e-6 dB")
    check("KBlocks: loudness per section vs the K-weighted power of the section's samples", worst["sec"] < 1e-9, f"{worst['sec']:.1e} dB", "< 1e-9 dB")
    check("ClickScan == find_clicks (3 planted clicks + what the material has)", clicks_ok and len(ref_clicks) >= 3,
          f"{len(ref_clicks)} hits", "the same list (chunks 997, 4113, 2^18, whole)")
    onsets = [(3.5, "taiko", "taiko", "hit"), (6.41, "snare", "snare", "hit"), (1.0, "cellos", "cellos", "sustain")]
    got, want = V.classify_clicks(ref_clicks, onsets), M.clicks_periodic(x, onsets, periodic=False)
    check("classify_clicks == the loop mixer's clicks_periodic(periodic=False): attacks at note onsets vs isolated clicks",
          got == want and got["at_note_onsets"] == 2 and got["isolated"] == len(ref_clicks) - 2,
          f"{got['at_note_onsets']} attacks, {got['isolated']} isolated", "equal; 2 attacks")
    check("Welch == scipy.signal.welch; band balance; darkness", welch and bal and dark, bool(welch and bal and dark), "relative 1e-9")
    check("Spectrogram (one frame per column) == scipy.signal.spectrogram magnitude", spec, spec, "< 0.001 dB (float32 columns)")
    long = V.Spectrogram(40 * 60 * SR)
    check("Spectrogram of 40 minutes stays bounded", long.cols.shape[0] <= 3000 and long.cols.nbytes < 30e6,
          f"{long.cols.shape[0]} columns, {long.cols.nbytes / 1e6:.0f} MB", "<= 3000 columns, < 30 MB")
    out.update({"short_term_max_diff_db": worst["st"], "momentary_max_diff_db": worst["mom"], "clicks": len(ref_clicks)})
    # limiter_worst against the loop mixer's loop
    rng = np.random.default_rng(5)
    gl = np.zeros(20 * SR)
    for t in rng.uniform(0.5, 19.5, 12):
        i = int(t * SR)
        k = int(rng.uniform(100, 3000))
        gl[i:i + k] = np.minimum(gl[i:i + k], -rng.uniform(0.2, 4.0) * np.hanning(k))
    ref, g2 = [], gl.copy()
    for _ in range(6):
        i = int(np.argmin(g2))
        if g2[i] > -0.5:
            break
        ref.append({"t": round(i / SR, 3), "gr_db": round(float(-g2[i]), 2)})
        g2[max(0, i - SR // 2): i + SR // 2] = 0.0
    got = V.limiter_worst(lambda a, b: gl[a:b], len(gl))
    check("limiter_worst (block minima over the gain file) == the loop mixer's list", got == ref and len(ref) >= 3, f"{len(got)} entries", "equal")
    # 24-bit quantisation as written
    y = x * 0.5
    w, qi, clipped = X.quantise(y)
    WORK.mkdir(parents=True, exist_ok=True)
    p = WORK / "q.flac"
    with sf.SoundFile(str(p), "w", SR, 2, subtype="PCM_24", format="FLAC") as f:
        f.write(qi)
    back = sf.read(str(p), dtype="float64", always_2d=True)[0]
    loud = np.array([[1.5, -1.5], [0.25, 1.0]])
    w2, _, c2 = X.quantise(loud)
    check("quantise: the values returned are the values read back from the FLAC; over-range samples are clipped and counted",
          np.array_equal(back, w) and clipped == 0 and c2 == 3 and float(np.abs(w - y).max()) <= 0.5 / X.Q24 and w2.max() < 1.0,
          f"max error {float(np.abs(w - y).max()) * X.Q24:.2f} LSB, {c2} clipped", "exact; <= 0.5 LSB; 3 clipped")
    return out


# ------------------------------------------------------------------------------------------ whole-buffer reference
def classical_cfg(cfg: dict) -> dict:
    """The classical profile as a loop-mixer config: no stem compressors, no mono lows."""
    c = copy.deepcopy(cfg)
    for b in c["stem_bus"].values():
        if isinstance(b, dict):
            b["comp"] = None
    c["master"]["mono_bass_hz"] = 0
    return c


class Reference:
    """The whole-buffer mix of one unit with the frozen loop mixer's functions (`periodic=False`): read_track,
    ride_gain, place_track, bus_process (recording each stem compressor's gain), master_gain_curve, and the dump's
    per-track replay for the shares. The three things a piece that does not loop needed defined are made the same
    way as in the streaming mixer: zero extension, section weights that do not wrap (mix.section_weight is replaced
    while the reference runs), the last section lasting to the end."""

    def __init__(self, unit, profile: str):
        self.u, self.profile = unit, profile
        self.cfg = unit.cfg if profile == "game" else classical_cfg(unit.cfg)
        self.n = unit.n_out
        hall, stage = unit.hall.ir, unit.stage.ir
        self.hall = lambda x: D.convolve_linear(x, hall)       # noqa: E731
        self.stage = lambda x: D.convolve_linear(x, stage)     # noqa: E731
        self.xfade = self.cfg.get("section_xfade", 1.0)
        cfg, n = self.cfg, self.n
        bs = unit.by_stem()
        self.rec, self.bus_comp = {}, {}
        master_lin = np.zeros((n, 2))
        with self._weights():
            for st in unit.stems:
                dry, hs, ss = np.zeros((n, 2)), np.zeros((n, 2)), np.zeros((n, 2))
                for t in bs[st]:
                    y, h, s_ = self._placed(t)
                    dry += y
                    hs += h
                    ss += s_
                self.rec[st] = {}
                y, self.bus_comp[st] = M.bus_process(dry, hs, ss, cfg["stem_bus"][st], cfg["hall"], self.hall, self.stage, False,
                                                     cfg["master"], record=self.rec[st])
                master_lin += y
        if profile == "game":
            gdb, self.dyn = M.master_gain_curve(master_lin, cfg["master"], False, cfg["master"]["target_lufs"])
            self.g = db_to_amp(gdb)[:, None]
        else:
            c = cfg.get("classical") or {}
            lu, tp = lufs_integrated(master_lin), true_peak_db(master_lin)
            G = float(c.get("ceiling_dbtp", -1.0)) - tp
            if c.get("target_lufs") is not None:
                G = min(G, float(c["target_lufs"]) - lu)
            self.dyn = {"master_lin_lufs": lu, "master_lin_true_peak_dbtp": tp, "gain_db": G}
            self.g = db_to_amp(G)
        self.master = master_lin * self.g

    @contextlib.contextmanager
    def _weights(self):
        orig = M.section_weight
        M.section_weight = lambda n_, sections, which, xf, sr=SR: SectionWeight(sections, which, xf, n_)(0, n_)
        try:
            yield
        finally:
            M.section_weight = orig

    def _placed(self, t):
        x, _ = M.read_track(t.source.path, self.cfg["input"])
        if t.ride is not None:
            x *= M.ride_gain(len(x), t.ride.pts)[:, None]
        dry = np.zeros((self.n, 2))
        k = min(self.n, len(x))
        dry[:k] = x[:k]
        y, h, s_, _ = M.place_track(dry, t.settings, t.strips, self.u.sections, self.xfade, True)
        return y, h, s_

    def share(self, t) -> np.ndarray:
        with self._weights():
            y, h, s_ = self._placed(t)
            z, _ = M.bus_process(y, h, s_, self.cfg["stem_bus"][t.stem], self.cfg["hall"], self.hall, self.stage, False,
                                 self.cfg["master"], replay=self.rec[t.stem])
        z *= self.g
        return z


def stem_blocks(unit) -> dict:
    """Whole-buffer: every stem before its compressor (bus_process's first half) -> its loudness blocks."""
    ref = Reference.__new__(Reference)
    ref.u, ref.cfg, ref.n, ref.xfade = unit, unit.cfg, unit.n_out, unit.cfg.get("section_xfade", 1.0)
    hc, out = unit.cfg["hall"], {}
    with ref._weights():
        for st, ts in unit.by_stem().items():
            dry, hs, ss = np.zeros((ref.n, 2)), np.zeros((ref.n, 2)), np.zeros((ref.n, 2))
            for t in ts:
                y, h, s_ = ref._placed(t)
                dry += y
                hs += h
                ss += s_
            x = dry
            if np.any(hs):
                x = x + D.sosfilt_periodic(D.make_sos(hc.get("return_hpf"), hc.get("return_eq")), D.convolve_linear(hs, unit.hall.ir), False)[:ref.n]
            if np.any(ss):
                x = x + D.convolve_linear(ss, unit.stage.ir)[:ref.n]
            x = D.sosfilt_periodic(D.make_sos(None, unit.cfg["stem_bus"][st].get("eq")), x, False)
            m = LoudnessMeter()
            m.push(x)
            out[st] = m.blocks()
    return out


class Store:
    """tap: keeps the produced master and shares (float64) in memory, per unit."""

    def __init__(self):
        self.master, self.shares, self.stems = {}, {}, {}

    def __call__(self, u, t0, shares, stems, master):
        if u.id not in self.master:
            self.master[u.id] = np.zeros((u.n_out, 2))
            self.shares[u.id] = [np.zeros((u.n_out, 2)) for _ in u.tracks]
            self.stems[u.id] = [np.zeros((u.n_out, 2)) for _ in stems]
        b = t0 + len(master)
        self.master[u.id][t0:b] = master
        for i, x in enumerate(shares):
            self.shares[u.id][i][t0:b] = x
        for k, x in enumerate(stems):
            self.stems[u.id][k][t0:b] = x


class ToDisk:
    """tap: the master in memory, every share to a float64 scratch file (26 shares of 110 s are 2.6 GB)."""

    def __init__(self, folder: Path):
        self.folder, self.master, self.files = Path(folder), None, None

    def __call__(self, u, t0, shares, stems, master):
        if self.master is None:
            self.master = np.zeros((u.n_out, 2))
            self.files = [X.F64File(self.folder / f"share_{i}.f64", 2) for i in range(len(shares))]
        self.master[t0:t0 + len(master)] = master
        for f, x in zip(self.files, shares):
            f.write(x)


def mix_unit(cfg, tracks_dir, profile, chunk=None, threads=None, tap=None, out=None, uid="main", scratch="scratch", **kw):
    unit = X.build_unit(cfg, tracks_dir, uid, events=Path(tracks_dir) / "events.json", **kw)
    mixer = X.StreamMixer([unit], profile, chunk if chunk != "whole" else unit.n_out, WORK / scratch, threads, log=QUIET)
    return unit, mixer.run(out, tap)


def compare_with_reference(cfg: dict, tracks_dir: Path, label: str, limits: tuple = (-120.0, -120.0)) -> dict:
    out = {}
    for profile in ("game", "classical"):
        tap = ToDisk(WORK / f"shares_{label}_{profile}")
        t0 = time.perf_counter()
        unit, info = mix_unit(cfg, tracks_dir, profile, tap=tap, scratch=f"scratch_{label}")
        t_str = time.perf_counter() - t0
        for f in tap.files:
            f.close_write()
        t0 = time.perf_counter()
        ref = Reference(unit, profile)
        em = float(np.sum(ref.master ** 2))
        m = res_db(tap.master, ref.master)
        sh, flat = {}, np.zeros((unit.n_out, 2))
        for i, t in enumerate(unit.tracks):
            z = ref.share(t)
            x = tap.files[i].read(0, unit.n_out)
            e = float(np.sum((x - z) ** 2))
            sh[t.name] = float(10 * np.log10(e / em)) if e > 0 else -400.0
            flat += z
            tap.files[i].close()
        t_ref = time.perf_counter() - t0
        shutil.rmtree(tap.folder, ignore_errors=True)
        worst = max(sh.values())
        ref_sum = res_db(flat, ref.master)
        s = info["units"]["main"]["sums"]
        print(f"  {label} {profile}: stream {t_str:.0f} s, reference {t_ref:.0f} s", flush=True)
        check(f"{label} {profile}: master vs the whole-buffer reference", m < limits[0], f"{m:.1f} dB", f"< {limits[0]:g} dB re master")
        check(f"{label} {profile}: every share vs the reference's share", worst < limits[1], f"worst {worst:.1f} dB ({max(sh, key=sh.get)})",
              f"< {limits[1]:g} dB re master")
        check(f"{label} {profile}: shares sum to their stems and to the master", s["shares_sum_residual_db"] == X.ZERO_DB,
              f"{s['shares_sum_residual_db']:.0f} dB (the reference's own shares: {ref_sum:.1f} dB)", "exactly 0 (-400)")
        row = {"master_residual_db": m, "worst_share_residual_db_re_master": worst, "worst_share": max(sh, key=sh.get),
               "shares_sum_residual_db": s["shares_sum_residual_db"], "reference_shares_sum_minus_master_db": ref_sum,
               "written_shares_sum_residual_db": s["written_shares_sum_residual_db"],
               "master_lufs": info["units"]["main"]["master"]["lufs_integrated"],
               "master_true_peak_dbtp": info["units"]["main"]["master"]["true_peak_dbtp"]}
        d = info["dynamics"]
        if profile == "game":
            thr = d["stem_comp_threshold_lufs"]
            thr_diff = max(abs(thr[st] - ref.bus_comp[st]["threshold_lufs"]) for st in unit.stems if ref.bus_comp[st])
            none_same = all((thr[st] is None) == (not ref.bus_comp[st]) for st in unit.stems)
            gdiff = abs(d["normalisation_db"] - ref.dyn["normalisation_db"])
            it_same = d["iterations"] == ref.dyn["iterations"]
            lim_diff = abs(d["limiter_gr_max_db"] - ref.dyn["limiter_gr_max_db"])
            worst_same = info["units"]["main"]["dynamics"]["limiter_worst"] == ref.dyn["limiter_worst"]
            check(f"{label} game: compressor thresholds, normalisation, iterations, limiter == reference",
                  thr_diff < 1e-9 and none_same and gdiff < 1e-9 and it_same and lim_diff < 1e-9 and worst_same,
                  f"threshold diff {thr_diff:.1e} LU, gain diff {gdiff:.1e} dB, iterations {d['iterations']}/{ref.dyn['iterations']}, "
                  f"limiter GR max {d['limiter_gr_max_db']:.3f} dB", "< 1e-9, same iterations, same worst list")
            check(f"{label} game: production master = P2 master x gain curve", s["p4_vs_p2_master_residual_db"] < -200,
                  f"{s['p4_vs_p2_master_residual_db']:.1f} dB", "< -200 dB")
            row.update({"threshold_max_diff_lu": thr_diff, "normalisation_db": d["normalisation_db"], "normalisation_diff_db": gdiff,
                        "iterations": d["iterations"], "glue_gr_max_db": d["glue_gr_max_db"], "limiter_gr_max_db": d["limiter_gr_max_db"],
                        "limiter_time_share_pct": d["limiter_time_share_pct"], "p4_vs_p2_master_residual_db": s["p4_vs_p2_master_residual_db"]})
        else:
            gdiff = abs(d["gain_db"] - ref.dyn["gain_db"])
            check(f"{label} classical: the one gain == reference", gdiff < 1e-9, f"{d['gain_db']:+.6f} dB (diff {gdiff:.1e})", "< 1e-9 dB")
            row.update({"gain_db": d["gain_db"], "gain_diff_db": gdiff})
        row["checks_pass"] = info["pass"]
        row["failed_checks"] = [c["check"] for c in info["checks"] if not c["pass"]]
        out[profile] = row
        del ref, tap
    return out


# ------------------------------------------------------------------------------------------ chunks
def chunks(tracks_dir: Path) -> dict:
    print(f"chunks: {len(SMALL)} synthetic tracks (every stem, 3 with section strips, a ride, a mono file, a cut tail)", flush=True)
    cfg = test_config()
    out = {"tracks": SMALL}
    for profile in ("game", "classical"):
        runs = {}
        for c in (4113, 1 << 18, "whole"):
            st = Store()
            t0 = time.perf_counter()
            unit, info = mix_unit(cfg, tracks_dir, profile, c, tap=st)
            runs[c] = (st, info)
            m = info["units"]["main"]["master"]
            print(f"  {profile} chunk {c}: {time.perf_counter() - t0:.1f} s, {unit.n_out / SR:.1f} s out, master {m['lufs_integrated']:.3f} LUFS, "
                  f"{m['true_peak_dbtp']:.3f} dBTP", flush=True)
        ref_st = runs["whole"][0]
        rows = {}
        for c in (4113, 1 << 18):
            st = runs[c][0]
            m = res_db(st.master["main"], ref_st.master["main"])
            sh = max(res_db(a, b, ref_st.master["main"]) for a, b in zip(st.shares["main"], ref_st.shares["main"]))
            rows[str(c)] = {"master_residual_db": m, "worst_share_residual_db_re_master": sh}
            check(f"{profile}: chunk {c} vs whole buffer (master, every share re master)", max(m, sh) < -140,
                  f"master {m:.1f} dB, worst share {sh:.1f} dB", "< -140 dB")
        info = runs[1 << 18][1]
        d = info["dynamics"]
        if profile == "game":
            works = d["limiter_gr_max_db"] > 0.5 and d["glue_gr_max_db"] > 0.05 and \
                max(v.get("bus_comp", {}).get("gr_max_db", 0) for v in info["units"]["main"]["stems"].values()) > 0.2
            check("game: the test material makes the stem compressors, the glue and the limiter work", works,
                  f"limiter GR max {d['limiter_gr_max_db']:.2f} dB, glue {d['glue_gr_max_db']:.2f} dB", "> 0.5 dB limiter, > 0.05 dB glue, > 0.2 dB a stem")
            rows["dynamics"] = {k: d[k] for k in ("normalisation_db", "glue_gr_max_db", "limiter_gr_max_db", "iterations")}
        for label, kw in (("1 worker thread", {"threads": 1}), ("a second run", {})):
            st1 = Store()
            mix_unit(cfg, tracks_dir, profile, 1 << 18, tap=st1, **kw)
            st = runs[1 << 18][0]
            same = bool(np.array_equal(st1.master["main"], st.master["main"])
                        and all(np.array_equal(a, b) for a, b in zip(st1.shares["main"], st.shares["main"])))
            check(f"{profile}: {label} == the default thread pool's first run (chunk 2^18, master and every share)", same, same, "bit-identical")
        st = runs[1 << 18][0]
        unit = X.build_unit(cfg, tracks_dir)
        idx = {t.name: i for i, t in enumerate(unit.tracks)}
        groups = [[idx[t.name] for t in ts] for ts in unit.by_stem().values() if ts]
        for t in unit.tracks:
            t.source.close()
        tot = np.zeros_like(st.master["main"])
        exact = True
        for k, g in enumerate(groups):
            acc = np.zeros_like(tot)
            for i in g:
                acc += st.shares["main"][i]
            exact = exact and np.array_equal(acc, st.stems["main"][k])
            tot += acc
        exact = exact and np.array_equal(tot, st.master["main"])
        check(f"{profile}: shares added in the fixed order == stems == master (the tapped float64 arrays)", exact, exact, "bit-identical")
        out[profile] = rows
    return out


# ------------------------------------------------------------------------------------------ units
def units(tracks_a: Path, tracks_b: Path) -> dict:
    print("units: a work of two units (the second 10 dB quieter)", flush=True)
    cfg = test_config()
    out = {}
    banks = X.rooms(cfg)

    def work(profile, cfg_=cfg, only=None):
        us = [X.build_unit(cfg_, d, uid, events=d / "events.json", banks=banks) for uid, d in (("one", tracks_a), ("two", tracks_b))
              if only is None or uid == only]
        return X.StreamMixer(us, profile, None, WORK / "scratch_units", log=QUIET).run(None, None)
    info = work("classical")
    d, w = info["dynamics"], info["work"]
    lin, after = d["units_before_gain"], w["units"]
    moved = [after[u]["lufs_integrated"] - lin[u]["lufs"] for u in ("one", "two")]
    check("classical: one gain for the work; the loudest unit's true peak at the ceiling; both units moved by that gain",
          info["pass"] and abs(w["true_peak_dbtp"] - (-1.0)) < 0.02 and max(abs(m - d["gain_db"]) for m in moved) < 0.01
          and after["one"]["lufs_integrated"] - after["two"]["lufs_integrated"] > 8.0,
          f"gain {d['gain_db']:+.3f} dB, true peak {w['true_peak_dbtp']:.3f} dBTP, units {after['one']['lufs_integrated']:.2f} / "
          f"{after['two']['lufs_integrated']:.2f} LUFS", "-1.0 +-0.02 dBTP; moved by the gain +-0.01 dB; unit two stays > 8 dB quieter")
    out["classical"] = {"gain_db": d["gain_db"], "true_peak_dbtp": w["true_peak_dbtp"], "units_lufs": {u: after[u]["lufs_integrated"] for u in after}}
    cfg_t = copy.deepcopy(cfg)
    cfg_t["classical"]["target_lufs"] = -30.0
    info = work("classical", cfg_t)
    check("classical with target_lufs: the gain is bound by loudness when that is the lower one",
          info["pass"] and info["dynamics"]["bound_by"] == "loudness" and abs(info["work"]["lufs_integrated"] + 30.0) < 0.1,
          f"{info['work']['lufs_integrated']:.3f} LUFS", "-30 +-0.1 LUFS")
    info = work("game")
    d, w = info["dynamics"], info["work"]
    solo = work("game", only="one")
    thr, thr1 = d["stem_comp_threshold_lufs"], solo["dynamics"]["stem_comp_threshold_lufs"]
    check("game: one normalisation and one set of thresholds for the work; loudness on target; true peak under the ceiling",
          info["pass"] and abs(w["lufs_integrated"] - cfg["master"]["target_lufs"]) < 0.1
          and w["true_peak_dbtp"] <= cfg["master"]["limiter"]["ceiling_dbtp"] + 0.01
          and w["units"]["one"]["lufs_integrated"] - w["units"]["two"]["lufs_integrated"] > 5.0,
          f"work {w['lufs_integrated']:.2f} LUFS, {w['true_peak_dbtp']:.2f} dBTP, units {w['units']['one']['lufs_integrated']:.2f} / "
          f"{w['units']['two']['lufs_integrated']:.2f} LUFS, normalisation {d['normalisation_db']:+.2f} dB",
          "target +-0.1 LUFS; <= ceiling; unit two stays > 5 dB quieter")
    us = [X.build_unit(cfg, d_, uid, banks=banks) for uid, d_ in (("one", tracks_a), ("two", tracks_b))]
    blocks = [stem_blocks(u_) for u_ in us]
    for u_ in us:
        for t in u_.tracks:
            t.source.close()
    want = {st: gated_loudness(np.concatenate([b[st] for b in blocks], axis=1)) + cfg["stem_bus"][st]["comp"]["threshold_rel"] for st in thr}
    diff = max(abs(thr[st] - want[st]) for st in thr)
    apart = max(abs(thr[st] - thr1[st]) for st in thr)
    check("game: the stem compressors' thresholds are the work's (each stem's blocks of both units through one gate, whole-buffer)",
          diff < 1e-9 and apart > 0.1, f"max |diff| {diff:.1e} LU; up to {apart:.2f} LU from unit one's own", "< 1e-9 LU, and not unit one's own")
    out["game"] = {"work_lufs": w["lufs_integrated"], "work_true_peak_dbtp": w["true_peak_dbtp"], "normalisation_db": d["normalisation_db"],
                   "units_lufs": {u: w["units"][u]["lufs_integrated"] for u in w["units"]}}
    return out


# ------------------------------------------------------------------------------------------ files
def file_hashes(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*.flac"))}


def files(tracks_a: Path, tracks_b: Path) -> dict:
    print("files: what is written (FLAC, dump.json, report.json) and the piece wiring", flush=True)
    cfg = test_config()
    out = {}
    for profile in ("game", "classical"):
        st = Store()
        folder = WORK / f"out_{profile}"
        shutil.rmtree(folder, ignore_errors=True)
        unit, info = mix_unit(cfg, tracks_a, profile, tap=st, out=folder)
        u = folder / "main"
        rep = json.loads((u / "report.json").read_text(encoding="utf-8"))
        dump = json.loads((u / "shares" / "dump.json").read_text(encoding="utf-8"))
        ok = True
        for name, x in [("master.flac", st.master["main"])] + [(f"shares/{t.name}.flac", st.shares["main"][i]) for i, t in enumerate(unit.tracks)] \
                + [(f"stems/{s}.flac", st.stems["main"][k]) for k, s in enumerate(rep["stems"])]:
            i = sf.info(str(u / name))
            y = sf.read(str(u / name), dtype="float64", always_2d=True)[0]
            ok = ok and i.subtype == "PCM_24" and i.format == "FLAC" and i.samplerate == SR and len(y) == unit.n_out \
                and np.array_equal(y, X.quantise(x)[0])
        check(f"{profile}: master, stems and shares are 24-bit FLAC of the unit's length holding the produced audio, rounded to 24 bits",
              ok and not list(u.rglob("*.part")), ok, "exact")
        m = sf.read(str(u / "master.flac"), dtype="float64", always_2d=True)[0]
        tot = np.zeros_like(m)
        for t in dump["tracks"].values():
            tot += sf.read(str(u / "shares" / t["file"]), dtype="float64", always_2d=True)[0]
        r = res_db(tot, m)
        keys = all(set(t) >= {"file", "stem", "instrument", "pan", "width", "send", "stage", "lufs_integrated", "peak_dbfs"} for t in dump["tracks"].values())
        tr = dump["tracks"]["taiko"]
        x = sf.read(str(u / "shares" / tr["file"]), dtype="float64", always_2d=True)[0]
        meas = abs(tr["lufs_integrated"] - lufs_integrated(x)) < 1e-3 and abs(tr["peak_dbfs"] - 20 * np.log10(np.abs(x).max())) < 1e-3 \
            and abs(rep["master"]["lufs_integrated"] - lufs_integrated(m)) < 1e-3 and abs(rep["master"]["true_peak_dbtp"] - true_peak_db(m)) < 1e-3
        check(f"{profile}: dump.json: per track file, stem, seat, loudness, peak; the files' sum residual; frames",
              keys and meas and dump["frames"] == unit.n_out and dump["sum_residual_db"] == X.ZERO_DB and abs(dump["written_sum_residual_db"] - r) < 0.01
              and r < -100, f"written shares - written master {r:.1f} dB (reported {dump['written_sum_residual_db']:.1f}), float64 {dump['sum_residual_db']:.0f}",
              "report == re-measured files; < -100 dB; float64 exactly 0")
        ck = rep["checks"]
        clicks = rep["master"]["clicks"]
        check(f"{profile}: report.json: every check passes; no isolated click; the cut render is flagged; pictures written",
              info["pass"] and all(c["pass"] for c in ck) and clicks["isolated"] == 0 and any("isolated clicks" in c["check"] for c in ck)
              and rep["tracks"]["trombones"]["render"]["tail_cut"] and not rep["tracks"]["cellos"]["render"]["tail_cut"]
              and (u / "spectrogram.png").stat().st_size > 20000
              and (u / "loudness.png").stat().st_size > 10000 and len(rep["master"]["short_term_curve"]["t"]) > 5,
              f"{sum(c['pass'] for c in ck)}/{len(ck)} checks, {clicks['isolated']} isolated clicks", "all pass")
        h1 = file_hashes(folder)
        folder2 = WORK / f"out_{profile}_again"
        shutil.rmtree(folder2, ignore_errors=True)
        mix_unit(cfg, tracks_a, profile, out=folder2, threads=1)
        h2 = file_hashes(folder2)
        check(f"{profile}: a second run with 1 thread writes byte-identical FLAC files", h1 == h2 and len(h1) == len(unit.tracks) + len(rep["stems"]) + 1,
              f"{len(h1)} files", "identical bytes")
        out[profile] = {"files": len(h1), "written_shares_sum_residual_db": r, "end_level_dbfs": rep["master"]["end_level_dbfs"],
                        "master_lufs": rep["master"]["lufs_integrated"], "master_true_peak_dbtp": rep["master"]["true_peak_dbtp"]}
        shutil.rmtree(folder2, ignore_errors=True)
    # a piece folder with mixer = "stream": two render steps = two units; what `vo mix <piece>` runs
    import core.paths as P
    pieces, outs = WORK / "pieces", WORK / "out"
    shutil.rmtree(pieces, ignore_errors=True)
    shutil.rmtree(outs, ignore_errors=True)
    pd = pieces / "synthetic"
    pd.mkdir(parents=True)
    (pd / "piece.toml").write_text('id = "synthetic"\ntitle = "Synthetic"\nkind = "original"\nloop = false\nmixer = "stream"\n'
                                   '[steps]\nmix_config = "mix_config.json"\n[[steps.render]]\nevents = "i/events.json"\nout = "i/tracks"\n'
                                   '[[steps.render]]\nevents = "ii/events.json"\nout = "ii/tracks"\n', encoding="utf-8", newline="\n")
    over = {k: cfg[k] for k in ("section_strips", "rides")} | {"hall": {"rt60": 0.9}, "profile": "classical"}
    X.write_json(pd / "mix_config.json", over)
    for uid, src in (("i", tracks_a), ("ii", tracks_b)):
        shutil.copytree(src, outs / "synthetic" / uid / "tracks")
        (pd / uid).mkdir()
        shutil.copyfile(src / "events.json", pd / uid / "events.json")
    keep = (P.PIECES, P.OUT)
    P.PIECES, P.OUT = pieces, outs
    try:
        code = X.main(["--piece", "synthetic"])
    finally:
        P.PIECES, P.OUT = keep
    rep = json.loads((pd / "mix_report.json").read_text(encoding="utf-8")) if (pd / "mix_report.json").exists() else {}
    mixd = outs / "synthetic" / "mix"
    ok = code == 0 and rep.get("pass") and list(rep["units"]) == ["i", "ii"] and rep["profile"] == "classical" \
        and all((mixd / u / "master.flac").exists() and (mixd / u / "shares" / "dump.json").exists() for u in ("i", "ii")) \
        and all((pd / f"mix_{k}_{u}.png").exists() for k in ("spectrogram", "loudness") for u in ("i", "ii")) \
        and not (mixd / "_scratch").exists()
    check("piece folder with mixer = \"stream\" (two render steps = two units): files per unit, the report and pictures in the piece folder",
          ok, f"exit {code}, units {list(rep.get('units', {}))}", "exit 0, units i and ii")
    return out


# ------------------------------------------------------------------------------------------ bench
EXTRA = [["cellos_b", "cellos", 13.0], ["choir_b", "choir", 23.0], ["horns_b", "horns", 19.0], ["violins3", "violins1", 7.0]]


class LoadSampler:
    """Once a second: the machine's CPU use and this process's share of it (the machine is shared: wall-clock
    numbers depend on what else runs, CPU time much less)."""

    def __init__(self):
        import threading
        import psutil
        self.ps = psutil
        self.me = psutil.Process()
        self.ncpu = psutil.cpu_count()
        self.total, self.mine = [], []
        self._stop = threading.Event()
        psutil.cpu_percent(None)
        self.me.cpu_percent(None)
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def _run(self):
        while not self._stop.wait(1.0):
            self.total.append(self.ps.cpu_percent(None))
            self.mine.append(self.me.cpu_percent(None) / self.ncpu)

    def stop(self) -> dict:
        self._stop.set()
        self.t.join()
        tot, mine = np.array(self.total or [0.0]), np.array(self.mine or [0.0])
        return {"logical_cpus": self.ncpu, "machine_cpu_pct_mean": float(tot.mean()),
                "this_process_cpu_pct_of_machine_mean": float(mine.mean()),
                "other_processes_cpu_pct_mean": float(np.maximum(tot - mine, 0).mean())}


def bench(a) -> int:
    """A long synthetic unit through the real thing (FLAC files, measurements, reports): peak working set, speed."""
    rss0 = X._peak_rss_mb()
    period = 110.0
    if a.tracks:                                       # a piece's renders + up to 4 offset copies, repeated every 110 s
        tracks, cfg = Path(a.tracks), X.load_config()
        have = json.loads((tracks / "tracks.json").read_text(encoding="utf-8"))["tracks"]
        tiled = {"period_s": period, "length_s": a.minutes * 60.0, "extra": [e for e in EXTRA if e[1] in have]}
        material = f"{Path(a.tracks).as_posix()} renders, tiled"
    else:                                              # 30 synthetic tracks of 110 s (+ 6 s tails), repeated every 110 s
        tracks = make_tracks(WORK / "bench_tracks", list(ORCHESTRA), period, 6.0, seed=7, rest=0.25, special=False)
        cfg = X.load_config()
        tiled = {"period_s": period, "length_s": a.minutes * 60.0}
        material = "30 synthetic tracks, tiled"
    unit = X.build_unit(cfg, tracks, "bench", events=None, tiled=tiled)
    out = WORK / f"bench_out_{a.profile}"
    shutil.rmtree(out, ignore_errors=True)
    print(f"bench: {material}: {len(unit.tracks)} tracks, {unit.n_out / SR / 60:.2f} min, profile {a.profile}, "
          f"baseline peak working set {rss0:.0f} MB", flush=True)
    mixer = X.StreamMixer([unit], a.profile, a.chunk, WORK / f"bench_scratch_{a.profile}", a.threads)
    load = LoadSampler()
    info = mixer.run(out)
    info["machine_load"] = load.stop()
    size = sum(p.stat().st_size for p in out.rglob("*.flac"))
    tot, sec = info["total"], unit.n_out / SR
    rep = info["units"]["bench"]
    row = {"material": material, "profile": a.profile, "minutes": sec / 60, "tracks": len(unit.tracks), "chunk": mixer.chunk,
           "threads": mixer.threads, "wall_s": tot["wall_s"], "cpu_s": tot["cpu_s"], "realtime_factor": tot["realtime_factor"],
           "cpu_s_per_s_of_music": tot["cpu_s"] / sec, "peak_working_set_mb": X._peak_rss_mb(), "baseline_working_set_mb": rss0,
           "passes": info["passes"], "production_phases": info["production_phases"], "machine_load": info["machine_load"], "flac_bytes": size, "flac_files": len(list(out.rglob("*.flac"))),
           "scratch_peak_bytes_per_frame": (len(unit.stems) * 16 + 16) if a.profile == "game" else 0,
           "master_lufs": rep["master"]["lufs_integrated"], "master_true_peak_dbtp": rep["master"]["true_peak_dbtp"],
           "sums": rep["sums"], "dynamics": info["dynamics"], "checks_pass": info["pass"],
           "failed_checks": [c["check"] for c in info["checks"] if not c["pass"]]}
    X.summary(info)
    for k, v in info["passes"].items():
        print(f"  {k:<28} wall {v['wall_s']:7.1f} s  CPU {v['cpu_s']:7.1f} s  ({v['music_s'] / v['wall_s']:6.1f}x real time)")
    for k, v in info["production_phases"].items():
        print(f"    production: {k:<34} wall {v['wall_s']:7.1f} s  CPU {v['cpu_s']:7.1f} s")
    print("machine load:", json.dumps(M.r2(info["machine_load"], 1)))
    path = MIX / "stream_bench.json"
    allr = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    allr[f"{'renders' if a.tracks else 'synthetic'}_{a.profile}_{a.minutes:g}min"] = M.r2(row, 4)
    X.write_json(path, dict(sorted(allr.items())))
    if not a.keep:
        shutil.rmtree(out, ignore_errors=True)
    ok = row["peak_working_set_mb"] <= 2048 and row["realtime_factor"] >= 2.0 and rep["sums"]["shares_sum_residual_db"] == X.ZERO_DB
    print(f"{'PASS' if ok else 'FAIL'}: peak working set {row['peak_working_set_mb']:.0f} MB (<= 2048), {row['realtime_factor']:.2f}x real time (>= 2), "
          f"shares - master {rep['sums']['shares_sum_residual_db']:.0f} dB; {size / 2 ** 30:.2f} GiB of FLAC in {row['flac_files']} files")
    return 0 if ok else 1


# ------------------------------------------------------------------------------------------ main
GROUPS = ["kernels", "verify", "chunks", "reference", "units", "files"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", nargs="*", help=f"groups to run ({', '.join(GROUPS)}) or `bench`; default: all")
    ap.add_argument("--profile", default="game", choices=["game", "classical"], help="bench")
    ap.add_argument("--minutes", type=float, default=32.0, help="bench")
    ap.add_argument("--tracks", help="bench: tile these renders (a piece's tracks folder) instead of the synthetic tracks")
    ap.add_argument("--chunk", type=int, help="bench")
    ap.add_argument("--threads", type=int, help="bench")
    ap.add_argument("--keep", action="store_true", help="bench: keep the FLAC files")
    a = ap.parse_args(argv)
    if a.what == ["bench"]:
        return bench(a)
    bad_names = [w for w in a.what if w not in GROUPS]
    if bad_names:
        ap.error(f"unknown group {bad_names}")
    what = a.what or GROUPS
    t_all = time.time()
    results, timings = {}, {}
    WORK.mkdir(parents=True, exist_ok=True)
    tracks_a = tracks_b = None
    if set(what) & {"chunks", "reference", "units", "files"}:
        tracks_a = make_tracks(WORK / "a" / "tracks", SMALL, 6.0, 1.0, seed=3)
        tracks_b = make_tracks(WORK / "b" / "tracks", SMALL, 5.0, 1.0, seed=4, gain_db=-10.0)
    for g in what:
        t0 = time.time()
        k0 = len(CHECKS)
        try:
            if g == "kernels":
                results[g] = kernels()
            elif g == "verify":
                results[g] = verify()
            elif g == "chunks":
                results[g] = chunks(tracks_a)
            elif g == "reference":
                print("reference: the synthetic unit vs the whole-buffer reference (the loop mixer's functions, periodic=False)", flush=True)
                results[g] = compare_with_reference(test_config(), tracks_a, "synthetic")
            elif g == "units":
                results[g] = units(tracks_a, tracks_b)
            elif g == "files":
                results[g] = files(tracks_a, tracks_b)
        except Exception as e:  # noqa: BLE001  (a crash is a failed check, and the other groups still run)
            traceback.print_exc()
            check(f"{g}: ran to the end", False, f"{type(e).__name__}: {e}", "no exception")
        timings[g] = round(time.time() - t0, 1)
        for c in CHECKS[k0:]:
            c["group"] = g
    bad = [c for c in CHECKS if not c["pass"]]
    for name, groups in (("stream_test_results.json", GROUPS),):
        if any(g in results for g in groups):
            cs = [c for c in CHECKS if c.get("group") in groups]
            X.write_json(MIX / name, M.r2({"pass": all(c["pass"] for c in cs), "results": {g: results[g] for g in groups if g in results},
                                           "checks": cs}, 6))
    shutil.rmtree(WORK, ignore_errors=True)
    print(f"\n{len(CHECKS) - len(bad)}/{len(CHECKS)} checks pass ({time.time() - t_all:.0f} s: " + ", ".join(f"{k} {v:.0f}" for k, v in timings.items()) + ")")
    for c in bad:
        print(f"  FAIL {c['check']}: {c['value']} ({c['target']})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
