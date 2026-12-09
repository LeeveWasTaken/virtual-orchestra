"""Export a piece mixed by the streaming mixer (piece.toml: mixer = "stream") for the app, in format 2.

    python music/export/stream_export.py --piece beethoven-5 [--out app/public/data] [--jobs 6]
    python music/vo.py export beethoven-5 --app                     # the same

Run it after `python music/vo.py score|render|mix <piece>`. Needs ffmpeg with libopus.

Reads   music/pieces/<id>/piece.toml (title, composer, kind, scene, units, credits), visual.json (families, display
        names, players, seat overrides, the name of the piece's motif) and every unit's events (notes, tempo and
        metre maps, sections, keys, chords, the statements of its motifs);
        music/out/<id>/mix/<unit>/master.flac, shares/<track>.flac and shares/dump.json (the mixer's report).
Writes  app/public/data/<id>/piece.v2.json            the piece (docs/formats/piece-v2.schema.json), one unit per
                                                      movement: bar and beat tables, sections, keys, chords, motif
                                                      statements, notes, envelopes
        app/public/data/<id>/audio/<unit>/<track>.packets   every track's share of the master: its Opus packets, for
                                                            the app's streaming decoder
        app/public/data/<id>/audio/<unit>/<track>.idx       one little-endian u16 size per packet (opus_stream.py)
        music/out/<id>/app_export/ogg/<unit>/<track>.ogg    the Ogg Opus files those packets come from. They are not
                                                            part of the app's data (the app never reads them); they
                                                            are the reference of `pnpm --dir app decodecheck`
        app/public/data/pieces.json                         the library index
        music/pieces/<id>/app_export_report.json            the checks and numbers (committed)

A track's share is the track as it sounds in the master (its seat, hall, the work's one gain), so the shares sum to
the master and the app's mute and solo are exact. The orchestra is the same in every unit: a track that does not
play in one (tacet: the trombones before the finale) gets a stream of silence there, marked silent in every block,
so the app seats it and never decodes it.

Chords, keys and motifs come from the unit's events as the composition kit writes them (meta.harmony, meta.key_changes,
meta.leitmotif: Score.chord(), key_change(), motif()). A chord's times are resolved by the unit's own tempo and metre
maps, the ones its bar table comes from. A motif entry names a bar, the tracks and a description; its notes are what
those tracks play from that bar to the end of its section (unit_motifs has the rule, and the optional fields that say
it exactly). A piece without them (a symphony read from an engraving) gets empty lists, as before.

Checks, per unit: the shares as written sum to the master; every Opus stream is exactly the unit (final granule -
pre-skip = frames), decodes aligned with its share and comes back with the share's level and spectrum; the decoded
tracks sum to the master in level and spectrum; every event is a note inside the unit; the bar and beat tables are
the score's own; chords lie on their bars and beats, in order; every declared statement has notes; the document is
valid against the schema. Exit status 1 when a check fails.

The codec check compares energies, not waveforms (spectrum_error): Opus keeps the level and the spectrum of a noise-
like track (a drum kit, cymbals, a string section's upper partials) and replaces the waveform of its noise, so the
waveform SNR of such a track is 12 dB where a pitched track has 24 to 34, at any bitrate worth paying for. The
waveform numbers are still measured and reported (snr_db per track, decoded_sum_residual_db per unit).

A looping piece (mixed by the frozen loop mixer) has its own exporter, app_export.py; the helpers are shared.
"""
from __future__ import annotations

import argparse
import base64
import bisect
import hashlib
import json
import re
import shutil
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

EXPORT = Path(__file__).resolve().parent
MUSIC = EXPORT.parent
for _p in (str(EXPORT), str(MUSIC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np  # noqa: E402
import scipy.fft as sfft  # noqa: E402
import soundfile as sf  # noqa: E402

from app_export import (APP_DATA, PC_NAMES, SILENT_PEAK, STREAM_BLOCK, VISUAL_KIND, chord_label, db, decode_audio,  # noqa: E402
                        encode_envelope, encode_opus, envelope_db, ffmpeg_version, log, pretty_key, rel, rnd,
                        seat_from_mix, separate_seats, shade, unit_timeline, write_json, write_pieces_index)
from core import SR  # noqa: E402
import core.paths as paths  # noqa: E402  (PIECES and OUT are read at run time: the tests point them elsewhere)
from opus_stream import PACKET_SAMPLES, demux, write_stream  # noqa: E402

PREROLL_PACKETS = 50          # spike S1: 1 s of pre-roll gives the linear decode to float rounding
MAX_LAG = 2400                # +-50 ms searched for the alignment of a decoded track


def lag_linear(ref: np.ndarray, test: np.ndarray, max_lag: int = MAX_LAG) -> float:
    """Lag of test against ref in samples (fractional), from the cross-correlation of the whole unit (channels
    summed), zero-padded to a fast FFT length so nothing wraps. 0 = aligned."""
    m, t = ref.sum(axis=1, dtype=np.float64), test[: len(ref)].sum(axis=1, dtype=np.float64)
    if not np.any(m) or not np.any(t) or len(t) != len(m):
        return 0.0
    n = sfft.next_fast_len(len(m) + max_lag + 1, real=True)
    cc = sfft.irfft(sfft.rfft(t, n, workers=-1) * np.conj(sfft.rfft(m, n, workers=-1)), n, workers=-1)
    lags = np.r_[np.arange(0, max_lag + 1), np.arange(-max_lag, 0)]
    vals = np.r_[cc[: max_lag + 1], cc[-max_lag:]]
    k = int(np.argmax(vals))
    a, b, c = (vals[k - 1] if k > 0 else vals[-1]), vals[k], vals[(k + 1) % len(vals)]
    den = a - 2 * b + c
    return float(lags[k] + (0.5 * (a - c) / den if den < 0 else 0.0))


def silence_bitmap(x: np.ndarray) -> np.ndarray:
    """One flag per STREAM_BLOCK frames: True where the block's peak is below -100 dBFS."""
    blocks = -(-len(x) // STREAM_BLOCK)
    peak = np.abs(x).max(axis=1)
    pad = np.zeros(blocks * STREAM_BLOCK, peak.dtype)
    pad[: len(peak)] = peak
    return pad.reshape(blocks, STREAM_BLOCK).max(axis=1) < SILENT_PEAK


# ------------------------------------------------------------------------------------------ the codec check
# Opus (CELT) codes each band's energy in every 20 ms frame and spends what bits are left on the shape inside the
# band; where they run out (the upper bands of anything noise-like) it fills the band with noise of the right
# energy. So a healthy decode has the share's energy in every band and frame, whatever its waveform SNR.
CODEC_BANDS = (0, 200, 400, 600, 800, 1000, 1200, 1400, 1600, 2000, 2400, 2800, 3200, 4000, 4800, 5600, 6800, 8000,
               9600, 12000, 15600, 20000)          # CELT's bands for 20 ms frames (RFC 6716), to the 20 kHz it keeps
SPEC_WIN, SPEC_HOP = 1920, 960                      # 40 ms windows every 20 ms
SPEC_RANGE_DB = 50.0                                # the cells within this of the loudest one carry the track
TRACK_SPECTRUM_DB = 1.0                             # limits (energy-weighted rms over those cells). Measured at
SUM_SPECTRUM_DB = 0.5                               # 96 kbps on the library's three pieces: 74 tracks 0.05 to 0.34 dB,
#                                                     their sums 0.17 to 0.20 dB; bursts of white noise (the test's
#                                                     cymbals, 1 dB of waveform SNR) 0.55 dB, a sum with them 0.29 dB


def band_cells(x: np.ndarray) -> np.ndarray:
    """Short-time energy of x (frames, channels) in the codec's bands: one row per window, one column per channel
    and band. Works through the audio in pieces, so a movement of any length costs the same memory."""
    count = 1 + (len(x) - SPEC_WIN) // SPEC_HOP if len(x) >= SPEC_WIN else 0
    edges = [int(round(f * SPEC_WIN / SR)) for f in CODEC_BANDS]
    out = np.zeros((count, x.shape[1], len(edges) - 1))
    win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(SPEC_WIN) / SPEC_WIN)).astype(np.float32)
    for ch in range(x.shape[1]):
        frames = np.lib.stride_tricks.sliding_window_view(x[:, ch], SPEC_WIN)[::SPEC_HOP] if count else []
        for a in range(0, count, 2048):
            p = np.abs(sfft.rfft(frames[a:a + 2048].astype(np.float32) * win, axis=1, workers=-1)) ** 2
            out[a:a + len(p), ch] = np.add.reduceat(p[:, : edges[-1]], edges[:-1], axis=1)
    return out.reshape(count, -1)


def spectrum_error(ref: np.ndarray, test: np.ndarray) -> dict | None:
    """How far test's level and spectrum are from ref's: the difference in dB of their energies per channel, band
    and 20 ms, over the cells that carry ref (within 50 dB of its loudest). rms_db weights each cell by its energy
    (a gain error of 1 dB reads 1.0; swapped channels, a missing band or another track's audio read several dB;
    a shift in time is the alignment check's business); p95_db is the unweighted 95th percentile, level_db the
    difference of the totals. None for silence."""
    a, b = band_cells(ref), band_cells(test[: len(ref)])
    if not a.size or a.shape != b.shape or a.max() <= 0:
        return None
    keep = a > a.max() * 10 ** (-SPEC_RANGE_DB / 10)
    d = np.clip(10 * np.log10((b[keep] + 1e-30) / a[keep]), -60.0, 60.0)
    w = a[keep]
    return {"rms_db": float(np.sqrt(np.sum(w * d * d) / np.sum(w))), "p95_db": float(np.percentile(np.abs(d), 95)),
            "level_db": db(b.sum() / a.sum()), "cells": int(keep.sum())}


# ------------------------------------------------------------------------------------------ chords, keys, motifs
NOTE_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
MOTIF_LEAD = 0.05            # s: a humanized note may start this much before its bar and still belong to it


class ScoreClock:
    """The unit's own clock: bar and beat to seconds by its tempo and metre maps (Contract v2: meta.tempo_map,
    meta.metre) or, for a constant tempo, meta.bpm / beats_per_bar / bars. app_export.unit_timeline reads the same
    maps for the unit's bar and beat tables; the export checks every chord against those tables."""

    def __init__(self, meta: dict):
        from core.timemap import MetreMap, TempoMap
        if meta.get("tempo_map"):
            m = meta.get("metre") or {}
            self.tempo = TempoMap.from_dict(meta["tempo_map"])
            metre = MetreMap([tuple(c) for c in m.get("changes", [[1, 4, 4]])], float(m.get("pickup_qn", 0.0)),
                             {int(k): float(v) for k, v in m.get("beat_qn", {}).items()})
            total_qn = float(meta["length_qn"])
        else:
            bpb = int(meta.get("beats_per_bar", 4))
            self.tempo, metre = TempoMap.constant(float(meta["bpm"])), MetreMap.common(bpb, 4)
            total_qn = float(meta["bars"]) * bpb
        self.bars = {b.n: b for b in metre.bars(total_qn)}

    def bar(self, n: int):
        if n not in self.bars:
            raise SystemExit(f"the score names bar {n}, but the unit has bars {min(self.bars)} to {max(self.bars)}")
        return self.bars[n]

    def qn(self, bar: int, beat: float = 0.0) -> float:
        """Quarter notes at a bar (as numbered in the score) plus counted beats of that bar's metre (0-based)."""
        b = self.bar(bar)
        return b.qn + beat * b.beat_qn

    def seconds(self, qn: float, side: str = "start") -> float:
        """side "end": the time something ending at qn stops (before a pause written there, not after it)."""
        return self.tempo.seconds(qn, side)

    def bar_end(self, bar: int) -> float:
        b = self.bar(bar)
        return self.tempo.seconds(b.qn + b.length_qn, "end")


def chord_text(chord: str) -> tuple[str, int | None]:
    """A chord symbol as the app shows it, and its root's pitch class: app_export.chord_label, plus every other
    flat or sharp before a degree and a bass written into the symbol. 'Bb7#11' -> ('B♭7♯11', 10),
    'C/Bb' -> ('C/B♭', 0), 'F6/9' -> ('F6/9', 5); a symbol without a root ('N.C.') is kept as it is."""
    if chord[:1] not in NOTE_PC:
        return chord, None
    label, pc = chord_label(chord)
    head, sep, bass = label.partition("/")
    if sep and bass[:1] in NOTE_PC:
        label = head + sep + pretty_key(bass)
    return re.sub(r"[b#](?=\d)", lambda m: "♭" if m.group(0) == "b" else "♯", label), pc


def chord_slash(h: dict, root_pc: int | None) -> str:
    """'/D' when the chord's bass (a note name, with or without its octave, or meta.harmony's bass_pc) is not its
    root; nothing otherwise."""
    m = re.match(r"[A-G][b#]?", str(h.get("bass") or ""))
    pc = h.get("bass_pc")
    if pc is None and m:
        pc = NOTE_PC[m.group(0)[0]] + {"": 0, "b": -1, "#": 1}[m.group(0)[1:]]
    if pc is None or root_pc is None or int(pc) % 12 == root_pc:
        return ""
    return "/" + (pretty_key(m.group(0)) if m else PC_NAMES[int(pc) % 12])


def unit_harmony(meta: dict, clock: ScoreClock) -> list[dict]:
    """meta.harmony (bar, beat counted from 0 in that bar's metre, length in beats, chord symbol, bass) as the
    format's chords, in order of time. Times are the clock's, so they follow tempo changes, fermatas and pauses."""
    out = []
    for h in meta.get("harmony") or []:
        q0 = clock.qn(int(h["bar"]), float(h["beat"]))
        q1 = q0 + float(h["beats"]) * clock.bar(int(h["bar"])).beat_qn
        label, root_pc = chord_text(str(h["chord"]))
        out.append({"start": rnd(clock.seconds(q0)), "end": rnd(clock.seconds(q1, "end")), "bar": int(h["bar"]),
                    "beat": h["beat"], "chord": str(h["chord"]), "label": label, "bass": pretty_key(str(h.get("bass") or "")),
                    "slash": chord_slash(h, root_pc)})
    out.sort(key=lambda c: (c["start"], c["end"]))
    return out


def unit_keys(meta: dict) -> list[dict]:
    """meta.key_changes as the format's keys. 'D minor -> Eb minor (Gm Abm)' gives the label 'D minor → E♭ minor'
    and the detail 'Gm A♭m', as in the loop exporter's; a plain key has no detail."""
    out = []
    for k in meta.get("key_changes") or []:
        main, _, detail = pretty_key(k["key"]).replace(" -> ", " → ").partition(" (")
        key = {"start": rnd(k["start_s"]), "bar": k["bar"], "label": main}
        if detail:
            key["detail"] = detail.rstrip(")")
        out.append(key)
    return out


def unit_motifs(meta: dict, cols: dict, track_ids: list[str], clock: ScoreClock, default_name: str = "") -> tuple[list[dict], list[dict]]:
    """The statements of the piece's motifs that the score declares (meta.leitmotif, what the kit's Score.motif()
    writes: bar, tracks, form = its description, key), each with its notes and its time span, in order of time.
    Also sets cols["motif"] and returns the entries that have no notes.

    An entry says where a statement begins, not how long it is. It lasts to the end of the section its bar lies in,
    or to the bar before the next statement that shares a track with it, whichever comes first; outside any section
    it lasts two bars. An entry may say it exactly: `end_bar` (the last bar) or `bars` (how many). Its notes are what
    its tracks play in those bars; its span runs from the first of them to the end of the last.
    Optional too: `name` (the idea it states: "the tune", "the fate motif"; default_name otherwise, and the app says
    "Leitmotif" for none), `kind` ("statement" unless given; the app draws statements bolder than any other kind)
    and `label` ("Statement 3" unless given: the statements of one name are counted in the order they sound)."""
    order = {t: i for i, t in enumerate(track_ids)}
    sections = meta.get("sections") or []
    entries = sorted(enumerate(meta.get("leitmotif") or []), key=lambda ke: (int(ke[1]["bar"]), ke[0]))
    first_bar, last_bar = min(clock.bars), max(clock.bars)
    starts = cols["start"]
    found, missing = [], []
    for k, (_, e) in enumerate(entries):
        b0 = int(e["bar"])
        if e.get("end_bar") is not None:
            b1 = int(e["end_bar"])
        elif e.get("bars") is not None:
            b1 = b0 + max(1, int(round(float(e["bars"])))) - 1
        else:
            sec = next((s for s in sections if s["start_bar"] <= b0 <= s["end_bar"]), None)
            b1 = int(sec["end_bar"]) if sec else b0 + 1
            later = [int(f["bar"]) for _, f in entries[k + 1:] if int(f["bar"]) > b0 and set(f["tracks"]) & set(e["tracks"])]
            if later:
                b1 = min(b1, min(later) - 1)
        b0, b1 = max(b0, first_bar), min(max(b1, b0), last_bar)
        t0, t1 = clock.seconds(clock.qn(b0)) - MOTIF_LEAD, clock.bar_end(b1) - MOTIF_LEAD
        lanes = {order[t] for t in e["tracks"] if t in order}
        ids = [i for i in range(bisect.bisect_left(starts, t0), bisect.bisect_left(starts, t1)) if cols["track"][i] in lanes]
        if not ids:
            missing.append({"bar": b0, "tracks": list(e["tracks"])})
            continue
        playing = {cols["track"][i] for i in ids}
        found.append({"kind": str(e.get("kind") or "statement"), "label": str(e.get("label") or ""),
                      "name": str(e.get("name") or default_name or ""), "bar": b0, "key": pretty_key(str(e.get("key") or "")),
                      "form": pretty_key(str(e.get("form") or "")), "tracks": [t for t in e["tracks"] if order.get(t) in playing],
                      "start": rnd(min(starts[i] for i in ids), 5), "end": rnd(max(starts[i] + cols["duration"][i] for i in ids), 5),
                      "notes": [cols["id"][i] for i in ids]})
    found.sort(key=lambda m: m["start"])
    counts: dict = {}
    for k, m in enumerate(found):
        counts[m["kind"], m["name"]] = n = counts.get((m["kind"], m["name"]), 0) + 1
        if not m["label"]:
            m["label"] = f"Statement {n}" if m["kind"] == "statement" else m["kind"].capitalize()
        if not m["name"]:
            del m["name"]
        for i in m["notes"]:                                   # a note two statements share belongs to the earlier one
            if cols["motif"][i] < 0:
                cols["motif"][i] = k
    return found, missing


def note_columns(events: list[dict], order: dict, arts: list[str], exprs: list, expr_key: dict) -> dict:
    """The unit's notes as columns in a fixed order (start, track order, pitch, duration). Articulations and
    expression curves index the piece's tables, which grow as the units are read. ids: the position in this order,
    stable as long as the source gives the same events."""
    evs = sorted(events, key=lambda e: (round(e["start"], 6), order[e["track"]], e["pitch"], e["duration"]))
    cols = {k: [] for k in ("id", "track", "pitch", "start", "duration", "velocity", "articulation", "expr", "motif", "cell")}
    for i, e in enumerate(evs):
        ex = -1
        if e.get("expr"):
            k = json.dumps(rnd(e["expr"], 4))
            if k not in expr_key:
                expr_key[k] = len(exprs)
                exprs.append(rnd(e["expr"], 4))
            ex = expr_key[k]
        cols["id"].append(i)
        cols["track"].append(order[e["track"]])
        cols["pitch"].append(rnd(e["pitch"], 3))
        cols["start"].append(rnd(e["start"], 5))
        cols["duration"].append(rnd(e["duration"], 5))
        cols["velocity"].append(rnd(e["velocity"], 2))
        cols["articulation"].append(arts.index(e.get("articulation", "sustain")))
        cols["expr"].append(ex)
        cols["motif"].append(-1)
        cols["cell"].append(-1)
    return cols


def unit_specs(piece: dict, src: Path, out: Path) -> list[dict]:
    """The piece's units as the mixer sees them (stream_mix.piece_units): `[[units]]` tables, or one per render step."""
    specs = []
    if piece.get("units"):
        for k, un in enumerate(piece["units"]):
            if not un.get("events"):
                raise SystemExit(f"{piece['id']}: unit {un.get('id', k + 1)} has no events file in piece.toml")
            specs.append({"id": str(un.get("id", f"unit{k + 1}")), "title": un.get("title"), "key": un.get("key"),
                          "events": src / un["events"], "attacca": bool(un.get("attacca_next", False))})
    else:
        for s in [s for s in piece.get("steps", {}).get("render", []) if "{name}" not in s["events"]]:
            parent = Path(s["out"]).parent
            specs.append({"id": s.get("unit") or (parent.as_posix().replace("/", "-") if parent.name else "main"),
                          "title": s.get("title"), "key": None, "events": src / s["events"], "attacca": False})
    if not specs:
        raise SystemExit(f"{piece['id']}: no units (piece.toml needs [[units]] or a [[steps.render]])")
    for sp in specs:
        sp["mix"] = out / "mix" / sp["id"]
        if not (sp["mix"] / "shares" / "dump.json").exists():
            raise SystemExit(f"{piece['id']}: unit {sp['id']} is not mixed ({rel(sp['mix'])}): run `python music/vo.py mix {piece['id']}`")
        if not sp["events"].exists():
            raise SystemExit(f"{piece['id']}: no events at {rel(sp['events'])}: run `python music/vo.py score {piece['id']}`")
    return specs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--piece", required=True, help="a piece folder in music/pieces/ with mixer = \"stream\"")
    ap.add_argument("--out", default=str(APP_DATA), help="the app's data folder (default app/public/data)")
    ap.add_argument("--jobs", type=int, default=6, help="Opus encoders running at once")
    a = ap.parse_args(argv)
    t_start = time.time()
    src = paths.PIECES / a.piece
    if not (src / "piece.toml").exists():
        raise SystemExit(f"no piece '{a.piece}' (music/pieces/{a.piece}/piece.toml)")
    piece = tomllib.loads((src / "piece.toml").read_text(encoding="utf-8"))
    if piece.get("mixer") != "stream":
        raise SystemExit(f"{a.piece}: mixer = '{piece.get('mixer')}'; this exporter is for the streaming mixer (a looping piece: app_export.py)")
    if not (src / "visual.json").exists():
        raise SystemExit(f"{a.piece}: no visual.json (families, tracks, seat_rules, audio)")
    vis = json.loads((src / "visual.json").read_text(encoding="utf-8"))
    specs = unit_specs(piece, src, paths.OUT / a.piece)
    checks: list[dict] = []

    def check(name, ok, value, target):
        checks.append({"check": name, "pass": bool(ok), "value": rnd(value, 3), "target": target})
        if not ok:
            log(f"  FAIL {name}: {value} (target {target})")

    # ---- what every unit shares: the orchestra, its seats and colours
    for sp in specs:
        sp["dump"] = json.loads((sp["mix"] / "shares" / "dump.json").read_text(encoding="utf-8"))
        sp["data"] = json.loads(sp["events"].read_text(encoding="utf-8"))
    tv, fam = vis["tracks"], vis["families"]
    used = sorted({e["track"] for sp in specs for e in sp["data"]["events"]})
    mixed = sorted({t for sp in specs for t in sp["dump"]["tracks"]})
    missing = [t for t in mixed if t not in tv]
    if missing:
        raise SystemExit(f"tracks without an entry in {rel(src / 'visual.json')}: {missing}")
    check("every track with notes is mixed in the unit it plays in",
          all(e["track"] in sp["dump"]["tracks"] for sp in specs for e in sp["data"]["events"]), used, mixed)
    vis_order = list(tv)
    track_ids = sorted(mixed, key=lambda t: (fam[tv[t]["family"]]["order"], vis_order.index(t)))
    order = {t: i for i, t in enumerate(track_ids)}
    first = {t: next(sp["dump"]["tracks"][t] for sp in specs if t in sp["dump"]["tracks"]) for t in track_ids}
    check("a track has the same seat (pan, send, width) and stem in every unit",
          all(sp["dump"]["tracks"][t][k] == first[t][k] for sp in specs for t in sp["dump"]["tracks"]
              for k in ("pan", "send", "width", "stem", "instrument")), True, True)
    rules = vis["seat_rules"]
    seats = {t: seat_from_mix(first[t]["pan"], first[t]["send"], rules, tv[t].get("seat")) for t in track_ids}
    sweeps = separate_seats(seats, rules["min_distance"])
    colours = {}
    for f in fam:
        members = sorted([t for t in track_ids if tv[t]["family"] == f], key=lambda t: (seats[t]["x"], t))
        for k, t in enumerate(members):
            colours[t] = shade(fam[f]["colour"], k, len(members))

    piece_dir = Path(a.out) / a.piece
    audio_root = piece_dir / "audio"
    ogg_root = paths.OUT / a.piece / "app_export" / "ogg"
    for folder in (audio_root, ogg_root):
        if folder.exists():
            shutil.rmtree(folder)
    kbps = int(vis["audio"]["bitrate_kbps"])
    hop = SR // int(vis["audio"]["envelope_hz"])
    floor = float(vis["audio"]["envelope_floor_db"])

    # ---- tacet: a track of the orchestra that does not play in a unit (the trombones before the finale) still sits
    # on the stage. It gets a stream of silence there, so every unit has the same tracks (the format's rule) and the
    # app never decodes it (every block is in the silence bitmap).
    work = paths.OUT / a.piece / "app_export"
    for sp in specs:
        sp["tacet"] = [t for t in track_ids if t not in sp["dump"]["tracks"]]
        if sp["tacet"]:
            work.mkdir(parents=True, exist_ok=True)
            sp["silence"] = work / f"silence_{sp['id']}.wav"
            sf.write(str(sp["silence"]), np.zeros((int(sp["dump"]["frames"]), 2), np.int16), SR, subtype="PCM_16")

    # ---- encode every share (ffmpeg processes side by side), then measure unit by unit
    t_enc = time.time()
    jobs = [(sp["mix"] / "shares" / sp["dump"]["tracks"][t]["file"], ogg_root / sp["id"] / f"{t}.ogg")
            for sp in specs for t in sorted(sp["dump"]["tracks"])]
    jobs += [(sp["silence"], ogg_root / sp["id"] / f"{t}.ogg") for sp in specs for t in sp["tacet"]]
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        list(pool.map(lambda j: encode_opus(j[0], j[1], kbps), jobs))
    log(f"encoded {len(jobs)} tracks at {kbps} kbps in {time.time() - t_enc:.0f} s"
        + "".join(f"; {sp['id']}: tacet {', '.join(sp['tacet'])}" for sp in specs if sp["tacet"]))

    arts = sorted({e.get("articulation", "sustain") for sp in specs for e in sp["data"]["events"]})
    exprs: list = []
    expr_key: dict[str, int] = {}
    units, unit_reports = [], {}
    pitch_range = {t: [1e9, -1e9] for t in track_ids}
    loud = {t: [0.0, 0.0, -1e9] for t in track_ids}           # energy x frames, frames, peak
    for sp in specs:
        uid, dump, meta = sp["id"], sp["dump"], sp["data"]["meta"]
        N = int(dump["frames"])
        audio_dir = audio_root / uid
        audio_dir.mkdir(parents=True, exist_ok=True)
        master, msr = sf.read(str(sp["mix"] / "master.flac"), dtype="float64", always_2d=True)
        check(f"{uid}: master length = the unit's frames", len(master) == N and msr == SR, len(master), N)
        share_sum = np.zeros((N, 2))
        decoded_sum = np.zeros((N, 2))
        err_energy = 0.0                                      # the tracks' own waveform errors, added up
        envelopes, streams, per_track = {}, {}, {}
        for tr in sorted(dump["tracks"]) + sp["tacet"]:
            tacet = tr in sp["tacet"]
            if tacet:
                info = {"stem": first[tr]["stem"], "lufs_integrated": None, "peak_dbfs": None}
                x = np.zeros((N, 2), np.float32)
            else:
                info = dump["tracks"][tr]
                x, xsr = sf.read(str(sp["mix"] / "shares" / info["file"]), dtype="float32", always_2d=True)
                if len(x) != N or xsr != SR:
                    raise SystemExit(f"{uid}/{tr}: share has {len(x)} frames at {xsr} Hz, expected {N} at {SR}")
                share_sum += x
            env = envelope_db(x, hop)
            envelopes[tr] = encode_envelope(env, floor)
            ogg = ogg_root / uid / f"{tr}.ogg"
            y = decode_audio(ogg)
            n_ok = len(y) == N
            lag = lag_linear(x, y) if n_ok else None
            k = min(len(y), N)
            err = y[:k].astype(np.float64) - x[:k]
            snr = None if tacet else db(np.sum(x.astype(np.float64) ** 2) / (np.sum(err ** 2) + 1e-30))
            spec = None if tacet or not n_ok else spectrum_error(x, y)
            err_energy += float(np.sum(err ** 2))
            if tacet:
                check(f"{uid}/{tr}: tacet, its stream decodes to silence", float(np.abs(y).max(initial=0.0)) < SILENT_PEAK,
                      float(np.abs(y).max(initial=0.0)), "< -100 dBFS")
            decoded_sum[:k] += y[:k]
            st = demux(ogg)
            write_stream(st, audio_dir / f"{tr}.packets", audio_dir / f"{tr}.idx")
            silent = silence_bitmap(x)
            streams[tr] = {"packets": f"audio/{uid}/{tr}.packets",
                           "index": f"audio/{uid}/{tr}.idx", "packetCount": len(st["sizes"]),
                           "packetSamples": PACKET_SAMPLES, "preSkip": st["pre_skip"], "finalGranule": st["final"],
                           "opusHead": base64.b64encode(st["head"]).decode("ascii"),
                           "silence": base64.b64encode(np.packbits(silent, bitorder="little").tobytes()).decode("ascii"),
                           "silentBlocks": int(silent.sum()), "bytes": sum(st["sizes"])}
            check(f"{uid}/{tr}: packet stream = the unit ({len(st['sizes'])} x 960 samples after a {st['pre_skip']} pre-skip)",
                  st["packet_samples"] == [PACKET_SAMPLES] and st["final"] - st["pre_skip"] == N, [st["final"], st["pre_skip"]], N)
            check(f"{uid}/{tr}: decoded length = the unit", n_ok, len(y), N)
            # Opus' encoder input has a DC-reject high-pass: low, tonal tracks come back with a phase lead of a few
            # samples. A real timing error (priming, pre-skip) would be 312 samples or more.
            check(f"{uid}/{tr}: decoded audio aligned with the share", lag is not None and abs(lag) < SR * 0.0005, lag,
                  "|lag| < 24 samples (0.5 ms)")
            if not tacet:
                # the codec check, fair to noise: the share's energy per channel, band and 20 ms comes back
                check(f"{uid}/{tr}: decoded level and spectrum = the share's (band energies per 20 ms, weighted rms)",
                      spec is not None and spec["rms_db"] < TRACK_SPECTRUM_DB, spec["rms_db"] if spec else None,
                      f"< {TRACK_SPECTRUM_DB} dB")
            lufs, peak = info.get("lufs_integrated"), info.get("peak_dbfs")
            if isinstance(lufs, (int, float)) and np.isfinite(lufs):
                loud[tr][0] += N * 10 ** (lufs / 10)
            loud[tr][1] += N
            if isinstance(peak, (int, float)) and np.isfinite(peak):
                loud[tr][2] = max(loud[tr][2], peak)
            active = float(np.mean(env > -90.0))
            per_track[tr] = {"stem": info["stem"], "lufs": lufs, "peak_dbfs": peak, "ogg_bytes": ogg.stat().st_size,
                             "stream_bytes": sum(st["sizes"]) + 2 * len(st["sizes"]), "packets": len(st["sizes"]),
                             "silent_blocks": int(silent.sum()), "decoded_samples": len(y), "lag_samples": lag,
                             "snr_db": snr, "spectrum_rms_db": spec and spec["rms_db"], "spectrum_p95_db": spec and spec["p95_db"],
                             "level_db": spec and spec["level_db"], "active_share_above_-90dB": active,
                             "sha256": hashlib.sha256(ogg.read_bytes()).hexdigest()[:16]}
            if tacet:
                per_track[tr]["tacet"] = True
                log(f"  {uid} {tr:<14} {info['stem']:<10} tacet: {ogg.stat().st_size / 1024:.0f} KiB of silence")
            else:
                log(f"  {uid} {tr:<14} {info['stem']:<10} {lufs if lufs is not None else float('nan'):6.1f} LUFS  "
                    f"{ogg.stat().st_size / 1024:7.0f} KiB  SNR {snr:5.1f} dB  spectrum {spec['rms_db'] if spec else float('nan'):.2f} dB  "
                    f"lag {lag if lag is not None else float('nan'):+.2f}  "
                    f"active {100 * active:5.1f} %  silent blocks {int(silent.sum())}")
            del x, y, err
        e_master = float(np.mean(master ** 2)) + 1e-30
        res_shares = db(np.mean((share_sum - master) ** 2) / e_master)
        check(f"{uid}: the shares as written (24-bit) sum to the master (residual re master RMS)", res_shares < -100,
              res_shares, "< -100 dB")
        # The waveform residual of the decoded sum is the codec's noise: the tracks' own errors added up (they are
        # uncorrelated). It is reported, not judged: it follows how noise-like the tracks are and how loud they sit
        # in the mix (a drum kit at 96 kbps: 12 dB SNR), not how well the export went. Judged is what the codec
        # keeps: the level and the spectrum of the sum against the master's.
        res_dec = db(np.mean((decoded_sum - master) ** 2) / e_master)
        res_tracks = db(err_energy / (e_master * N * 2))
        spec_sum = spectrum_error(master, decoded_sum)
        check(f"{uid}: decoded tracks sum to the master (level and spectrum: band energies per 20 ms, weighted rms)",
              spec_sum is not None and spec_sum["rms_db"] < SUM_SPECTRUM_DB, spec_sum["rms_db"] if spec_sum else None,
              f"< {SUM_SPECTRUM_DB} dB")
        check(f"{uid}: decoded sum has the master's level", spec_sum is not None and abs(spec_sum["level_db"]) < 0.1,
              spec_sum["level_db"] if spec_sum else None, "|difference| < 0.1 dB")
        lag_sum = lag_linear(master, decoded_sum)
        check(f"{uid}: decoded sum aligned with the master", abs(lag_sum) < 0.5, lag_sum, "|lag| < 0.5 samples")
        overview = envelope_db(master, SR // 4)
        rep_file = sp["mix"] / "report.json"
        master_lufs = (json.loads(rep_file.read_text(encoding="utf-8")).get("master", {}).get("lufs_integrated")
                       if rep_file.exists() else None)
        del share_sum, decoded_sum

        # ---- the unit's music
        events = sp["data"]["events"]
        cols = note_columns(events, order, arts, exprs, expr_key)
        length = N / SR
        check(f"{uid}: every event exported as a note", len(cols["start"]) == len(events), len(cols["start"]), len(events))
        last_end = max(s + d for s, d in zip(cols["start"], cols["duration"])) if events else 0.0
        check(f"{uid}: every note starts and ends inside the unit", (min(cols["start"]) >= 0 if events else True)
              and last_end <= length, last_end, f"<= {length:.3f} s")
        for e in events:
            r = pitch_range[e["track"]]
            r[0], r[1] = min(r[0], float(e["pitch"])), max(r[1], float(e["pitch"]))
        tl = unit_timeline(meta)
        own = meta.get("timeline")
        if own:
            same = (own["bars"]["n"] == tl["bars"]["n"] and len(own["beats"]["t"]) == len(tl["beats"]["t"])
                    and max(abs(p - q) for p, q in zip(own["bars"]["t"], tl["bars"]["t"])) < 1e-6
                    and max(abs(p - q) for p, q in zip(own["beats"]["t"], tl["beats"]["t"])) < 1e-6)
            check(f"{uid}: bar and beat tables = the score's own (meta.timeline)", same, len(tl["bars"]["t"]), len(own["bars"]["t"]))
        bt = tl["bars"]["t"]
        check(f"{uid}: bars rise and the music ends inside the unit", all(q > p for p, q in zip(bt, bt[1:]))
              and tl["end"] <= length, [len(bt), tl["end"]], f"rising, end <= {length:.3f} s")
        sections = [{"name": s["name"], "letter": s.get("letter", ""), "title": s.get("title", s["name"]), "role": s.get("role"),
                     "start": rnd(s["start_s"]), "end": rnd(s["end_s"]), "startBar": s["start_bar"], "endBar": s["end_bar"]}
                    for s in meta.get("sections", [])]
        keys = unit_keys(meta)
        clock = ScoreClock(meta)
        harmony = unit_harmony(meta, clock)
        motifs, no_notes = unit_motifs(meta, cols, track_ids, clock, str(vis.get("motif_name") or ""))
        if harmony:
            ends = [c["end"] for c in harmony]
            check(f"{uid}: chords in order, none longer than to the next, all inside the music",
                  all(0 <= c["start"] < c["end"] <= tl["end"] + 1e-4 for c in harmony)
                  and all(p <= c["start"] + 1e-4 for p, c in zip(ends, harmony[1:])), [harmony[0]["start"], ends[-1]],
                  f"rising, 0 to {tl['end']:.3f} s")
            # a chord on a counted beat must stand on that beat of the unit's beat table, any other inside its bar
            row = {n: k for k, n in enumerate(tl["bars"]["n"])}
            beat0 = {}
            for k, b in enumerate(tl["beats"]["bar"]):
                beat0.setdefault(b, k)
            off = []
            for c in harmony:
                r, beat = row[c["bar"]], float(c["beat"])
                nxt = bt[r + 1] if r + 1 < len(bt) else tl["end"]
                on_beat = beat == int(beat) and beat0[r] + int(beat) < len(tl["beats"]["t"]) and tl["beats"]["bar"][beat0[r] + int(beat)] == r
                ok = abs(c["start"] - tl["beats"]["t"][beat0[r] + int(beat)]) < 2e-4 if on_beat else bt[r] - 1e-4 <= c["start"] < nxt
                if not ok:
                    off.append([c["bar"], c["beat"], c["start"]])
            check(f"{uid}: every chord starts on its bar and beat of the unit's tables", not off, off[:3] or len(harmony), "all")
            own = [h for h in meta["harmony"] if "start_s" in h and "end_s" in h]
            if own:                                       # the kit resolves them too (Score.meta): the same times
                theirs = sorted((h["start_s"], h["end_s"]) for h in own)
                worst = max(max(abs(c["start"] - a), abs(c["end"] - b)) for c, (a, b) in zip(harmony, theirs)) if len(own) == len(harmony) else 1e9
                check(f"{uid}: chord times = the score's own (meta.harmony start_s, end_s)", worst < 2e-4, worst, "< 0.0002 s")
        if meta.get("leitmotif"):
            check(f"{uid}: every declared motif statement has notes", not no_notes, no_notes[:3] or len(motifs), len(meta["leitmotif"]))
            check(f"{uid}: motif statements inside the unit, their notes on their tracks",
                  all(0 <= m["start"] < m["end"] <= length and m["tracks"] and
                      {track_ids[cols["track"][i]] for i in m["notes"]} == set(m["tracks"]) for m in motifs),
                  [[m["bar"], m["start"], m["end"], len(m["notes"])] for m in motifs][:8], "all")
        for tr in sorted(envelopes):
            check(f"{uid}/{tr}: envelope frames = the unit", len(base64.b64decode(envelopes[tr])) == N // hop,
                  len(base64.b64decode(envelopes[tr])), N // hop)
        unit = {"id": uid, "title": sp["title"] or meta.get("title") or uid, "frames": N, "length": length,
                "timeline": tl, "sections": sections, "keys": keys, "harmony": harmony, "motifs": motifs, "notes": cols,
                "audio": {"codec": "opus", "blockFrames": STREAM_BLOCK, "prerollPackets": PREROLL_PACKETS, "tracks": streams},
                "envelopes": {"hz": int(vis["audio"]["envelope_hz"]), "floorDb": floor, "tracks": envelopes},
                "overview": {"hz": 4, "db": [rnd(v, 1) for v in overview]}}
        if sp["attacca"]:
            unit["attaccaNext"] = True
        units.append(unit)
        unit_reports[uid] = {"frames": N, "seconds": rnd(length, 3), "music_seconds": rnd(tl["end"], 3), "notes": len(events),
                             "bars": len(bt), "sections": len(sections), "keys": len(keys), "chords": len(harmony),
                             "motifs": [{"label": m["label"], "name": m.get("name", ""), "bar": m["bar"], "tracks": m["tracks"],
                                         "start": m["start"], "end": m["end"], "notes": len(m["notes"])} for m in motifs],
                             "master_lufs": master_lufs,
                             "mixer_written_shares_sum_residual_db": dump.get("written_sum_residual_db"),
                             "shares_sum_residual_db": res_shares, "decoded_sum_residual_db": res_dec,
                             "tracks_own_errors_sum_db": res_tracks,
                             "decoded_sum_spectrum_rms_db": spec_sum and spec_sum["rms_db"],
                             "decoded_sum_spectrum_p95_db": spec_sum and spec_sum["p95_db"],
                             "decoded_sum_level_db": spec_sum and spec_sum["level_db"],
                             "decoded_sum_lag_samples": lag_sum, "tracks": per_track}
        del master

    # ---- the piece
    tracks = []
    for t in track_ids:
        d = first[t]
        lo, hi = pitch_range[t]
        e, n, peak = loud[t]
        entry = {"id": t, "name": tv[t]["name"], "short": tv[t]["short"], "instrument": d["instrument"],
                 "family": tv[t]["family"], "colour": colours[t], "stem": d["stem"], "players": int(tv[t]["players"]),
                 "pitched": t not in vis.get("unpitched", []), "pitchRange": [lo, hi] if hi >= lo else [60.0, 60.0],
                 "keymap": vis.get("keymaps", {}).get(t), "seat": rnd({**seats[t], "width": d["width"]}, 4),
                 "visual": tv[t].get("visual") or VISUAL_KIND.get(d["instrument"], "section")}
        if e > 0 and n > 0:                # the units' integrated loudness, averaged by energy over their lengths
            entry["lufs"] = rnd(10 * np.log10(e / n), 2)
        if peak > -1e8:
            entry["peakDb"] = rnd(peak, 2)
        tracks.append(entry)
    stem_ids = list(dict.fromkeys(s for sp in specs for s in sp["dump"].get("stems", {})))
    stem_ids += [s for s in dict.fromkeys(first[t]["stem"] for t in track_ids) if s not in stem_ids]
    stems = [{"id": s, "label": vis.get("stem_labels", {}).get(s, s.capitalize()), "fade": None,
              "tracks": [t for t in track_ids if first[t]["stem"] == s]} for s in stem_ids]
    stems = [s for s in stems if s["tracks"]]
    doc = {"format": 2, "id": a.piece, "title": piece.get("title", a.piece), "subtitle": piece.get("subtitle", ""),
           "composer": piece.get("composer", ""), "kind": piece.get("kind", "original"), "version": str(piece.get("version", "")),
           "source": piece.get("source", ""),
           "credits": [{"what": c["what"], "source": c["source"], "licence": c["licence"]} for c in piece.get("credits", [])],
           "loop": bool(piece.get("loop", False)), "sampleRate": SR, "scene": piece.get("scene", "hall"),
           "key": pretty_key(piece.get("key", "")),
           "families": [{"id": f, "label": v["label"], "colour": v["colour"], "order": v["order"]} for f, v in
                        sorted(fam.items(), key=lambda kv: kv[1]["order"]) if any(tv[t]["family"] == f for t in track_ids)],
           "tracks": tracks, "stems": stems, "articulations": arts, "exprCurves": exprs, "units": units}
    from core.schema import load_schema, validate
    errs = validate(doc, load_schema("piece-v2"))
    check("piece.v2.json valid against docs/formats/piece-v2.schema.json", not errs, errs[:3] or "valid", "valid")
    write_json(piece_dir / "piece.v2.json", doc, compact=True)
    write_pieces_index(Path(a.out))

    total_bytes = sum(p.stat().st_size for p in piece_dir.rglob("*") if p.is_file())
    ogg_bytes = sum(t["ogg_bytes"] for u in unit_reports.values() for t in u["tracks"].values())
    stream_bytes = sum(t["stream_bytes"] for u in unit_reports.values() for t in u["tracks"].values())
    report = {"pass": all(c["pass"] for c in checks), "ffmpeg": ffmpeg_version(), "codec": f"Opus {kbps} kbps VBR (libopus, bit-exact)",
              "sample_rate": SR, "data_dir": rel(piece_dir), "data_bytes": total_bytes, "ogg_bytes": ogg_bytes,
              "ogg_dir": rel(ogg_root),
              "stream_bytes": stream_bytes, "piece_v2_json_bytes": (piece_dir / "piece.v2.json").stat().st_size,
              "tracks": len(tracks), "seat_separation_sweeps": sweeps, "articulations": arts, "expr_curves": len(exprs),
              "units": unit_reports, "checks": checks}
    write_json(src / "app_export_report.json", rnd(report, 3))
    bad = [c for c in checks if not c["pass"]]
    log(f"\n{a.piece}: {len(tracks)} tracks, {len(units)} units, {sum(u['notes'] for u in unit_reports.values())} notes; "
        f"seats separated in {sweeps} sweeps")
    for uid, u in unit_reports.items():
        log(f"  {uid}: {u['seconds']:.1f} s ({u['music_seconds']:.1f} s of music), {u['notes']} notes, {u['bars']} bars; "
            f"{u['chords']} chords, {len(u['motifs'])} motif statements; shares - master {u['shares_sum_residual_db']:.1f} dB; "
            f"decoded sum: spectrum {u['decoded_sum_spectrum_rms_db']:.2f} dB rms and level {u['decoded_sum_level_db']:+.3f} dB "
            f"from the master's, waveform residual {u['decoded_sum_residual_db']:.1f} dB (codec noise), "
            f"lag {u['decoded_sum_lag_samples']:+.3f} samples")
    log(f"audio: packet streams {stream_bytes / 2 ** 20:.1f} MiB, {total_bytes / 2 ** 20:.1f} MiB in {rel(piece_dir)}; "
        f"the Ogg files ({ogg_bytes / 2 ** 20:.1f} MiB) stay in {rel(ogg_root)}")
    log(f"checks: {len(checks) - len(bad)}/{len(checks)} pass; report {rel(src / 'app_export_report.json')}  ({time.time() - t_start:.0f} s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
