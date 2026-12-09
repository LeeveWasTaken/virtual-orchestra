"""The streaming mixer: pieces that do not loop, of any length, in fixed memory. The master is, by definition, the
sum of the track shares. A piece chooses it with `mixer = "stream"` in its piece.toml (a looping piece keeps the frozen
loop mixer, mix.py).

    python music/vo.py mix <piece>                          # = python music/mix/stream_mix.py --piece <piece>
    python music/mix/stream_mix.py --tracks DIR [DIR ...] --out DIR [--config FILE] [--profile game|classical]
        [--events FILE ...] [--chunk 262144] [--threads N]  # any folders of dry renders (one unit per folder)

Signal chain (mix.py's chain for the stingers, i.e. `periodic=False`):
  dry track (x fader ride) -> channel strip (high-pass/EQ IIR, gain, seat) crossfaded into its section strips
  -> dry, hall send, stage send -> hall and stage convolution (overlap-add) -> hall return EQ -> bus EQ
  -> [game] stem compressor gain (one per stem, computed on the sum of the stem's tracks) -> bus gain
  -> [game] mono lows (zero-phase FIR, runs D samples behind) -> master EQ
  -> [game] master gain curve (glue x normalisation x true-peak limiter) | [classical] one scalar gain
  = the track's share. stem = sum of its shares (tracks by name); master = sum of the stems (config order).
Every stage is linear in the track except the two gain curves, and those multiply every track alike: the shares sum
to their stem and to the master by construction (float64, exactly).

What a piece that does not loop needed defined (spike S3, the prototype): every dry render is extended with
silence to the unit's length (longest render + hall IR + 0.5 s), so filters and the hall ring out; section strips do
not wrap (the first and the last section continue beyond the piece); the last section lasts to the end.

Units: a work is one or more units (movements; movements played attacca are ONE unit). Each unit is mixed on its
own, chunk by chunk, but every whole-piece measurement that sets a threshold or a gain is taken over the WHOLE
work (the loudness gate, the stem compressors' and the glue's thresholds, the normalisation, the classical gain),
so the movements keep their relative loudness.

Passes (S = at stem level: one hall convolution per stem; T = per track):
  game       P1 S  every unit: stems before their compressors -> scratch, their loudness -> compressor thresholds
             P2    every unit: compressors, bus gain, mono lows, master EQ on the stem files -> master before
                   master dynamics -> scratch, its loudness -> the glue's threshold
             P3    every unit: glue gain and true-peak envelope of the glued master -> scratch; then per iteration
                   the limiter on the envelope (look-ahead across chunks), loudness and true peak of the result:
                   normalisation and ceiling iterated exactly as mix.master_gain_curve does
             P4 T  every unit: production
  classical  P1 S  every unit: loudness and true peak of the master before the gain -> one gain
             P2 T  every unit: production
Production writes, while streaming, master, stems and every track's share as 24-bit FLAC (never held whole in
memory), measures what is written (stream_verify.py) and writes the reports: `shares/dump.json` (per track: file,
stem, loudness, peak; the sum residuals: the loop mixer's --dump-tracks report) and `report.json`.
The chunk size is pinned (262144): another size changes the output by FFT rounding (about -270 dB).
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import json
import os
import shutil
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

MIX = Path(__file__).resolve().parent
MUSIC = MIX.parent
ROOT = MUSIC.parent
for _p in (str(MIX), str(MUSIC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from stream_dsp import (SR, IRBank, Lane, LoudnessMeter, OlaState, Ride, SectionWeight, SideLows, StreamCompressor,  # noqa: E402
                        StreamLimiter, StreamSos, TruePeakStream, db_to_amp, gated_loudness, ola, raised_cosine)
from stream_verify import SignalStats, limiter_worst, loudness_png, spectrogram_png  # noqa: E402

import mix as M  # noqa: E402  (the frozen loop mixer, read-only: config helpers)
import mix_dsp as D  # noqa: E402
from core.dsp import pan_stereo  # noqa: E402
from core.reverb import hall_ir  # noqa: E402

CHUNK = 1 << 18
DEFAULTS = MIX / "stream_config.json"
Q24 = 8388608.0
ZERO_DB = -400.0                       # reported for a residual that is exactly zero


def log(*a):
    print(*a, flush=True)


def db(x, floor=1e-300):
    return float(10 * np.log10(max(float(x), floor)))


def res_db(e: float, ref: float) -> float:
    """Residual energy e re the reference energy, dB; ZERO_DB when it is exactly zero."""
    return ZERO_DB if e == 0 else db(e / (ref + 1e-300))


def rel(p: Path) -> str:
    try:
        return Path(p).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)


# ------------------------------------------------------------------------------------------ config
def merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(path: Path | None = None, defaults: bool = True) -> dict:
    """The mixer's defaults (stream_config.json) with a piece's own config merged over them."""
    cfg = json.loads(DEFAULTS.read_text(encoding="utf-8")) if defaults else {}
    if path is not None:
        cfg = merge(cfg, json.loads(Path(path).read_text(encoding="utf-8")))
    return cfg


def sections_seconds(meta: dict, length_s: float) -> list[dict]:
    """The unit's sections in seconds, [{name, start, end, role}], from the score's meta. Seconds only (`start_s` /
    `end_s`, which the composition kit writes, or `start` / `end`): bars and beats would need the tempo map."""
    raw = meta.get("sections")
    if isinstance(raw, dict):
        raw = [dict(v, name=k) if isinstance(v, dict) else {"name": k, "start": v[0], "end": v[1]} for k, v in raw.items()]
    items = []
    for k, s in enumerate(raw or []):
        if isinstance(s, (list, tuple)):
            s = {"name": s[0], "start": s[1], "end": s[2] if len(s) > 2 else None}
        a = b = None
        for ka, kb in (("start_s", "end_s"), ("start", "end"), ("start_seconds", "end_seconds")):
            if s.get(ka) is not None:
                a, b = float(s[ka]), (float(s[kb]) if s.get(kb) is not None else None)
                break
        if a is None:
            raise SystemExit(f"section {s.get('name', k)}: no start in seconds (start_s / end_s); the streaming mixer "
                             f"does not resolve bars or beats")
        name = str(s.get("name", f"section{k + 1}"))
        items.append({"name": name, "start": a, "end": b, "role": s.get("role") or M.role_of(name)})
    items.sort(key=lambda d: d["start"])
    for i, d in enumerate(items):
        if d["end"] is None:
            d["end"] = items[i + 1]["start"] if i + 1 < len(items) else length_s
    return items or [{"name": "whole", "start": 0.0, "end": length_s, "role": None}]


# ------------------------------------------------------------------------------------------ sources
class AudioSource:
    """A dry render (WAV or FLAC) read chunk by chunk, zeros past its end, with mix.read_track's rule for a cut
    tail: if the last 50 ms are above input.tail_cut_level_dbfs, the last tail_cut_fade s are faded (raised cosine).
    limit_s cuts the render (an excerpt; the rule then applies at the cut)."""

    def __init__(self, path: Path, icfg: dict, limit_s: float | None = None):
        self.path = Path(path)
        self.f = sf.SoundFile(str(path))
        if self.f.samplerate != SR:
            raise SystemExit(f"{path}: sample rate {self.f.samplerate} != {SR}")
        if self.f.channels > 2:
            raise SystemExit(f"{path}: {self.f.channels} channels (mono or stereo expected)")
        self.n = self.f.frames if limit_s is None else min(self.f.frames, int(round(limit_s * SR)))
        self._init_tail(icfg)

    def _raw(self, a: int, b: int) -> np.ndarray:
        if self.f.tell() != a:
            self.f.seek(a)
        x = self.f.read(b - a, dtype="float64", always_2d=True)
        return np.repeat(x, 2, axis=1) if x.shape[1] == 1 else x

    def _init_tail(self, icfg: dict) -> None:
        self.fade = None
        w = int(0.05 * SR)
        self.end_level_dbfs = db(np.mean(self.read(self.n - w, self.n) ** 2), 1e-20) if self.n >= w else -200.0
        if self.end_level_dbfs > icfg["tail_cut_level_dbfs"]:
            k = min(self.n, int(icfg["tail_cut_fade"] * SR))
            self.fade = (self.n - k, raised_cosine(k, False))
        self.tail_cut = self.fade is not None

    def _fade(self, out: np.ndarray, s0: int, a: int, b: int) -> None:
        if self.fade is not None:
            f0, r = self.fade
            fa = max(a, f0)
            if b > fa:
                out[fa - s0:b - s0] *= r[fa - f0:b - f0][:, None]

    def read(self, s0: int, s1: int) -> np.ndarray:
        out = np.zeros((s1 - s0, 2))
        a, b = max(s0, 0), min(s1, self.n)
        if b > a:
            out[a - s0:b - s0] = self._raw(a, b)
            self._fade(out, s0, a, b)
        return out

    def close(self) -> None:
        self.f.close()


class TiledSource(AudioSource):
    """A synthetic long track for load tests: copies of a render start every `period_s` (from `offset_s`),
    overlapping where the render runs past the next start, cut at `length_s`."""

    def __init__(self, path: Path, icfg: dict, period_s: float, length_s: float, offset_s: float = 0.0):
        self.path = Path(path)
        self.f = sf.SoundFile(str(path))
        self.n_raw = self.f.frames
        self.n = int(round(length_s * SR))
        self.starts = list(range(int(round(offset_s * SR)), self.n, int(round(period_s * SR))))
        self._init_tail(icfg)

    def read(self, s0: int, s1: int) -> np.ndarray:
        out = np.zeros((s1 - s0, 2))
        a, b = max(s0, 0), min(s1, self.n)
        for st in self.starts:
            ra, rb = max(a - st, 0), min(b - st, self.n_raw)
            if rb > ra:
                out[st + ra - s0:st + rb - s0] += self._raw(ra, rb)
        if b > a:
            self._fade(out, s0, a, b)
        return out


# ------------------------------------------------------------------------------------------ the unit
@dataclass
class Track:
    name: str
    inst: str
    stem: str
    settings: dict
    strips: list
    source: AudioSource
    ride: Ride | None = None

    def read(self, s0: int, s1: int) -> np.ndarray:
        x = self.source.read(s0, s1)
        if self.ride is not None and x.any():
            x *= self.ride(s0, s1)[:, None]
        return x


@dataclass
class Unit:
    """One unit of a work (a movement, or movements played attacca): its tracks in the fixed summation order
    (stems in config order, tracks by name), its sections and its length."""
    id: str
    title: str
    cfg: dict
    tracks: list
    stems: list
    sections: list
    n_out: int
    hall: IRBank
    stage: IRBank
    onsets: list | None = None
    meta: dict = field(default_factory=dict)

    def by_stem(self) -> dict:
        d = {s: [] for s in self.stems}
        for t in self.tracks:
            d[t.stem].append(t)
        return d


def rooms(cfg: dict) -> tuple[IRBank, IRBank]:
    """The work's hall and stage (one pair for every unit: the IR spectra are shared by all convolvers)."""
    hc, sc = cfg["hall"], cfg["stage"]
    return (IRBank(hall_ir(hc["rt60"], hc["predelay"], None, hc["seed"], True, hc["brightness"])),
            IRBank(D.stage_ir(sc["length"], sc["seed"], sc["taps"])))


def build_unit(cfg: dict, tracks_dir: Path, unit_id: str = "main", title: str | None = None, events: Path | None = None,
               banks: tuple | None = None, limit_s: float | None = None, only: list | None = None,
               tiled: dict | None = None) -> Unit:
    """A folder of dry renders (tracks.json + one WAV/FLAC per track, from render.py) as a unit that does not loop:
    no fold, every track zero-extended, length = longest render + hall IR + 0.5 s. Sections, stems and note onsets
    come from the render's meta and the events file. tiled = {"period_s", "length_s", "extra": [[new_name,
    of_track, offset_s], ...]} builds a synthetic long unit instead (copies of each render every period_s)."""
    tracks_dir = Path(tracks_dir)
    if not (tracks_dir / "tracks.json").exists():
        raise SystemExit(f"no renders at {tracks_dir} (tracks.json missing): run `python music/vo.py render <piece>`")
    tj = json.loads((tracks_dir / "tracks.json").read_text(encoding="utf-8"))
    meta = dict(tj.get("meta") or {})
    onsets = None
    if events is not None and Path(events).exists():
        for k, v in json.loads(Path(events).read_text(encoding="utf-8")).get("meta", {}).items():
            meta.setdefault(k, v)
        onsets = M.load_onsets(Path(events), {})
    meta_stems = M.parse_stems(meta)
    stems = list(cfg["stems"])
    order = {s: i for i, s in enumerate(stems)}
    entries = [(tr, tr, info, 0.0) for tr, info in tj["tracks"].items()]
    if tiled:
        entries += [(new, of, tj["tracks"][of], float(off)) for new, of, off in tiled.get("extra", [])]
    rides = {k: v for k, v in cfg.get("rides", {}).items() if not k.startswith("_")}
    strips_cfg = {k: v for k, v in cfg.get("section_strips", {}).items() if not k.startswith("_")}
    tracks = []
    for name, of, info, off in sorted(entries):
        if only and name not in only:
            continue
        inst = info["instrument"]
        st = M.stem_for(cfg, of, inst, meta_stems)
        if st not in order:
            raise SystemExit(f"track {name}: unknown stem {st} (stems: {stems})")
        path = tracks_dir / info["file"]
        src = (TiledSource(path, cfg["input"], tiled["period_s"], tiled["length_s"], off) if tiled
               else AudioSource(path, cfg["input"], limit_s))
        tracks.append(Track(name, inst, st, M.track_settings(cfg, of, inst), strips_cfg.get(of, []), src,
                            Ride(rides[of]) if of in rides else None))
    if not tracks:
        raise SystemExit(f"{tracks_dir}: no tracks")
    tracks.sort(key=lambda t: (order[t.stem], t.name))
    hall, stage = banks or rooms(cfg)
    longest = max(t.source.n for t in tracks)
    n_out = longest + hall.L + SR // 2
    sections = [dict(s) for s in sections_seconds(meta, longest / SR)]
    sections[-1]["end"] = 1e9                      # the last section lasts to the end of the output
    return Unit(unit_id, title or unit_id, cfg, tracks, stems, sections, n_out, hall, stage, onsets,
                {"tracks_dir": str(tracks_dir), "events": str(events) if events else None, "limit_s": limit_s,
                 "tiled": tiled, "render_seconds": longest / SR})


# ------------------------------------------------------------------------------------------ channel strip
class Front:
    """mix.place_track for a stream: the main strip and each section strip (own IIR state), crossfaded by the
    strips' weights; dry, hall send and stage send out."""

    def __init__(self, s: dict, strips: list, sections: list, xfade: float, n_total: int):
        self.main = self._strip(s)
        self.alts = []
        self.used = []
        for st in strips:
            alt = dict(s)
            alt.update({k: v for k, v in st.items() if k not in ("sections", "_doc")})
            w = SectionWeight(sections, st["sections"], xfade, n_total)
            if w.any():
                self.alts.append((self._strip(alt), w))
                self.used.append(st)

    @staticmethod
    def _strip(s: dict) -> dict:
        return {"sos": StreamSos(D.make_sos(s.get("hpf"), s.get("eq"), s.get("lpf"))), "gain": db_to_amp(s.get("gain", 0.0)),
                "pan": s.get("pan", 0.0), "width": s.get("width", 1.0),
                "send": db_to_amp(s["send"]) if s.get("send") is not None else None,
                "stage": db_to_amp(s["stage"]) if s.get("stage") is not None else None}

    def has_send(self, key: str) -> bool:
        return self.main[key] is not None or any(p[key] is not None for p, _ in self.alts)

    def idle(self) -> bool:
        return self.main["sos"].idle and all(p["sos"].idle for p, _ in self.alts)

    @staticmethod
    def _place(p: dict, x: np.ndarray) -> np.ndarray:
        x = p["sos"](x)
        x = x * p["gain"]
        return pan_stereo(x, p["pan"], p["width"])

    def __call__(self, x: np.ndarray, s0: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        if not x.any() and self.idle():
            z = np.zeros(x.shape)
            return z, z, z
        m = self.main
        y = self._place(m, x)
        hs = y * m["send"] if m["send"] is not None else np.zeros_like(y)
        ss = y * m["stage"] if m["stage"] is not None else np.zeros_like(y)
        for p, wf in self.alts:
            w = wf(s0, s0 + len(x))[:, None]
            ya = self._place(p, x)
            y = y * (1 - w) + ya * w
            hs = hs * (1 - w) + (ya * p["send"] if p["send"] is not None else 0.0) * w
            ss = ss * (1 - w) + (ya * p["stage"] if p["stage"] is not None else 0.0) * w
        return y, hs, ss


# ------------------------------------------------------------------------------------------ bus
class BusPre:
    """bus_process up to the compressor: dry + hall return (OLA, return EQ) + stage ER -> bus EQ."""

    def __init__(self, unit: Unit, bcfg: dict, hall_on: bool, stage_on: bool):
        hc = unit.cfg["hall"]
        self.hall = OlaState(unit.hall) if hall_on else None
        self.stage = OlaState(unit.stage) if stage_on else None
        self.ret = StreamSos(D.make_sos(hc.get("return_hpf"), hc.get("return_eq")))
        self.eq = StreamSos(D.make_sos(None, bcfg.get("eq")))


def bus_pre(b: BusPre, dry: np.ndarray, hs: np.ndarray, ss: np.ndarray) -> np.ndarray:
    """dry + return EQ(hall * hall send) + stage * stage send -> bus EQ (bus_process's order of additions)."""
    x = dry
    if b.hall is not None:
        x = x + b.ret(ola(b.hall, hs))
    if b.stage is not None:
        x = x + ola(b.stage, ss)
    return b.eq(x)


class Post:
    """bus_process after the compressor: x compressor gain, x bus gain, mono lows (D samples behind), master EQ."""

    def __init__(self, bcfg: dict, mcfg: dict, ml_on: bool):
        self.bus_gain = db_to_amp(bcfg.get("gain", 0.0))
        self.ml = SideLows(mcfg["mono_bass_hz"]) if ml_on else None
        self.meq = StreamSos(D.make_sos(None, mcfg.get("eq")))
        self.t = 0

    def push(self, x: np.ndarray, comp_amp: np.ndarray | None) -> tuple[int, np.ndarray]:
        if comp_amp is not None:
            x = x * comp_amp
        x = x * self.bus_gain
        if self.ml is not None:
            t0, x = self.ml.push(x)
        else:
            t0 = self.t
            self.t += len(x)
        return t0, self.meq(x)

    def flush(self) -> tuple[int, np.ndarray] | None:
        if self.ml is None:
            return None
        t0, x = self.ml.flush()
        return t0, self.meq(x)


# ------------------------------------------------------------------------------------------ files
class F64File:
    """A float64 array on disk (rows x cols), written in order and read back by row ranges. Plain file I/O (the OS
    cache holds it; nothing is mapped into the process, so it does not count against the working set)."""

    def __init__(self, path: Path, cols: int):
        self.path, self.cols = Path(path), cols
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.w = open(self.path, "wb")
        self.r = None
        self.rows = 0

    def write(self, a: np.ndarray) -> None:
        a = np.ascontiguousarray(a, dtype="<f8")
        self.w.write(a.tobytes())
        self.rows += len(a)

    def close_write(self) -> None:
        self.w.close()
        self.w = None
        self.r = open(self.path, "rb")

    def read(self, s0: int, s1: int) -> np.ndarray:
        self.r.seek(s0 * self.cols * 8)
        a = np.fromfile(self.r, dtype="<f8", count=(s1 - s0) * self.cols)
        return a.reshape(-1, self.cols) if self.cols > 1 else a

    def close(self, delete: bool = True) -> None:
        for f in (self.w, self.r):
            if f is not None:
                f.close()
        self.w = self.r = None
        if delete:
            self.path.unlink(missing_ok=True)


def quantise(x: np.ndarray) -> tuple[np.ndarray, np.ndarray | None, int]:
    """24-bit PCM as it is written: (the written values as float64, the same as left-justified int32 for libsndfile
    or None for silence, how many samples had to be clipped). Reading the FLAC back gives the first array exactly."""
    if not x.any():
        return x, None, 0
    q = x * Q24
    np.rint(q, out=q)
    clipped = 0
    if q.max() > Q24 - 1 or q.min() < -Q24:
        clipped = int(np.count_nonzero((q > Q24 - 1) | (q < -Q24)))
        np.clip(q, -Q24, Q24 - 1, out=q)
    qi = q.astype(np.int32)
    np.left_shift(qi, 8, out=qi)
    q *= 1.0 / Q24
    return q, qi, clipped


class FlacOut:
    """One unit's output files, written while the mix streams: master.flac, stems/<stem>.flac, shares/<track>.flac
    (24-bit, 48 kHz). Each file is written by one task per chunk; files appear under their final names only when
    the unit is complete (`.part` until then)."""

    def __init__(self, folder: Path, stems: list, tracks: list, level: float | None):
        self.folder = Path(folder)
        self.paths = {("master", 0): self.folder / "master.flac"}
        self.paths.update({("stem", k): self.folder / "stems" / f"{s}.flac" for k, s in enumerate(stems)})
        self.paths.update({("share", i): self.folder / "shares" / f"{t}.flac" for i, t in enumerate(tracks)})
        for d in (self.folder, self.folder / "stems", self.folder / "shares"):
            d.mkdir(parents=True, exist_ok=True)
        kw = {} if level is None else {"compression_level": float(level)}
        self.files = {k: sf.SoundFile(str(p) + ".part", "w", SR, 2, subtype="PCM_24", format="FLAC", **kw)
                      for k, p in self.paths.items()}

    def write(self, key: tuple, qi: np.ndarray | None, n: int) -> None:
        self.files[key].write(qi if qi is not None else np.zeros((n, 2), dtype=np.int32))

    def close(self, ok: bool = True) -> None:
        for k, f in self.files.items():
            f.close()
            part = Path(str(self.paths[k]) + ".part")
            if ok:
                os.replace(part, self.paths[k])
            else:
                part.unlink(missing_ok=True)
        if ok and self.files:                          # files of tracks or stems an earlier mix had and this one has not
            keep = set(self.paths.values())
            for d in ("stems", "shares"):
                for p in (self.folder / d).glob("*.flac"):
                    if p not in keep:
                        p.unlink()
        self.files = {}


# ------------------------------------------------------------------------------------------ the mixer
def _peak_rss_mb() -> float:
    try:
        import psutil
        mi = psutil.Process().memory_info()
        return float(getattr(mi, "peak_wset", getattr(mi, "rss", 0))) / 2 ** 20
    except ImportError:
        return float("nan")


class _Run:
    """One unit's state during a mix: scratch files, meters, statistics, report."""

    def __init__(self, unit: Unit, scratch: Path):
        self.u = unit
        self.dir = Path(scratch) / unit.id
        self.info: dict = {}


class StreamMixer:
    """Mix a work (a list of units sharing one config). run(out_dir) writes each unit's files into
    out_dir/<unit id>/ and returns the report; tap(unit, t0, shares, stems, master) receives every produced chunk
    in float64 (shares in unit.tracks order, stems in the order of the stems that have tracks)."""

    def __init__(self, units: list, profile: str | None = None, chunk: int | None = None, scratch: Path | None = None,
                 threads: int | None = None, log=None):
        self.units = list(units)
        self.cfg = self.units[0].cfg
        self.profile = profile or self.cfg.get("profile", "classical")
        if self.profile not in ("game", "classical"):
            raise SystemExit(f"unknown mastering profile '{self.profile}' (game | classical)")
        if len({u.id for u in self.units}) != len(self.units):
            raise SystemExit("unit ids must be unique")
        self.game = self.profile == "game"
        self.chunk = int(chunk or self.cfg.get("chunk", CHUNK))
        self.scratch = Path(scratch or MIX / "_work" / "scratch")
        self.threads = threads or min(16, os.cpu_count() or 4)
        self.pool = ThreadPoolExecutor(max_workers=self.threads)
        self.log = log or globals()["log"]
        self.stems = self.units[0].stems
        mc = self.cfg["master"]
        self.ml_on = self.game and float(mc.get("mono_bass_hz", 0) or 0) > 0
        self.passes: dict = {}
        self.phases: dict = {}
        self.runs = [_Run(u, self.scratch) for u in self.units]
        self.out_dir: Path | None = None
        self.tap = None

    # ---- helpers
    def _chunks(self, u: Unit):
        for s0 in range(0, u.n_out, self.chunk):
            yield s0, min(u.n_out, s0 + self.chunk)

    def _comp_cfg(self, stem: str) -> dict | None:
        return self.cfg["stem_bus"][stem].get("comp") if self.game else None

    def _comp(self, cfg: dict | None, thr: float | None, rms_default: float = 0.05) -> StreamCompressor | None:
        if not cfg or thr is None:
            return None
        return StreamCompressor(thr, cfg["ratio"], cfg.get("knee", 6.0), cfg["attack"], cfg["release"],
                                cfg.get("rms_time", rms_default))

    def _timed(self, name: str, fn, seconds: float):
        t0, c0 = time.perf_counter(), time.process_time()
        out = fn()
        d = self.passes.setdefault(name, {"wall_s": 0.0, "cpu_s": 0.0, "music_s": 0.0})
        d["wall_s"] += time.perf_counter() - t0
        d["cpu_s"] += time.process_time() - c0
        d["music_s"] += seconds
        d["peak_rss_mb_after"] = _peak_rss_mb()
        return out

    @contextlib.contextmanager
    def _phase(self, name: str):
        """Wall and CPU seconds of one stage of the production pass (the stages run one after another)."""
        t0, c0 = time.perf_counter(), time.process_time()
        try:
            yield
        finally:
            ph = self.phases.setdefault(name, [0.0, 0.0])
            ph[0] += time.perf_counter() - t0
            ph[1] += time.process_time() - c0

    def _progress(self, name: str, u: Unit, s1: int, state: dict) -> None:
        step = int(10 * s1 / u.n_out)
        if step > state.get("step", 0) and s1 < u.n_out:
            state["step"] = step
            self.log(f"    {name} {u.id}: {10 * step} %")

    def _fronts(self, u: Unit) -> list:
        xf = self.cfg.get("section_xfade", 1.0)
        return [Front(t.settings, t.strips, u.sections, xf, u.n_out) for t in u.tracks]

    # ---- stem-level passes (game P1 and P2, classical P1)
    def _stem_pass(self, u: Unit, name: str, comp_thr: dict | None, on_pre=None, on_master=None) -> None:
        """Tracks summed into stem buses before the rooms. comp_thr None: stop before the compressor and call
        on_pre(stem index, chunk) (from a worker thread, one stem per thread). Else run the rest of the chain and
        call on_master(t0, master chunk). Per chunk: every track's strip in parallel, then every stem (sums in track
        order, rooms, EQ, compressor, post) in parallel; the master sum in stem order."""
        idx = {t.name: i for i, t in enumerate(u.tracks)}
        groups = [[idx[t.name] for t in ts] for ts in u.by_stem().values()]
        fronts = self._fronts(u)
        buses = [BusPre(u, self.cfg["stem_bus"][st], any(fronts[i].has_send("send") for i in g),
                        any(fronts[i].has_send("stage") for i in g)) for st, g in zip(u.stems, groups)]
        posts, comps = [], []
        if comp_thr is not None:
            posts = [Post(self.cfg["stem_bus"][st], self.cfg["master"], self.ml_on) for st in u.stems]
            comps = [self._comp(self._comp_cfg(st), comp_thr.get(st)) for st in u.stems]
        prog: dict = {}
        for s0, s1 in self._chunks(u):
            fr = list(self.pool.map(lambda i: fronts[i](u.tracks[i].read(s0, s1), s0), range(len(u.tracks))))

            def stem_task(k):
                m = s1 - s0
                dry, hs, ss = np.zeros((m, 2)), np.zeros((m, 2)), np.zeros((m, 2))
                for i in groups[k]:
                    y, h, s_ = fr[i]
                    dry += y
                    hs += h
                    ss += s_
                pre = bus_pre(buses[k], dry, hs, ss)
                if comp_thr is None:
                    on_pre(k, pre)
                    return None
                amp = db_to_amp(comps[k](pre))[:, None] if comps[k] is not None else None
                return posts[k].push(pre, amp)
            outs = list(self.pool.map(stem_task, range(len(u.stems))))
            fr = None                                  # free the strips' chunks before the next read
            if comp_thr is not None:
                self._emit_master(outs, on_master)
            self._progress(name, u, s1, prog)
        if comp_thr is not None and self.ml_on:
            self._emit_master([p.flush() for p in posts], on_master)

    def _post_pass(self, u: Unit, name: str, comp_thr: dict, stem_files: list, on_master) -> None:
        """Game P2 from P1's stem files: each stem's compressor, bus gain, mono lows and master EQ (one task per
        stem); the master sum in stem order. The same arithmetic on the same float64 data as recomputing the stems."""
        posts = [Post(self.cfg["stem_bus"][st], self.cfg["master"], self.ml_on) for st in u.stems]
        comps = [self._comp(self._comp_cfg(st), comp_thr.get(st)) for st in u.stems]
        for s0, s1 in self._chunks(u):
            def stem_task(k):
                pre = stem_files[k].read(s0, s1)
                amp = db_to_amp(comps[k](pre))[:, None] if comps[k] is not None else None
                return posts[k].push(pre, amp)
            self._emit_master(list(self.pool.map(stem_task, range(len(u.stems)))), on_master)
        if self.ml_on:
            self._emit_master([p.flush() for p in posts], on_master)

    @staticmethod
    def _emit_master(outs: list, on_master) -> None:
        t0, first = outs[0]
        if len(first) == 0:
            return
        m = np.zeros(first.shape)
        for t, x in outs:
            assert t == t0 and len(x) == len(first)
            m += x
        on_master(t0, m)

    # ---- production: every track
    def _track_pass(self, r: _Run, name: str, comp_thr: dict, gain_at) -> None:
        """Per chunk: (A) every track's chain up to its stem compressor, one task per track; (B) each stem's
        compressor gain on the sum of its tracks (track order); (C) every track's post chain; then the gain, the
        shares, their sums in the fixed order, the files and the measurements (_emit)."""
        u = r.u
        tracks = u.tracks
        nt = len(tracks)
        fronts = self._fronts(u)
        r.strips_used = [f.used for f in fronts]
        buses = [BusPre(u, self.cfg["stem_bus"][t.stem], fronts[i].has_send("send"), fronts[i].has_send("stage"))
                 for i, t in enumerate(tracks)]
        posts = [Post(self.cfg["stem_bus"][t.stem], self.cfg["master"], self.ml_on) for t in tracks]
        comps = [self._comp(self._comp_cfg(st), comp_thr.get(st)) if r.groups_all[k] else None for k, st in enumerate(u.stems)]
        stem_of = [u.stems.index(t.stem) for t in tracks]
        r.comp_gr = [[0.0, 0.0, 0] for _ in u.stems]          # min gain dB, sum of gain dB, samples

        def pre_task(i, s0, s1):
            y, hs, ss = fronts[i](tracks[i].read(s0, s1), s0)
            return bus_pre(buses[i], y, hs, ss)

        def comp_task(k, pre):
            if comps[k] is None:
                return None
            stem_pre = np.zeros(pre[r.groups_all[k][0]].shape)
            for i in r.groups_all[k]:
                stem_pre += pre[i]
            g = comps[k](stem_pre)
            acc = r.comp_gr[k]
            acc[0], acc[1], acc[2] = min(acc[0], float(g.min())), acc[1] + float(g.sum()), acc[2] + len(g)
            return db_to_amp(g)[:, None]

        prog: dict = {}
        for s0, s1 in self._chunks(u):
            with self._phase("strips, rooms, bus EQ"):
                pre = list(self.pool.map(lambda i: pre_task(i, s0, s1), range(nt)))
            with self._phase("stem compressors, post chain"):
                amps = list(self.pool.map(lambda k: comp_task(k, pre), range(len(u.stems))))
                outs = list(self.pool.map(lambda i: posts[i].push(pre[i], amps[stem_of[i]]), range(nt)))
            pre = None                                 # free the pre-compressor chunks before the shares
            self._emit(r, outs, gain_at)
            self._progress(name, u, s1, prog)
        if self.ml_on:
            self._emit(r, [p.flush() for p in posts], gain_at)

    def _emit(self, r: _Run, outs: list, gain_at) -> None:
        """One produced chunk: shares = post chain x gain; stem = sum of its shares, master = sum of the stems (the
        fixed order); then, per file, the 24-bit values as written, their measurements and the write; and the sums
        again, independently, in float64 and on the written values."""
        t0, m = outs[0][0], len(outs[0][1])
        if m == 0:
            return
        assert t0 == r.next and all(t == t0 and len(x) == m for t, x in outs), (t0, r.next)
        r.next += m
        nt = len(outs)
        with self._phase("gain, shares, sums"):
            g = gain_at(t0, t0 + m)

            def share(i):
                z = outs[i][1]
                z *= g                                 # in place: every post chain returns a fresh array
                return z
            shares = list(self.pool.map(share, range(nt)))
            outs = None
            stems = []
            for grp in r.groups:
                acc = np.zeros((m, 2))
                for i in grp:
                    acc += shares[i]
                stems.append(acc)
            master = np.zeros((m, 2))
            for s in stems:
                master += s
        if self.tap is not None:
            self.tap(r.u, t0, shares, stems, master)

        def file_task(job):
            key, x, stats = job
            w, qi, clipped = quantise(x)
            stats.push(w)
            if clipped:
                r.clipped[key] = r.clipped.get(key, 0) + clipped
            if r.out is not None:
                r.out.write(key, qi, m)
            return w
        jobs = ([(("share", i), shares[i], r.share_stats[i]) for i in range(nt)]
                + [(("stem", k), stems[k], r.stem_stats[k]) for k in range(len(stems))])
        with self._phase("24-bit, measurements, FLAC"):
            futs = [self.pool.submit(file_task, j) for j in jobs]
            # the master: each accumulator its own task, the true peak in blocks (this thread is not a pool worker)
            w_master, qi, clipped = quantise(master)
            if clipped:
                r.clipped[("master", 0)] = r.clipped.get(("master", 0), 0) + clipped
            mfuts = [self.pool.submit(t) for t in r.master_stats.tasks(w_master)]
            if r.out is not None:
                mfuts.append(self.pool.submit(r.out.write, ("master", 0), qi, m))
            r.master_stats.true_peak(w_master, self.pool)
            written = [f.result() for f in futs]
            for f in mfuts:
                f.result()
        w_shares, w_stems = written[:nt], written[nt:]

        def sum_task(k):
            """Shares of stem k added again, in float64 (must equal the stem bit for bit) and as written."""
            a, b = np.zeros((m, 2)), np.zeros((m, 2))
            for i in r.groups[k]:
                a += shares[i]
                b += w_shares[i]
            return (float(np.sum((a - stems[k]) ** 2)), float(np.sum(stems[k] ** 2)),
                    float(np.sum((b - w_stems[k]) ** 2)), float(np.sum(w_stems[k] ** 2)), b)
        with self._phase("sums again (float64 and written)"):
            res = list(self.pool.map(sum_task, range(len(stems))))
            a, b, tot = np.zeros((m, 2)), np.zeros((m, 2)), np.zeros((m, 2))
            for k in range(len(stems)):
                a += stems[k]
                b += w_stems[k]
                tot += res[k][4]
                for j in range(4):
                    r.stem_res[k][j] += res[k][j]
            d = r.sums
            d["e_master"] += float(np.sum(master ** 2))
            d["e_master_written"] += float(np.sum(w_master ** 2))
            d["stems_minus_master"] += float(np.sum((a - master) ** 2))
            d["written_stems_minus_master"] += float(np.sum((b - w_master) ** 2))
            d["written_shares_minus_master"] += float(np.sum((tot - w_master) ** 2))
            d["written_shares_minus_master_peak"] = max(d["written_shares_minus_master_peak"], float(np.abs(tot - w_master).max()))
            if self.game:                              # the master the dynamics were computed on (P2) x the gain curve
                ref = r.mfile.read(t0, t0 + m) * g
                d["p4_minus_p2"] += float(np.sum((ref - master) ** 2))

    # ---- run
    def run(self, out_dir: Path | None = None, tap=None) -> dict:
        self.out_dir = Path(out_dir) if out_dir is not None else None
        self.tap = tap
        t_all, c_all = time.perf_counter(), time.process_time()
        total_s = sum(u.n_out for u in self.units) / SR
        self.log(f"streaming mix: profile {self.profile}, {len(self.units)} unit(s), {total_s:.1f} s, "
                 f"{sum(len(u.tracks) for u in self.units)} track renders, chunk {self.chunk}, {self.threads} threads")
        try:
            for r in self.runs:
                r.dir.mkdir(parents=True, exist_ok=True)
            if self.game:
                self._run_game()
            else:
                self._run_classical()
        finally:
            for r in self.runs:
                for f in ("mfile", "gfile", "efile", "lfile"):
                    if getattr(r, f, None) is not None:
                        getattr(r, f).close()
                for f in getattr(r, "sfiles", []):
                    f.close()
                if getattr(r, "out", None) is not None:
                    r.out.close(ok=False)
                shutil.rmtree(r.dir, ignore_errors=True)
                for t in r.u.tracks:
                    t.source.close()
            try:
                self.scratch.rmdir()                   # only if nothing else is in it
            except OSError:
                pass
            self.pool.shutdown()
        wall = time.perf_counter() - t_all
        info = {"profile": self.profile, "chunk": self.chunk, "threads": self.threads, "sample_rate": SR,
                "seconds": total_s, "dynamics": self.dynamics, "work": self._work_report(),
                "units": {r.u.id: r.report for r in self.runs},
                "passes": self.passes,
                "production_phases": {k: {"wall_s": v[0], "cpu_s": v[1]} for k, v in self.phases.items()},
                "total": {"wall_s": wall, "cpu_s": time.process_time() - c_all, "peak_rss_mb": _peak_rss_mb(),
                          "realtime_factor": total_s / wall}}
        checks = [c for r in self.runs for c in r.report["checks"]] + info["work"]["checks"]
        info["checks"] = checks
        info["pass"] = all(c["pass"] for c in checks)
        return info

    def _produce(self, name: str, comp_thr: dict, gain_for) -> None:
        for r in self.runs:
            u = r.u
            idx = {t.name: i for i, t in enumerate(u.tracks)}
            r.groups_all = [[idx[t.name] for t in ts] for ts in u.by_stem().values()]
            r.stem_names = [st for st, g in zip(u.stems, r.groups_all) if g]
            r.groups = [g for g in r.groups_all if g]
            r.next = 0
            r.clipped = {}
            r.sums = {k: 0.0 for k in ("e_master", "e_master_written", "stems_minus_master", "written_stems_minus_master",
                                       "written_shares_minus_master", "written_shares_minus_master_peak", "p4_minus_p2")}
            r.stem_res = [[0.0, 0.0, 0.0, 0.0] for _ in r.groups]
            r.share_stats = [SignalStats(u.n_out) for _ in u.tracks]
            r.stem_stats = [SignalStats(u.n_out, curves=True, clicks=True) for _ in r.groups]
            r.master_stats = SignalStats(u.n_out, true_peak=True, curves=True, clicks=True, full=True, sections=u.sections)
            r.out = None
            if self.out_dir is not None:
                r.folder = self.out_dir / u.id
                r.out = FlacOut(r.folder, r.stem_names, [t.name for t in u.tracks], self.cfg.get("flac_compression"))
            self._timed(name, lambda: self._track_pass(r, name, comp_thr, gain_for(r)), u.n_out / SR)
            if r.out is not None:
                r.out.close(ok=True)
                r.out = None
            r.report = self._unit_report(r)
            m = r.report["master"]
            self.log(f"  {u.id}: {u.n_out / SR:.1f} s, master {m['lufs_integrated']:.2f} LUFS, {m['true_peak_dbtp']:.2f} dBTP, "
                     f"shares - master {r.report['sums']['shares_sum_residual_db']:.0f} dB (written: "
                     f"{r.report['sums']['written_shares_sum_residual_db']:.1f} dB)")

    # ---- game profile
    def _run_game(self) -> None:
        runs, stems = self.runs, self.stems
        # P1: the stems before their compressors -> scratch, and their loudness
        for r in runs:
            u = r.u
            r.stem_meters = [LoudnessMeter() for _ in stems]
            r.stem_nonzero = [False] * len(stems)
            r.sfiles = [F64File(r.dir / f"stem_{st}.f64", 2) for st in stems]

            def on_pre(k, x, r=r):
                r.sfiles[k].write(x)
                r.stem_meters[k].push(x)
                r.stem_nonzero[k] = r.stem_nonzero[k] or bool(x.any())
            self._timed("P1 stem loudness", lambda: self._stem_pass(u, "P1", None, on_pre=on_pre), u.n_out / SR)
            for f in r.sfiles:
                f.close_write()
        thr = {}
        for k, st in enumerate(stems):
            c = self._comp_cfg(st)
            thr[st] = (gated_loudness(np.concatenate([r.stem_meters[k].blocks() for r in runs], axis=1)) + c["threshold_rel"]
                       if (c and any(r.stem_nonzero[k] for r in runs)) else None)
        for r in runs:
            r.stem_meters = None
        # P2: the master before master dynamics -> scratch, and its loudness
        for r in runs:
            u = r.u
            r.mfile = F64File(r.dir / "master_lin.f64", 2)
            r.meter_lin = LoudnessMeter()
            lane = Lane()

            def on_master(t0, m, r=r, lane=lane):
                assert t0 == r.mfile.rows
                r.mfile.write(m)
                lane.submit(r.meter_lin.push, m)

            def p2(u=u, r=r, lane=lane, on_master=on_master):
                self._post_pass(u, "P2", thr, r.sfiles, on_master)
                lane.join()
            self._timed("P2 compressed master", p2, u.n_out / SR)
            lane.close()
            r.mfile.close_write()
            for f in r.sfiles:
                f.close()
            r.sfiles = []
            assert r.mfile.rows == u.n_out
        lu_lin = gated_loudness(np.concatenate([r.meter_lin.blocks() for r in runs], axis=1))
        for r in runs:
            r.meter_lin = None
        if lu_lin <= -119.0:
            raise SystemExit("the mix is silent")
        G = self._timed("P3 master dynamics", lambda: self._master_dynamics(lu_lin), sum(u.n_out for u in self.units) / SR)
        self.dynamics["stem_comp_threshold_lufs"] = thr

        def gain_for(r):
            return lambda a, b: db_to_amp(r.gfile.read(a, b) + G + r.lfile.read(a, b))[:, None]
        self._produce("P4 production", thr, gain_for)

    def _master_dynamics(self, lu_lin: float) -> float:
        """mix.master_gain_curve(master_lin, cfg["master"], periodic=False, target) as streaming passes over every
        unit: one glue threshold, one normalisation gain and one effective ceiling for the whole work; the
        compressor's and the limiter's state machines start afresh in each unit."""
        mc = self.cfg["master"]
        lim = mc["limiter"]
        ceiling, target, gc = lim["ceiling_dbtp"], mc["target_lufs"], mc.get("glue")
        runs = self.runs
        n_all = sum(r.u.n_out for r in runs)
        g_min, g_sum = 0.0, 0.0
        meters = []
        for r in runs:
            u, n = r.u, r.u.n_out
            r.gfile = F64File(r.dir / "glue_db.f64", 1)
            r.efile = F64File(r.dir / "tp_env.f64", 1)
            comp = self._comp(gc, lu_lin + gc["threshold_rel"], 0.1) if gc else None
            meter = LoudnessMeter()
            tp = TruePeakStream(n, envelope=True)
            lo, tot = 0.0, 0.0
            lane_m, lane_t = Lane(), Lane()
            for s0, s1 in self._chunks(u):
                x = r.mfile.read(s0, s1)
                g = comp(x) if comp is not None else np.zeros(s1 - s0)
                r.gfile.write(g)
                lo, tot = min(lo, float(g.min())), tot + float(g.sum())
                x1 = self.pool.submit(lambda x=x, g=g: x * db_to_amp(g)[:, None])       # the glued master
                lane_m.submit(lambda f=x1, meter=meter: meter.push(f.result()))
                lane_t.submit(lambda f=x1, r=r, tp=tp: r.efile.write(tp.push(f.result(), self.pool)))
            for lane in (lane_m, lane_t):
                lane.join()
                lane.close()
            r.efile.write(tp.finish(self.pool))
            r.gfile.close_write()
            r.efile.close_write()
            r.glue = {"glue_gr_max_db": -lo, "glue_gr_mean_db": -tot / n}
            g_min, g_sum = min(g_min, lo), g_sum + tot
            meters.append(meter)
        G = target - gated_loudness(np.concatenate([m.blocks() for m in meters], axis=1))
        eff = ceiling - 0.05
        iters = []
        for it in range(8):
            meters, tpd = [], -400.0
            for r in runs:
                u, n = r.u, r.u.n_out
                if getattr(r, "lfile", None) is not None:
                    r.lfile.close()
                r.lfile = F64File(r.dir / "limiter_db.f64", 1)
                limiter = StreamLimiter(eff, lim["lookahead"], lim["release"], pool=self.pool)
                meter = LoudnessMeter()
                tpm = TruePeakStream(n)
                acc = {"min": 0.0, "sum": 0.0, "gt0.1": 0, "gt0.5": 0, "gt1.5": 0, "gt3": 0}
                lane_m, lane_t = Lane(), Lane()
                for s0, s1 in self._chunks(u):
                    gl = limiter(r.efile.read(s0, min(n, s1 + limiter.L - 1)), s1 - s0, G)
                    r.lfile.write(gl)
                    acc["min"] = min(acc["min"], float(gl.min()))
                    acc["sum"] += float(gl.sum())
                    for k, v in (("gt0.1", -0.1), ("gt0.5", -0.5), ("gt1.5", -1.5), ("gt3", -3.0)):
                        acc[k] += int(np.count_nonzero(gl < v))
                    x, gg = r.mfile.read(s0, s1), r.gfile.read(s0, s1)
                    y = self.pool.submit(lambda x=x, gg=gg, gl=gl, G=G: (x * db_to_amp(gg)[:, None]) * db_to_amp(G + gl)[:, None])
                    lane_m.submit(lambda f=y, meter=meter: meter.push(f.result()))
                    lane_t.submit(lambda f=y, tpm=tpm: tpm.push(f.result(), self.pool))
                for lane in (lane_m, lane_t):
                    lane.join()
                    lane.close()
                tpm.finish(self.pool)
                r.lfile.close_write()
                r.lim_acc = acc
                r.lim_tp = tpm.db()
                tpd = max(tpd, r.lim_tp)
                meters.append(meter)
            lu = gated_loudness(np.concatenate([m.blocks() for m in meters], axis=1))
            iters.append({"G": G, "ceiling": eff, "lufs": lu, "true_peak_dbtp": tpd})
            err = target - lu
            if tpd > ceiling:
                eff -= (tpd - ceiling) + 0.02
            if abs(err) < 0.02 and tpd <= ceiling:
                break
            G += err
        for r in runs:
            a, n = r.lim_acc, r.u.n_out
            r.efile.close()
            r.efile = None
            r.limiter = {"limiter_gr_max_db": -a["min"], "limiter_gr_mean_db": -a["sum"] / n,
                         "limiter_time_share_pct": {f"gr>{k[2:]}dB": 100.0 * a[k] / n for k in ("gt0.1", "gt0.5", "gt1.5", "gt3")},
                         "limiter_worst": limiter_worst(r.lfile.read, n)}
        self.dynamics = {
            "master_lin_lufs": lu_lin, "glue_gr_max_db": -g_min, "glue_gr_mean_db": -g_sum / n_all,
            "normalisation_db": float(G), "limiter_gr_max_db": max(r.limiter["limiter_gr_max_db"] for r in runs),
            "limiter_gr_mean_db": -sum(r.lim_acc["sum"] for r in runs) / n_all,
            "limiter_time_share_pct": {f"gr>{k[2:]}dB": 100.0 * sum(r.lim_acc[k] for r in runs) / n_all
                                       for k in ("gt0.1", "gt0.5", "gt1.5", "gt3")},
            "iterations": it + 1, "limiter_ceiling_dbtp": float(eff), "iteration_log": iters,
            "target_lufs": target, "ceiling_dbtp": ceiling,
            "measured_lufs": iters[-1]["lufs"], "measured_true_peak_dbtp": iters[-1]["true_peak_dbtp"]}
        d = self.dynamics
        self.log(f"  master dynamics: glue GR max {d['glue_gr_max_db']:.2f} dB, normalisation {G:+.2f} dB, limiter GR max "
                 f"{d['limiter_gr_max_db']:.2f} dB, {it + 1} iteration(s) -> {iters[-1]['lufs']:.2f} LUFS, "
                 f"{iters[-1]['true_peak_dbtp']:.2f} dBTP")
        return G

    # ---- classical profile
    def _run_classical(self) -> None:
        runs = self.runs
        thr = {st: None for st in self.stems}
        for r in runs:
            u = r.u
            r.meter_lin = LoudnessMeter()
            r.tp_lin = TruePeakStream(u.n_out)
            lanes = (Lane(), Lane())

            def on_master(t0, m, r=r, lanes=lanes):
                lanes[0].submit(r.meter_lin.push, m)
                lanes[1].submit(r.tp_lin.push, m, self.pool)

            def p1(u=u, r=r, lanes=lanes, on_master=on_master):
                self._stem_pass(u, "P1", thr, on_master=on_master)
                for lane in lanes:
                    lane.join()
                    lane.close()
                r.tp_lin.finish(self.pool)
            self._timed("P1 loudness and true peak", p1, u.n_out / SR)
        c = self.cfg.get("classical") or {}
        ceiling, target = float(c.get("ceiling_dbtp", -1.0)), c.get("target_lufs")
        lu = gated_loudness(np.concatenate([r.meter_lin.blocks() for r in runs], axis=1))
        tpd = max(r.tp_lin.db() for r in runs)
        if tpd <= -200.0:
            raise SystemExit("the mix is silent")
        G = ceiling - tpd
        bound = "true peak"
        if target is not None and float(target) - lu < G:
            G, bound = float(target) - lu, "loudness"
        self.dynamics = {"master_lin_lufs": lu, "master_lin_true_peak_dbtp": tpd, "gain_db": float(G), "bound_by": bound,
                         "ceiling_dbtp": ceiling, "target_lufs": target,
                         "units_before_gain": {r.u.id: {"lufs": r.meter_lin.finish(), "true_peak_dbtp": r.tp_lin.db()} for r in runs}}
        self.log(f"  work before the gain: {lu:.2f} LUFS, {tpd:.2f} dBTP -> one gain {G:+.2f} dB ({bound}-bound)")
        g = db_to_amp(G)
        self._produce("P2 production", thr, lambda r: (lambda a, b: g))

    # ---- reports
    def _unit_report(self, r: _Run) -> dict:
        u, ck = r.u, self.cfg.get("checks", {})
        onsets = u.onsets
        stem_of_track = {t.name: t.stem for t in u.tracks}
        ms = r.master_stats
        master = ms.result(onsets)
        t3, l3 = ms.kb.curve(3.0, 0.5)
        master["short_term_curve"] = {"t": [round(float(v), 1) for v in t3], "lufs": [round(float(v), 1) for v in l3]}
        sec_lufs = ms.kb.section_lufs()
        end_s = u.n_out / SR
        sections = {}
        for s in u.sections:
            a, b = s["start"], min(s["end"], end_s)
            sl = l3[(t3 >= a) & (t3 < b)]
            sections[s["name"]] = {"start": a, "end": b, "role": s.get("role"), "loudness_lufs": sec_lufs[s["name"]],
                                   "short_term_mean": float(np.mean(sl)) if len(sl) else None,
                                   "short_term_max": float(np.max(sl)) if len(sl) else None,
                                   "short_term_min": float(np.min(sl)) if len(sl) else None}
        stems, curves = {}, {"master": (t3, l3)}
        for k, st in enumerate(r.stem_names):
            ss = r.stem_stats[k]
            d = ss.result([o for o in onsets if stem_of_track.get(o[1]) == st] if onsets is not None else None)
            d["tracks"] = [u.tracks[i].name for i in r.groups[k]]
            acc = r.comp_gr[u.stems.index(st)]
            if acc[2]:
                d["bus_comp"] = {"gr_max_db": -acc[0], "gr_mean_db": -acc[1] / acc[2]}
            d["shares_sum_residual_db"] = res_db(r.stem_res[k][0], r.stem_res[k][1])
            d["written_shares_sum_residual_db"] = res_db(r.stem_res[k][2], r.stem_res[k][3])
            d["file"] = f"stems/{st}.flac"
            stems[st] = d
            if ss.peak > 0:
                curves[st] = ss.kb.curve(3.0, 0.5)
        tracks = {}
        for i, t in enumerate(u.tracks):
            d = r.share_stats[i].result()
            s = t.settings
            tracks[t.name] = {"file": f"shares/{t.name}.flac", "stem": t.stem, "instrument": t.inst,
                              "pan": s.get("pan"), "width": s.get("width"), "send": s.get("send"), "stage": s.get("stage"),
                              "lufs_integrated": d["lufs_integrated"], "peak_dbfs": d["peak_dbfs"],
                              "settings": {k: s.get(k) for k in ("gain", "pan", "width", "send", "stage", "hpf", "lpf")},
                              "section_strips": r.strips_used[i], "ride": t.ride.pts if t.ride else None,
                              "render": {"file": t.source.path.name, "seconds": t.source.n / SR,
                                         "end_level_dbfs": t.source.end_level_dbfs, "tail_cut": t.source.tail_cut}}
        d = r.sums
        sums = {"shares_sum_residual_db": max([res_db(x[0], x[1]) for x in r.stem_res] + [res_db(d["stems_minus_master"], d["e_master"])]),
                "stems_sum_residual_db": res_db(d["stems_minus_master"], d["e_master"]),
                "written_shares_sum_residual_db": res_db(d["written_shares_minus_master"], d["e_master_written"]),
                "written_stems_sum_residual_db": res_db(d["written_stems_minus_master"], d["e_master_written"]),
                "written_shares_sum_residual_peak_dbfs": 2 * db(d["written_shares_minus_master_peak"], 1e-20)}
        if self.game:
            sums["p4_vs_p2_master_residual_db"] = res_db(d["p4_minus_p2"], d["e_master"])
        file_names = {"master": ["master"], "stem": r.stem_names, "share": [t.name for t in u.tracks]}
        clipped = {f"{kind}:{file_names[kind][k]}": v for (kind, k), v in sorted(r.clipped.items())}
        rep = {"unit": u.id, "title": u.title, "frames": u.n_out, "seconds": u.n_out / SR, "sample_rate": SR,
               "render_seconds": u.meta.get("render_seconds"), "master": dict(master, file="master.flac"),
               "sections": sections, "stems": stems, "tracks": tracks, "sums": sums, "clipped_samples": clipped}
        if self.game:
            rep["dynamics"] = {**r.glue, **r.limiter}
        # ---- checks
        checks = []

        def check(name, ok, value, target):
            checks.append({"check": f"{u.id}: {name}", "pass": bool(ok), "value": M.r2(value), "target": target})
        cap = ck.get("max_true_peak_dbtp", -1.0) if self.game else float((self.cfg.get("classical") or {}).get("ceiling_dbtp", -1.0)) + 0.02
        check("master true peak", master["true_peak_dbtp"] <= cap, master["true_peak_dbtp"], f"<= {cap:g} dBTP")
        check("master no sample >= 0 dBFS", master["peak_dbfs"] < 0, master["peak_dbfs"], "< 0 dBFS")
        check("no file clipped", not clipped, clipped or 0, "0 samples")
        check("every sample produced", r.next == u.n_out and master["frames"] == u.n_out, r.next, f"{u.n_out} frames")
        check("shares sum to their stems and to the master (float64)", sums["shares_sum_residual_db"] == ZERO_DB,
              sums["shares_sum_residual_db"], f"exactly 0 (reported as {ZERO_DB:g} dB)")
        lim_db = ck.get("stem_residual_db", -60.0)
        check("written shares and stems sum to the written master (24-bit files)",
              max(sums["written_shares_sum_residual_db"], sums["written_stems_sum_residual_db"]) < lim_db,
              [sums["written_shares_sum_residual_db"], sums["written_stems_sum_residual_db"]], f"< {lim_db:g} dB re master")
        if self.game:
            check("production master = the master the dynamics were computed on x the gain curve",
                  sums["p4_vs_p2_master_residual_db"] < -200, sums["p4_vs_p2_master_residual_db"], "< -200 dB")
        end_cap = ck.get("end_level_dbfs", -80.0)
        check("the unit ends in silence (last 50 ms)", master["end_level_dbfs"] < end_cap, master["end_level_dbfs"], f"< {end_cap:g} dBFS")
        if onsets is not None:
            check("master isolated clicks", master["clicks"]["isolated"] == 0, master["clicks"]["isolated"], "0")
        for st, sd in stems.items():
            check(f"stem {st}: no sample >= 0 dBFS", sd["peak_dbfs"] < 0, sd["peak_dbfs"], "< 0 dBFS")
            if onsets is not None:
                check(f"stem {st}: isolated clicks", sd["clicks"]["isolated"] == 0, sd["clicks"]["isolated"], "0")
        rep["checks"] = checks
        rep["pictures"] = self._pictures(r, curves, master)
        if getattr(r, "folder", None) is not None:
            self._write_unit_files(r, rep)
        r.blocks = ms.meter.blocks() if ms.peak > 0 else None
        r.share_stats = r.stem_stats = r.master_stats = None      # free the accumulators (the spectrogram)
        return rep

    def _pictures(self, r: _Run, curves: dict, master: dict) -> dict:
        if getattr(r, "folder", None) is None:
            return {}
        u, ms = r.u, r.master_stats
        marks = [(s["start"], s["name"]) for s in u.sections]
        spec, loud = r.folder / "spectrogram.png", r.folder / "loudness.png"
        spectrogram_png(ms.spec, ms.kb.curve(0.4, 0.1), spec, seconds=u.n_out / SR, marks=marks,
                        title=f"{u.title}: master ({u.n_out / SR:.1f} s, {master['lufs_integrated']:.1f} LUFS, {self.profile})")
        loudness_png(loud, curves, u.sections, f"{u.title}: short-term loudness, master and stems")
        return {"spectrogram": spec.name, "loudness": loud.name}       # in the unit's folder

    def _write_unit_files(self, r: _Run, rep: dict) -> None:
        """shares/dump.json (the loop mixer's --dump-tracks report, for the exporter) and report.json."""
        u = r.u
        dump = {"dir": rel(r.folder / "shares"), "unit": u.id, "loop": False, "frames": u.n_out, "sample_rate": SR,
                "format": "FLAC PCM_24", "profile": self.profile, "master": "../master.flac",
                "stems": {st: {"file": f"../stems/{st}.flac", "tracks": d["tracks"]} for st, d in rep["stems"].items()},
                "tracks": {name: {k: d[k] for k in ("stem", "instrument", "pan", "width", "send", "stage", "lufs_integrated", "peak_dbfs")}
                           | {"file": f"{name}.flac"} for name, d in rep["tracks"].items()},
                "stem_sum_residual_db": {st: d["shares_sum_residual_db"] for st, d in rep["stems"].items()},
                "sum_residual_db": rep["sums"]["shares_sum_residual_db"],
                "written_stem_sum_residual_db": {st: d["written_shares_sum_residual_db"] for st, d in rep["stems"].items()},
                "written_sum_residual_db": rep["sums"]["written_shares_sum_residual_db"],
                "written_sum_residual_peak_dbfs": rep["sums"]["written_shares_sum_residual_peak_dbfs"],
                "_doc": f"sum_residual_db: the float64 shares against the master ({ZERO_DB:g} = exactly zero, by construction); "
                        "written_*: the 24-bit files against the 24-bit master (quantisation only)"}
        write_json(r.folder / "shares" / "dump.json", M.r2(dump, 4))
        write_json(r.folder / "report.json", M.r2(rep, 4))

    def _work_report(self) -> dict:
        runs, ck = self.runs, self.cfg.get("checks", {})
        blocks = [r.blocks for r in runs if r.blocks is not None]
        lu = gated_loudness(np.concatenate(blocks, axis=1)) if blocks else -120.0
        tp = max(r.report["master"]["true_peak_dbtp"] for r in runs)
        out = {"lufs_integrated": lu, "true_peak_dbtp": tp,
               "units": {r.u.id: {"lufs_integrated": r.report["master"]["lufs_integrated"],
                                  "true_peak_dbtp": r.report["master"]["true_peak_dbtp"], "seconds": r.u.n_out / SR} for r in runs}}
        checks = []
        if self.game:
            tgt, tol = self.cfg["master"]["target_lufs"], ck.get("lufs_tolerance", 0.5)
            checks.append({"check": "work: integrated loudness", "pass": bool(abs(lu - tgt) <= tol), "value": M.r2(lu),
                           "target": f"{tgt} +-{tol} LUFS"})
        else:
            c = self.cfg.get("classical") or {}
            ceiling = float(c.get("ceiling_dbtp", -1.0))
            if self.dynamics["bound_by"] == "true peak":
                checks.append({"check": "work: the loudest unit's true peak sits at the ceiling", "pass": bool(abs(tp - ceiling) <= 0.02),
                               "value": M.r2(tp, 3), "target": f"{ceiling:g} +-0.02 dBTP"})
            else:
                checks.append({"check": "work: integrated loudness at the target", "pass": bool(abs(lu - float(c["target_lufs"])) <= 0.1),
                               "value": M.r2(lu), "target": f"{c['target_lufs']} +-0.1 LUFS"})
            lin = self.dynamics["units_before_gain"]
            drift = max(abs((r.report["master"]["lufs_integrated"] - lin[r.u.id]["lufs"]) - self.dynamics["gain_db"]) for r in runs)
            checks.append({"check": "work: every unit moved by the one gain (relative loudness kept)", "pass": bool(drift < 0.01),
                           "value": M.r2(drift, 5), "target": "< 0.01 dB"})
        out["checks"] = checks
        return out


def write_json(path: Path, obj) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1) + "\n", encoding="utf-8", newline="\n")


# ------------------------------------------------------------------------------------------ a piece of the library
def piece_units(piece: dict, cfg: dict, out: Path) -> list[Unit]:
    """The units of a piece (piece.toml): `[[units]]` tables (id, title, tracks = folder under music/out/<piece>/,
    events = file in the piece folder), or else one unit per render step (id "main" for a single one)."""
    src = piece["_dir"]
    specs = []
    if piece.get("units"):
        for k, un in enumerate(piece["units"]):
            specs.append((str(un.get("id", f"unit{k + 1}")), un.get("title"), out / un.get("tracks", "tracks"),
                          src / un["events"] if un.get("events") else None))
    else:
        steps = [s for s in piece.get("steps", {}).get("render", []) if "{name}" not in s["events"]]
        for s in steps:
            uid = s.get("unit") or (Path(s["out"]).parent.as_posix().replace("/", "-") if Path(s["out"]).parent.name else "main")
            specs.append((uid, s.get("title"), out / s["out"], src / s["events"]))
    if not specs:
        raise SystemExit(f"{piece['id']}: no units (piece.toml needs [[units]] or a [[steps.render]])")
    banks = rooms(cfg)
    title = piece.get("title", piece["id"])
    return [build_unit(cfg, tracks, uid, t or (title if len(specs) == 1 else f"{title}: {uid}"), ev, banks)
            for uid, t, tracks, ev in specs]


def mix_piece(pid: str, a) -> tuple[dict, Path]:
    from core.paths import OUT, PIECES
    f = PIECES / pid / "piece.toml"
    if not f.exists():
        raise SystemExit(f"no piece '{pid}' (music/pieces/{pid}/piece.toml)")
    piece = tomllib.loads(f.read_text(encoding="utf-8"))
    piece["_dir"] = f.parent
    if piece.get("mixer") != "stream":
        raise SystemExit(f"{pid}: mixer = '{piece.get('mixer')}', not 'stream' (a looping piece is mixed by music/mix/mix.py)")
    if piece.get("loop"):
        raise SystemExit(f"{pid}: loop = true; the streaming mixer does not fold or wrap (loops use the loop mixer)")
    mc = piece.get("steps", {}).get("mix_config")
    cfg = load_config(f.parent / mc if mc else None)
    out = OUT / pid
    units = piece_units(piece, cfg, out)
    mixer = StreamMixer(units, a.profile, a.chunk, out / "mix" / "_scratch", a.threads)
    info = mixer.run(out / "mix")
    info["piece"] = pid
    # the committed report lives with the piece (the pictures beside it are git-ignored)
    paths = cfg.get("paths", {})
    for uid, rep in info["units"].items():
        suffix = "" if len(units) == 1 else f"_{uid}"
        for kind, default in (("spectrogram", f"mix_spectrogram{suffix}.png"), ("loudness", f"mix_loudness{suffix}.png")):
            dst = f.parent / str(paths.get(kind, default)).replace("{unit}", uid)
            shutil.copyfile(out / "mix" / uid / rep["pictures"][kind], dst)
            rep["pictures"][kind] = dst.name
    return info, f.parent / paths.get("report", "mix_report.json")


def summary(info: dict) -> None:
    w = info["work"]
    log(f"\nwork: {w['lufs_integrated']:.2f} LUFS integrated, true peak {w['true_peak_dbtp']:.2f} dBTP ({info['profile']})")
    for uid, rep in info["units"].items():
        m = rep["master"]
        log(f"  {uid}: {rep['seconds']:.1f} s, {m['lufs_integrated']:.2f} LUFS, TP {m['true_peak_dbtp']:.2f} dBTP, peak {m['peak_dbfs']:.2f} dBFS, "
            f"short-term max {m['short_term_max_lufs']:.1f} LUFS, centroid {m['darkness']['centroid_hz']:.0f} Hz, ends at {m['end_level_dbfs']:.0f} dBFS")
        log("    band balance (dB share): " + "  ".join(f"{k} {v:.1f}" for k, v in m["band_balance"].items()))
        for nm, d in rep["sections"].items():
            if d["short_term_mean"] is not None:
                log(f"    {nm[:28]:<28} {d['start']:7.1f}-{d['end']:7.1f} s  loudness {d['loudness_lufs']:6.1f} LUFS  "
                    f"short-term mean {d['short_term_mean']:6.1f} max {d['short_term_max']:6.1f}")
        log("    stems: " + "  ".join(f"{s} {d['lufs_integrated']:.1f}" for s, d in rep["stems"].items()))
    t = info["total"]
    log(f"time: {t['wall_s']:.0f} s for {info['seconds']:.0f} s of music = {t['realtime_factor']:.2f}x real time, "
        f"CPU {t['cpu_s']:.0f} s, peak working set {t['peak_rss_mb']:.0f} MB")
    bad = [c for c in info["checks"] if not c["pass"]]
    log(f"checks: {len(info['checks']) - len(bad)}/{len(info['checks'])} pass" + ("" if not bad else ":"))
    for c in bad:
        log(f"  FAIL {c['check']}: {c['value']} (target {c['target']})")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--piece", help="a piece of the library with mixer = \"stream\"")
    ap.add_argument("--tracks", nargs="+", help="folders of dry renders (tracks.json), one unit each")
    ap.add_argument("--events", nargs="*", default=[], help="events file per --tracks folder (sections, note onsets)")
    ap.add_argument("--config", help="mix config merged over stream_config.json")
    ap.add_argument("--out", help="output folder (with --tracks)")
    ap.add_argument("--report", help="where to write the work's report (default: <out>/report.json)")
    ap.add_argument("--profile", choices=["game", "classical"], help="default: the config's")
    ap.add_argument("--chunk", type=int, help="frames per chunk (default 262144; pinned: outputs depend on it at -270 dB)")
    ap.add_argument("--threads", type=int)
    a = ap.parse_args(argv)
    if bool(a.piece) == bool(a.tracks):
        ap.error("give --piece ID or --tracks DIR [DIR ...]")
    if a.piece:
        info, rpath = mix_piece(a.piece, a)
    else:
        if not a.out:
            ap.error("--tracks needs --out")
        cfg = load_config(Path(a.config) if a.config else None)
        banks = rooms(cfg)
        dirs = [Path(d) for d in a.tracks]
        ids = ["main"] if len(dirs) == 1 else [d.parent.name if d.name == "tracks" else d.name for d in dirs]
        units = [build_unit(cfg, d, uid, None, Path(a.events[k]) if k < len(a.events) else None, banks)
                 for k, (d, uid) in enumerate(zip(dirs, ids))]
        out = Path(a.out)
        info = StreamMixer(units, a.profile, a.chunk, out / "_scratch", a.threads).run(out)
        rpath = Path(a.report) if a.report else out / "report.json"
    write_json(rpath, M.r2(copy.deepcopy(info), 4))
    summary(info)
    log(f"report: {rel(rpath)}")
    return 0 if info["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
