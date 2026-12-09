"""Export the Orchestra Visualizer's data (app/): one normalized JSON and one Ogg Opus file per track.

    python music/export/app_export.py --piece <id>          # one command: mix with --dump-tracks, measure, encode, write
    python music/export/app_export.py --piece <id> --force  # re-run the mix even if its inputs are unchanged
    (or: python music/vo.py export <id>)

For a piece that loops (mixer = "loop": the loop mixer, music/mix/mix.py); a piece mixed by the streaming mixer has
its own exporter, stream_export.py, which shares the helpers below. Run it after the piece's render (it needs the
rendered tracks). Needs ffmpeg with libopus.

Writes
  app/public/data/pieces.json                  the list of every exported piece (rebuilt from the piece folders)
  app/public/data/<piece>/piece.json           tracks (name, family, colour, seat, stem, loudness envelope), notes,
                                               sections, harmony, keys, leitmotif callouts, stems and intensity ranges
  app/public/data/<piece>/audio/<track>.ogg    every track's share of the master: its seat, hall and stage sends, its
                                               stem bus and the master gain curve applied (music/mix/mix.py
                                               --dump-tracks). Ogg Opus, 48 kHz stereo, exactly the loop. The shares
                                               sum to the master; after decoding, up to the codec's noise.
  music/pieces/<piece>/app_export_report.json  measurements and checks (committed). Exit status 1 if a check fails.
Inputs: music/pieces/<piece>/ (events.json, visual.json, mix_config.json) and its renders in music/out/<piece>/.
Caches: music/out/<piece>/app/ (the shares, keyed by a fingerprint of the mix code, config, core, events and render keys).
Nothing here ships a library sample: only rendered, mixed music (CONTRACT section 10). Output is byte-reproducible
(Opus is encoded bit-exact; JSON is written in a fixed order).
"""
from __future__ import annotations

import argparse
import base64
import colorsys
import hashlib
import json
import math
import shutil
import subprocess
import sys
import time
from pathlib import Path

EXPORT = Path(__file__).resolve().parent
MUSIC = EXPORT.parent
ROOT = MUSIC.parent
sys.path.insert(0, str(MUSIC))

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import lufs_integrated  # noqa: E402
from core.theory import LEITMOTIF  # noqa: E402
from opus_stream import demux, write_stream  # noqa: E402

STREAM_BLOCK = 4800              # frames per silence-bitmap block (0.1 s = 5 Opus packets; app/src/audio/pack.ts BLOCK)
SILENT_PEAK = 10 ** (-100 / 20)  # a block whose peak is below -100 dBFS is silent (pack.ts SILENT_PEAK)

APP_DATA = ROOT / "app" / "public" / "data"
# set by use_piece(): the current piece's inputs and outputs (core.paths.piece_paths); none until main() names one
PIECE = VISUAL = EVENTS = TRACKS = REF_MASTER = WORK = REPORT = MIX_CONFIG = None


def use_piece(piece: str) -> None:
    """Point the exporter at one piece (music/pieces/<piece>/ and music/out/<piece>/)."""
    from core.paths import piece_paths
    global PIECE, VISUAL, EVENTS, TRACKS, REF_MASTER, WORK, REPORT, MIX_CONFIG
    P = piece_paths(piece)
    if not P["src"].is_dir():
        raise SystemExit(f"no piece '{piece}' in music/pieces/")
    PIECE = piece
    VISUAL, EVENTS, TRACKS = P["src"] / "visual.json", P["events"], P["tracks"]
    REF_MASTER, WORK = P["mix"] / "music_theme.wav", P["app_work"]
    REPORT, MIX_CONFIG = P["src"] / "app_export_report.json", P["src"] / "mix_config.json"


FORMAT = 1

PC_NAMES = ["C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B"]
FULL_INT = [b[0] - a[0] for a, b in zip(LEITMOTIF, LEITMOTIF[1:])]          # +7 +1 -1 -2 -2 -1 -3 +1
FULL_IOI = [b[1] - a[1] for a, b in zip(LEITMOTIF, LEITMOTIF[1:])]          # 2 1 .5 .5 1.5 .5 1 1
TAIL_INT, TAIL_IOI = FULL_INT[4:], FULL_IOI[4:]
HEAD_RHYTHMS = (("leitmotif rhythm", [2, 1, 0.5]), ("eighths", [0.5, 0.5, 0.5]), ("quarters", [1, 1, 1]),
                ("tolled in halves", [2, 2, 2]), ("half-quarter-quarter", [2, 1, 1]))
# what the first piece's game measured per intensity: loudness of the playing stems
GAME_INTENSITY_LUFS = {0.1: -18.6, 0.3: -16.0, 0.55: -14.3, 1.0: -14.0}


def log(*a):
    print(*a, flush=True)


def rel(p: Path) -> str:
    try:
        return p.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)


def write_json(path: Path, obj, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) if compact else \
        json.dumps(obj, ensure_ascii=False, indent=1)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def rnd(x, nd=4):
    if isinstance(x, dict):
        return {k: rnd(v, nd) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [rnd(v, nd) for v in x]
    if isinstance(x, (float, np.floating)):
        v = round(float(x), nd)
        return 0.0 if v == 0 else v
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


# ------------------------------------------------------------------------------------------ music text
def note_name(p: float) -> str:
    p = int(round(p))
    return f"{PC_NAMES[p % 12]}{p // 12 - 1}"


def pretty_key(text: str) -> str:
    """'Eb minor' -> 'E♭ minor', 'C# dim' -> 'C♯ dim' (only note names: a letter A-G followed by b or #)."""
    out, i = [], 0
    while i < len(text):
        c = text[i]
        out.append(c)
        if c in "ABCDEFG" and (i == 0 or not text[i - 1].isalpha()) and i + 1 < len(text) and text[i + 1] in "b#":
            nxt = text[i + 2] if i + 2 < len(text) else " "
            if not nxt.isalpha() or nxt == "m":
                out.append("♭" if text[i + 1] == "b" else "♯")
                i += 1
        i += 1
    return "".join(out)


def chord_label(chord: str) -> tuple[str, int]:
    """'C#dim7' -> ('C♯°7', 1), 'Fhd7' -> ('Fø7', 5), 'A7b9' -> ('A7♭9', 9), 'DmM7' -> ('Dm(maj7)', 2)."""
    root = chord[0]
    rest = chord[1:]
    acc = 0
    if rest[:1] in ("b", "#"):
        acc = -1 if rest[0] == "b" else 1
        root += "♭" if rest[0] == "b" else "♯"
        rest = rest[1:]
    pc = ({"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[chord[0]] + acc) % 12
    for a, b in (("dim7", "°7"), ("hd7", "ø7"), ("mM7", "m(maj7)"), ("b9", "♭9"), ("#9", "♯9")):
        rest = rest.replace(a, b)
    return root + rest, pc


def section_parts(name: str) -> tuple[str, str]:
    """'A The Drowned Nave' -> ('A', 'The Drowned Nave')."""
    head, _, tail = name.partition(" ")
    return (head, tail) if len(head) == 1 and head.isupper() and tail else ("", name)


# ------------------------------------------------------------------------------------------ leitmotif search
def skyline(notes: list[tuple[int, float, float, float]], spb: float) -> list[tuple[float, float, float, int, float]]:
    """Top voice of (index, start s, pitch, duration s) notes: one note per 30 ms onset cluster.
    Returns (onset beats, pitch, duration beats, note index, onset s). The leitmotif rule of the first looping piece's check."""
    out: list[tuple[float, float, float, int, float]] = []
    for i, s, p, d in sorted(notes, key=lambda n: (n[1], -n[2])):
        if out and abs(s - out[-1][4]) < 0.03:
            if p > out[-1][1]:
                out[-1] = (s / spb, p, d / spb, i, s)
            continue
        out.append((s / spb, p, d / spb, i, s))
    return out


def find_pattern(sk, ints, iois, scale=1.0, tol=0.12, last_min=0.9) -> list[int]:
    """Skyline positions where the intervals and inter-onset times (x scale, within tol beats) match."""
    hits = []
    n = len(ints) + 1
    for i in range(len(sk) - n + 1):
        seg = sk[i:i + n]
        ok = all(abs((seg[k + 1][1] - seg[k][1]) - ints[k]) < 0.5 for k in range(n - 1))
        ok = ok and all(abs((seg[k + 1][0] - seg[k][0]) - iois[k] * scale) < tol * max(1.0, scale) for k in range(n - 1))
        ok = ok and seg[-1][2] >= last_min * scale * 0.5
        if ok:
            hits.append(i)
    return hits


def find_motifs(by_track: dict[str, list[tuple[int, float, float, float]]], spb: float) -> list[dict]:
    """Every leitmotif shape in every pitched track: full statements (normal and half time), the tail in 4x
    augmentation, and the head cell root-5-6-5 (minor or major sixth) in the rhythms the score uses."""
    found = []
    for tr in sorted(by_track):
        sk = skyline(by_track[tr], spb)

        def add(kind, i, n, detail):
            seg = sk[i:i + n]
            found.append({"kind": kind, "track": tr, "notes": [x[3] for x in seg], "start": seg[0][4],
                          "end": max(x[4] + x[2] * spb for x in seg), "root": int(round(seg[0][1])), "detail": detail})

        for scale in (1.0, 2.0):
            for i in find_pattern(sk, FULL_INT, FULL_IOI, scale=scale):
                add("full", i, len(FULL_INT) + 1, "half time" if scale == 2.0 else "")
        for i in find_pattern(sk, TAIL_INT, TAIL_IOI, scale=4.0, tol=0.15):
            add("tail", i, len(TAIL_INT) + 1, "4x augmentation")
        for name, iois in HEAD_RHYTHMS:
            for six in (1, 2):
                for i in find_pattern(sk, [7, six, -six], iois, tol=0.12, last_min=0.0):
                    add("head", i, 4, f"{name}, {'minor' if six == 1 else 'major'} sixth")
    found.sort(key=lambda m: (m["start"], m["track"], m["kind"]))
    return found


def build_callouts(entries: list[dict], motifs: list[dict], notes: list[dict], bar_s: float) -> list[dict]:
    """The score's declared leitmotif statements (meta.leitmotif) with their exact notes and time span. A declared
    statement takes the pattern matches of its tracks that start near its bar; if the search finds none (a cell that
    breaks off, a two-note toll), it falls back to what those tracks play in that bar and the next."""
    out = []
    stmt = 0
    for e in sorted(entries, key=lambda d: (d["bar"], d["form"])):
        f = e["form"].lower()
        kind = "statement" if f.startswith("full") or "augmentation" in f else "head"
        t0 = (e["bar"] - 1) * bar_s
        lo, hi = t0 - 0.35 * bar_s, t0 + (1.0 if kind == "statement" else 2.0) * bar_s
        want = ("full", "tail") if kind == "statement" else ("head",)
        hits = [m for m in motifs if m["track"] in e["tracks"] and m["kind"] in want and lo <= m["start"] < hi]
        ids = sorted({i for m in hits for i in m["notes"]})
        matched = bool(ids)
        if not ids:
            ids = [i for i, n in enumerate(notes) if n["track"] in e["tracks"] and t0 - 0.05 <= n["start"] < t0 + 2 * bar_s]
        if kind == "statement":
            stmt += 1
        span = [notes[i] for i in ids]
        bell = kind == "head" and all(t in ("church_bell", "tubular_bells", "music_box") for t in e["tracks"])
        out.append({"kind": kind, "label": f"Statement {stmt}" if kind == "statement" else
                    ("Head cell, tolled" if bell else "Head cell"),
                    "bell": bell, "bar": e["bar"], "key": pretty_key(e["key"]), "form": pretty_key(e["form"]),
                    "tracks": list(e["tracks"]), "matchedTracks": sorted({m["track"] for m in hits}),
                    "start": min((n["start"] for n in span), default=t0),
                    "end": max((n["start"] + n["duration"] for n in span), default=t0 + bar_s),
                    "notes": ids, "matched": matched})
    return out


# ------------------------------------------------------------------------------------------ seating and colour
def seat_from_mix(pan, send, rules: dict, override: dict | None) -> dict:
    """Stage position from the mix (CONTRACT section 6): pan sets the angle around the conductor, the hall send
    sets the distance (front = more direct sound, back = more hall). Overrides are added."""
    if send is None:
        depth = rules["no_send_depth"]
    else:
        depth = min(1.0, max(0.0, (send - rules["send_front"]) / (rules["send_back"] - rules["send_front"])))
    ang = float(pan or 0.0) * rules["angle_per_pan"]
    r = rules["r_front"] + depth * (rules["r_back"] - rules["r_front"])
    s = {"x": r * math.sin(ang) * rules["x_stretch"], "y": 0.0, "z": r * math.cos(ang)}
    for k, v in (override or {}).items():
        s[k] += v
    s.update({"pan": float(pan or 0.0), "send": send, "depth": depth})
    return s


def separate_seats(seats: dict[str, dict], min_d: float, iters: int = 200) -> int:
    """Push seats that are closer than min_d apart along x (left/right), keeping their depth and height. Pairs are
    visited in a fixed order (deterministic). Returns the number of sweeps that moved something."""
    keys = sorted(seats)
    sweeps = 0
    for _ in range(iters):
        moved = False
        for i, ka in enumerate(keys):
            for kb in keys[i + 1:]:
                a, b = seats[ka], seats[kb]
                dx, dy, dz = b["x"] - a["x"], b["y"] - a["y"], b["z"] - a["z"]
                d = math.sqrt(dx * dx + dy * dy + dz * dz)
                if d < min_d - 1e-9:
                    push = (min_d - d) / 2 + 1e-4
                    sgn = 1.0 if dx >= 0 else -1.0
                    a["x"] -= sgn * push
                    b["x"] += sgn * push
                    moved = True
        if not moved:
            break
        sweeps += 1
    return sweeps


def shade(hex_colour: str, k: int, n: int) -> str:
    """The k-th of n shades of a family colour (lightness spread +-10 %, hue +-4 degrees)."""
    r, g, b = (int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    t = 0.0 if n <= 1 else (k / (n - 1)) * 2 - 1
    l2 = min(0.92, max(0.25, l + 0.10 * t))
    h2 = (h + t * 4 / 360) % 1.0
    r2, g2, b2 = colorsys.hls_to_rgb(h2, l2, s)
    return "#" + "".join(f"{int(round(v * 255)):02X}" for v in (r2, g2, b2))


def stem_gain(intensity: float, fade: list | None) -> float:
    """The game's stem fade: 0 below the range, 1 above it, linear in between. No range = always on."""
    if not fade:
        return 1.0
    lo, hi = fade
    return min(1.0, max(0.0, (intensity - lo) / (hi - lo)))


# ------------------------------------------------------------------------------------------ audio
def envelope_db(x: np.ndarray, hop: int) -> np.ndarray:
    """RMS level (dBFS, both channels) per hop-sample frame."""
    n = len(x) // hop
    e = (x[: n * hop].astype(np.float64) ** 2).reshape(n, hop, -1).mean(axis=(1, 2))
    return 10 * np.log10(e + 1e-20)


def encode_envelope(db: np.ndarray, floor: float) -> str:
    """dB -> uint8 (0 = floor, 255 = 0 dBFS), base64."""
    q = np.round(np.clip((db - floor) / -floor, 0.0, 1.0) * 255).astype(np.uint8)
    return base64.b64encode(q.tobytes()).decode("ascii")


def decode_envelope(b64: str, floor: float) -> np.ndarray:
    q = np.frombuffer(base64.b64decode(b64), dtype=np.uint8).astype(np.float64)
    return floor + q / 255 * -floor


def ffmpeg_version() -> str:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-version"], capture_output=True, text=True, check=True)
    return r.stdout.splitlines()[0]


def encode_opus(src: Path, dst: Path, kbps: int) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-i", str(src), "-map_metadata", "-1",
                    "-c:a", "libopus", "-b:a", f"{kbps}k", "-vbr", "on", "-compression_level", "10",
                    "-application", "audio", "-frame_duration", "20",
                    "-fflags", "+bitexact", "-flags:a", "+bitexact", str(dst)], check=True)


def decode_audio(path: Path) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-i", str(path), "-f", "f32le", "-acodec", "pcm_f32le",
                        "-ac", "2", "-ar", str(SR), "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, dtype=np.float32).reshape(-1, 2)


def lag_samples(ref: np.ndarray, test: np.ndarray, max_lag: int = 2400) -> float:
    """Lag of test against ref in samples (fractional, by parabolic interpolation of the peak), from the circular
    cross-correlation of the whole loop (both channels summed), searched within +-max_lag. 0 = aligned. The whole
    loop is used because a short window of a nearly pure low tone (the sub) is ambiguous by whole periods."""
    import scipy.fft as sfft
    m, t = ref.sum(axis=1), test[: len(ref)].sum(axis=1)
    if not np.any(m) or len(t) != len(m):
        return 0.0
    cc = sfft.irfft(sfft.rfft(t, workers=-1) * np.conj(sfft.rfft(m, workers=-1)), len(m), workers=-1)
    lags = np.r_[np.arange(0, max_lag + 1), np.arange(-max_lag, 0)]
    vals = np.r_[cc[: max_lag + 1], cc[-max_lag:]]
    k = int(np.argmax(vals))
    a, b, c = (vals[k - 1] if k > 0 else vals[-1]), vals[k], vals[(k + 1) % len(vals)]
    den = a - 2 * b + c
    frac = 0.5 * (a - c) / den if den < 0 else 0.0
    return float(lags[k] + frac)


def db(x: float) -> float:
    return float(10 * np.log10(max(float(x), 1e-30)))


# ------------------------------------------------------------------------------------------ the mix with track shares
def fingerprint() -> str:
    """Everything that decides the track shares: mix code and config, the core DSP, the events, every render key."""
    h = hashlib.sha256()
    files = [MUSIC / "mix" / "mix.py", MUSIC / "mix" / "mix_dsp.py", MIX_CONFIG, EVENTS,
             TRACKS / "tracks.json", *sorted((MUSIC / "core").glob("*.py")), *sorted(TRACKS.glob("*.key"))]
    for f in files:
        h.update(rel(f).encode())
        h.update(f.read_bytes() if f.exists() else b"<missing>")
    return h.hexdigest()


def run_mix(force: bool) -> tuple[dict, bool]:
    shares = WORK / "shares"
    fp_file = WORK / "fingerprint.txt"
    fp = fingerprint()
    if not force and fp_file.exists() and fp_file.read_text().strip() == fp and (shares / "dump.json").exists():
        log(f"track shares: up to date in {rel(shares)} (fingerprint {fp[:12]})")
        return json.loads((shares / "dump.json").read_text(encoding="utf-8")), False
    if fp_file.exists():
        fp_file.unlink()
    cmd = [sys.executable, str(MUSIC / "mix" / "mix.py"), "--config", str(MIX_CONFIG), "--theme-only", "--dump-tracks", str(shares),
           "--out", str(WORK / "mix"), "--report", str(WORK / "mix_report.json"),
           "--spectrogram", str(WORK / "spectrogram.png"), "--loudness-plot", str(WORK / "loudness.png")]
    log(">>> " + " ".join(rel(Path(c)) if Path(c).is_absolute() else c for c in cmd[1:]))
    t0 = time.time()
    r = subprocess.run(cmd, cwd=ROOT)
    if r.returncode != 0:
        raise SystemExit(f"the mix failed ({r.returncode}); see {rel(WORK / 'mix_report.json')}")
    log(f"<<< mix with track shares: {time.time() - t0:.0f} s")
    fp_file.write_text(fp + "\n", encoding="utf-8", newline="\n")
    return json.loads((shares / "dump.json").read_text(encoding="utf-8")), True


# ------------------------------------------------------------------------------------------ piece
def load_notes(events: list[dict], track_ids: list[str], vis: dict) -> tuple[dict, list[str], list, list[dict]]:
    """Struct-of-arrays note table in a fixed order (start, track order, pitch), with articulation and expression
    tables. Also returns the per-note dicts (same order) for the motif search."""
    order = {t: i for i, t in enumerate(track_ids)}
    evs = sorted(events, key=lambda e: (round(e["start"], 6), order[e["track"]], e["pitch"], e["duration"]))
    arts = sorted({e.get("articulation", "sustain") for e in evs})
    exprs: list = []
    expr_key: dict[str, int] = {}
    cols = {k: [] for k in ("track", "pitch", "start", "duration", "velocity", "articulation", "expr")}
    rows = []
    for e in evs:
        ex = -1
        if e.get("expr"):
            k = json.dumps(rnd(e["expr"], 4))
            if k not in expr_key:
                expr_key[k] = len(exprs)
                exprs.append(rnd(e["expr"], 4))
            ex = expr_key[k]
        cols["track"].append(order[e["track"]])
        cols["pitch"].append(rnd(e["pitch"], 3))
        cols["start"].append(rnd(e["start"], 5))
        cols["duration"].append(rnd(e["duration"], 5))
        cols["velocity"].append(rnd(e["velocity"], 2))
        cols["articulation"].append(arts.index(e.get("articulation", "sustain")))
        cols["expr"].append(ex)
        rows.append({"track": e["track"], "pitch": float(e["pitch"]), "start": float(e["start"]),
                     "duration": float(e["duration"])})
    return cols, arts, exprs, rows


def build_piece(vis: dict, data: dict, dump: dict, envelopes: dict, track_stats: dict, overview: np.ndarray) -> tuple[dict, dict]:
    meta = data["meta"]
    bpm = float(meta["bpm"])
    bpb = int(meta.get("beats_per_bar", 4))
    spb = 60.0 / bpm
    bar_s = spb * bpb
    length = float(meta["loop"]["end_s"])
    used = sorted({e["track"] for e in data["events"]})
    tv = vis["tracks"]
    fam = vis["families"]
    missing = [t for t in used if t not in tv]
    if missing:
        raise SystemExit(f"tracks without a visual entry in {rel(VISUAL)}: {missing}")
    vis_order = list(tv)
    track_ids = sorted(used, key=lambda t: (fam[tv[t]["family"]]["order"], vis_order.index(t)))
    cols, arts, exprs, rows = load_notes(data["events"], track_ids, vis)

    # seats
    rules = vis["seat_rules"]
    seats = {t: seat_from_mix(dump["tracks"][t]["pan"], dump["tracks"][t]["send"], rules, tv[t].get("seat"))
             for t in track_ids}
    sweeps = separate_seats(seats, rules["min_distance"])
    # colours: shades within each family, ordered by seat (left to right)
    colours = {}
    for f in fam:
        members = sorted([t for t in track_ids if tv[t]["family"] == f], key=lambda t: (seats[t]["x"], t))
        for k, t in enumerate(members):
            colours[t] = shade(fam[f]["colour"], k, len(members))

    by_track: dict[str, list] = {}
    for i, r in enumerate(rows):
        if r["track"] not in vis["unpitched"]:
            by_track.setdefault(r["track"], []).append((i, r["start"], r["pitch"], r["duration"]))
    motifs = find_motifs(by_track, spb)
    callouts = build_callouts(meta.get("leitmotif", []), motifs, rows, bar_s)
    motif_col = [-1] * len(rows)
    cell_col = [-1] * len(rows)
    for m in motifs:                                       # head-cell degree 0..3 (D A Bb A) wherever it sounds
        if m["kind"] in ("head", "full"):
            for d, i in enumerate(m["notes"][:4]):
                cell_col[i] = d
    for k, c in enumerate(callouts):                       # statements win over head cells
        for i in c["notes"]:
            if motif_col[i] < 0 or callouts[motif_col[i]]["kind"] != "statement":
                motif_col[i] = k
    cols["motif"] = motif_col
    cols["cell"] = cell_col

    tracks = []
    for t in track_ids:
        pitches = [r["pitch"] for r in rows if r["track"] == t]
        d = dump["tracks"][t]
        km = vis["keymaps"].get(t)
        tracks.append({
            "id": t, "name": tv[t]["name"], "short": tv[t]["short"], "instrument": d["instrument"],
            "family": tv[t]["family"], "colour": colours[t], "stem": d["stem"], "players": tv[t]["players"],
            "pitched": t not in vis["unpitched"], "pitchRange": [min(pitches), max(pitches)],
            "keymap": {k: v for k, v in sorted(km.items(), key=lambda kv: int(kv[0]))} if km else None,
            "seat": rnd({**seats[t], "width": d["width"]}, 4), "audio": f"audio/{t}.ogg",
            "lufs": rnd(track_stats[t]["lufs"], 2), "peakDb": rnd(track_stats[t]["peak_db"], 2),
            "envelope": envelopes[t]})

    harmony = []
    for h in meta["harmony"]:
        lab, root_pc = chord_label(h["chord"])
        start = ((h["bar"] - 1) * bpb + h["beat"]) * spb
        slash = "" if h.get("bass_pc", root_pc) == root_pc else "/" + PC_NAMES[h["bass_pc"]]
        harmony.append({"start": rnd(start), "end": rnd(start + h["beats"] * spb), "bar": h["bar"], "beat": h["beat"],
                        "chord": h["chord"], "label": lab, "bass": pretty_key(h.get("bass", "")), "slash": slash})
    keys = []
    for k in meta.get("key_changes", []):
        text = pretty_key(k["key"]).replace(" -> ", " → ")
        main, _, detail = text.partition(" (")
        keys.append({"start": rnd(k["start_s"]), "bar": k["bar"], "label": main, "detail": detail.rstrip(")")})
    sections = []
    for s in meta["sections"]:
        letter, title = section_parts(s["name"])
        sections.append({"name": s["name"], "letter": letter, "title": title, "role": s.get("role"),
                         "start": rnd(s["start_s"]), "end": rnd(s["end_s"]), "startBar": s["start_bar"], "endBar": s["end_bar"]})
    stems = []
    for st in ("synth", "keys", "choir", "low", "high", "perc"):
        stems.append({"id": st, "label": vis["stem_labels"][st], "fade": vis["intensity"].get(st),
                      "tracks": [t for t in track_ids if dump["tracks"][t]["stem"] == st]})
    piece = {
        "format": FORMAT, "id": vis["piece_id"], "title": vis["piece_title"], "subtitle": vis["piece_subtitle"],
        "fullTitle": meta.get("title"), "version": meta.get("version"), "source": meta.get("source"),
        "sampleRate": SR, "loopSamples": int(dump["loop_samples"]), "length": length,
        "bpm": bpm, "beatsPerBar": bpb, "bars": meta["bars"], "key": pretty_key(meta.get("key", "")),
        "sections": sections, "keys": keys, "harmony": harmony, "stems": stems,
        "families": [{"id": f, "label": v["label"], "colour": v["colour"], "order": v["order"]} for f, v in
                     sorted(fam.items(), key=lambda kv: kv[1]["order"]) if any(tv[t]["family"] == f for t in track_ids)],
        "tracks": tracks,
        "envelope": {"hz": vis["audio"]["envelope_hz"], "floorDb": vis["audio"]["envelope_floor_db"]},
        "overview": {"hz": 4, "db": [rnd(v, 1) for v in overview]},
        "articulations": arts, "exprCurves": exprs, "notes": cols,
        "leitmotif": {"pitches": [p for p, _, _ in LEITMOTIF], "names": [note_name(p)[:-1] for p, _, _ in LEITMOTIF],
                      "beats": [b for _, b, _ in LEITMOTIF], "lengths": [l for _, _, l in LEITMOTIF],
                      "callouts": rnd(callouts, 4)},
    }
    info = {"tracks": len(tracks), "notes": len(rows), "seat_separation_sweeps": sweeps,
            "motif_matches": {k: sum(1 for m in motifs if m["kind"] == k) for k in ("full", "tail", "head")},
            "callouts": [{"label": c["label"], "bar": c["bar"], "matched": c["matched"], "notes": len(c["notes"]),
                          "tracks": c["matchedTracks"] or c["tracks"]} for c in callouts]}
    return piece, info


def write_pieces_index(out: Path) -> list[dict]:
    """pieces.json: every exported piece in the app's data folder (sorted by folder), so exporting one piece never
    drops the others. A piece has piece.json (format 1, a looping piece), piece.v2.json (format 2) or both; from format 2
    come the composer, the kind and the units (movements) for the library."""
    index = []
    for folder in sorted(p for p in out.iterdir() if p.is_dir()):
        p1, p2 = folder / "piece.json", folder / "piece.v2.json"
        if not p1.exists() and not p2.exists():
            continue
        d = json.loads((p1 if p1.exists() else p2).read_text(encoding="utf-8"))
        entry = {"id": d["id"], "title": d["title"], "subtitle": d.get("subtitle", "")}
        if p1.exists():
            entry["path"] = f"{folder.name}/piece.json"
        if p2.exists():
            d2 = json.loads(p2.read_text(encoding="utf-8")) if p1.exists() else d
            entry.update({"pathV2": f"{folder.name}/piece.v2.json", "composer": d2.get("composer", ""),
                          "kind": d2.get("kind", "original"), "loop": bool(d2.get("loop", False)),
                          "units": [{"id": u["id"], "title": u["title"], "length": rnd(u["length"], 3)} for u in d2["units"]]})
        index.append(entry)
    write_json(out / "pieces.json", index)
    return index


# ------------------------------------------------------------------------------------------ format 2
# How the stage draws an instrument when visual.json does not say (docs/formats/piece-v2.schema.json "visual").
VISUAL_KIND = {"timpani": "kettles", "taiko": "drums", "bass_drum": "drums", "snare": "drums", "cymbals": "cymbals",
               "fx": "fx", "organ": "organ", "organ_pedal": "organ", "piano_concert": "piano", "piano_felt": "piano",
               "harp": "harp", "choir": "choir", "chamber_choir": "choir", "church_bell": "tower-bell",
               "tubular_bells": "chimes",
               "music_box": "sparkle", "coins": "sparkle", "celesta": "sparkle", "glockenspiel": "mallets",
               "synth_sub": "glow", "synth_pad": "glow", "synth_arp": "glow",
               # instruments added after version 0.1 (the kind each folder's README asks for; "section" otherwise)
               "xylophone": "mallets", "marimba": "mallets", "vibraphone": "mallets", "harpsichord": "piano",
               "aux_percussion": "sparkle", "hand_drums": "drums", "toms": "drums",
               "drumkit": "drums", "drumkit_brushes": "drums", "drumkit_jazz": "drums", "rhodes": "piano",
               "wurlitzer": "piano",
               "electric_grand": "piano", "pianet": "piano", "piano_kawai": "piano", "piano_upright": "piano",
               "organ_chamber": "organ", "organ_drawbar": "piano", "kalimba": "mallets", "mbira": "mallets",
               "balafon": "mallets", "steel_pan": "mallets", "hand_chimes": "chimes", "wine_glasses": "glow",
               "dan_tranh": "harp", "folk_harp": "harp", "psaltery": "harp", "strumstick": "harp",
               "guitar_classical": "harp", "guitar_acoustic": "harp", "guitar_electric": "harp", "guitar_overdrive": "harp",
               "ukulele": "harp",
               "banjo": "harp", "synth_lead": "glow", "synth_bass": "glow", "synth_keys": "glow",
               "synth_strings": "glow"}


def piece_toml() -> dict:
    import tomllib
    f = EVENTS.parent / "piece.toml"
    return tomllib.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def unit_timeline(meta: dict) -> dict:
    """Bar and beat times from the score's tempo/metre maps (Contract v2: meta.tempo_map, meta.metre) or, for a
    constant-tempo looping score, from meta.bpm / beats_per_bar / bars."""
    from core.timemap import MetreMap, TempoMap, timeline
    if meta.get("tempo_map"):
        tempo = TempoMap.from_dict(meta["tempo_map"])
        m = meta.get("metre") or {}
        metre = MetreMap([tuple(c) for c in m.get("changes", [[1, 4, 4]])], float(m.get("pickup_qn", 0.0)),
                         {int(k): float(v) for k, v in m.get("beat_qn", {}).items()})
        total_qn = float(meta["length_qn"])
    else:
        bpb = int(meta.get("beats_per_bar", 4))
        tempo, metre = TempoMap.constant(float(meta["bpm"])), MetreMap.common(bpb, 4)
        total_qn = float(meta["bars"]) * bpb
    return timeline(tempo, metre, total_qn)


def piece_v2(p1: dict, data: dict, vis: dict, streams: dict | None = None) -> dict:
    """The format-2 document (docs/formats/piece-v2.schema.json) from the format-1 piece: one unit, timeline tables,
    stable note ids, generic motifs, visual kinds, audio and envelopes per unit."""
    toml = piece_toml()
    tv = vis["tracks"]
    notes = dict(p1["notes"])
    n = len(notes["start"])
    notes = {"id": list(range(n)), **notes}           # ids: position in the deterministic note order of this source
    tracks = []
    for t in p1["tracks"]:
        t2 = {k: v for k, v in t.items() if k not in ("envelope", "audio")}
        t2["visual"] = tv.get(t["id"], {}).get("visual") or VISUAL_KIND.get(t["instrument"], "section")
        tracks.append(t2)
    lm = p1["leitmotif"]
    unit = {
        "id": p1["id"], "title": p1["title"], "frames": p1["loopSamples"], "length": p1["length"],
        "timeline": unit_timeline(data["meta"]),
        "sections": p1["sections"], "keys": p1["keys"], "harmony": p1["harmony"],
        "motifs": [{**c, "notes": [notes["id"][i] for i in c["notes"]]} for c in lm["callouts"]],
        "motifShape": {k: lm[k] for k in ("pitches", "names", "beats", "lengths")},
        "notes": notes,
        "audio": {"codec": "opus", "blockFrames": STREAM_BLOCK, "prerollPackets": 50,
                  "tracks": {t["id"]: {"file": t["audio"], **(streams or {}).get(t["id"], {})} for t in p1["tracks"]}},
        "envelopes": {"hz": p1["envelope"]["hz"], "floorDb": p1["envelope"]["floorDb"],
                      "tracks": {t["id"]: t["envelope"] for t in p1["tracks"]}},
        "overview": p1["overview"],
    }
    return {
        "format": 2, "id": p1["id"], "title": p1["title"], "subtitle": p1.get("subtitle", ""),
        "composer": toml.get("composer", ""), "kind": toml.get("kind", "original"), "version": p1.get("version") or "",
        "source": p1.get("source") or "", "loop": bool(toml.get("loop", True)), "sampleRate": p1["sampleRate"],
        "scene": toml.get("scene", "nave"), "key": p1.get("key", ""),
        "families": p1["families"], "tracks": tracks, "stems": p1["stems"],
        "articulations": p1["articulations"], "exprCurves": p1["exprCurves"], "units": [unit],
    }


# ------------------------------------------------------------------------------------------ main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="re-run the mix even if its inputs are unchanged")
    ap.add_argument("--piece", required=True, help="the piece folder in music/pieces/ (a piece with mixer = \"loop\")")
    ap.add_argument("--out", default=str(APP_DATA), help="the app's data folder (default app/public/data)")
    a = ap.parse_args(argv)
    t_start = time.time()
    use_piece(a.piece)
    vis = json.loads(VISUAL.read_text(encoding="utf-8"))
    data = json.loads(EVENTS.read_text(encoding="utf-8"))
    if not (TRACKS / "tracks.json").exists():
        raise SystemExit(f"no rendered tracks for {PIECE}: run `python music/vo.py render {PIECE}` first")
    checks = []

    def check(name, ok, value, target):
        checks.append({"check": name, "pass": bool(ok), "value": rnd(value, 3), "target": target})
        if not ok:
            log(f"  FAIL {name}: {value} (target {target})")

    dump, ran = run_mix(a.force)
    N = int(dump["loop_samples"])
    shares = WORK / "shares"
    dump_master = WORK / "mix" / "music_theme.wav"
    # 1. the mix with --dump-tracks reproduces the build's master, byte for byte
    if REF_MASTER.exists():
        same = REF_MASTER.read_bytes() == dump_master.read_bytes()
        check("mix with --dump-tracks writes the same master as the build (bytes)", same, same, True)
    master, msr = sf.read(str(dump_master), dtype="float64", always_2d=True)
    check("master length = loop", len(master) == N and msr == SR, len(master), N)
    check("track shares sum to the master before encoding (residual re master RMS)", dump["sum_residual_db"] < -100,
          dump["sum_residual_db"], "< -100 dB")

    piece_dir = Path(a.out) / vis["piece_id"]
    audio_dir = piece_dir / "audio"
    if audio_dir.exists():
        shutil.rmtree(audio_dir)
    kbps = vis["audio"]["bitrate_kbps"]
    hop = SR // vis["audio"]["envelope_hz"]
    floor = vis["audio"]["envelope_floor_db"]
    decoded_sum = np.zeros((N, 2))
    stem_sum: dict[str, np.ndarray] = {}
    envelopes, stats, per_track, streams = {}, {}, {}, {}
    t_enc = time.time()
    for tr in sorted(dump["tracks"]):
        info = dump["tracks"][tr]
        x, xsr = sf.read(str(shares / info["file"]), dtype="float32", always_2d=True)
        if len(x) != N or xsr != SR:
            raise SystemExit(f"{tr}: share has {len(x)} samples at {xsr} Hz, expected {N} at {SR}")
        stem_sum.setdefault(info["stem"], np.zeros((N, 2)))
        stem_sum[info["stem"]] += x
        env = envelope_db(x, hop)
        envelopes[tr] = encode_envelope(env, floor)
        stats[tr] = {"lufs": info["lufs_integrated"], "peak_db": info["peak_dbfs"]}
        ogg = audio_dir / f"{tr}.ogg"
        encode_opus(shares / info["file"], ogg, kbps)
        y = decode_audio(ogg)
        n_ok = len(y) == N
        lag = lag_samples(x.astype(np.float64), y.astype(np.float64)) if n_ok else None
        k = min(len(y), N)
        err = y[:k].astype(np.float64) - x[:k]
        snr = db(np.sum(x.astype(np.float64) ** 2) / (np.sum(err ** 2) + 1e-30))
        decoded_sum[:k] += y[:k]
        active = float(np.mean(env > -90.0))
        per_track[tr] = {"stem": info["stem"], "lufs": info["lufs_integrated"], "peak_dbfs": info["peak_dbfs"],
                         "ogg_bytes": ogg.stat().st_size, "decoded_samples": len(y), "lag_samples": lag,
                         "snr_db": snr, "active_share_above_-90dB": active,
                         "sha256": hashlib.sha256(ogg.read_bytes()).hexdigest()[:16]}
        # the streaming form for the app (format 2): raw packets + a u16 size index + a silence bitmap
        st = demux(ogg)
        write_stream(st, audio_dir / f"{tr}.packets", audio_dir / f"{tr}.idx")
        blocks = int(np.ceil(N / STREAM_BLOCK))
        peaks = np.zeros(blocks)
        for b in range(blocks):
            seg = x[b * STREAM_BLOCK:(b + 1) * STREAM_BLOCK]
            peaks[b] = float(np.max(np.abs(seg))) if len(seg) else 0.0
        silent = peaks < SILENT_PEAK
        streams[tr] = {"packets": f"audio/{tr}.packets", "index": f"audio/{tr}.idx", "packetCount": len(st["sizes"]),
                       "packetSamples": 960, "preSkip": st["pre_skip"], "finalGranule": st["final"],
                       "opusHead": base64.b64encode(st["head"]).decode("ascii"),
                       "silence": base64.b64encode(np.packbits(silent, bitorder="little").tobytes()).decode("ascii"),
                       "silentBlocks": int(silent.sum()), "bytes": sum(st["sizes"])}
        check(f"{tr}: packet stream = the loop ({len(st['sizes'])} x 960 samples after a {st['pre_skip']} pre-skip)",
              st["packet_samples"] == [960] and st["final"] - st["pre_skip"] == N, [st["final"], st["pre_skip"]], N)
        check(f"{tr}: decoded length = loop", n_ok, len(y), N)
        # Opus' encoder input has a DC-reject high-pass (a few Hz): low, tonal tracks come back with a small phase
        # lead (the sub: about -6 samples). A real timing error (priming, pre-skip) would be >= 312 samples.
        check(f"{tr}: decoded audio aligned with the share", lag is not None and abs(lag) < SR * 0.0005, lag,
              "|lag| < 24 samples (0.5 ms)")
        log(f"  {tr:<16} {info['stem']:<5} {info['lufs_integrated']:6.1f} LUFS  {ogg.stat().st_size / 1024:7.0f} KiB  "
            f"SNR {snr:5.1f} dB  lag {lag:+.2f}  active {100 * active:5.1f} %")
        del x, y, err
    enc_s = time.time() - t_enc
    res_dec = db(np.mean((decoded_sum - master) ** 2) / np.mean(master ** 2))
    check("decoded tracks sum to the master (codec noise, residual re master RMS)", res_dec < -20, res_dec, "< -20 dB")
    lag_sum = lag_samples(master, decoded_sum)
    check("decoded sum aligned with the master", abs(lag_sum) < 0.5, lag_sum, "|lag| < 0.5 samples")
    # the intensity slider: loudness of the playing stems vs what the game measured
    inten = {}
    for i_val, want in GAME_INTENSITY_LUFS.items():
        mix = sum(stem_gain(i_val, vis["intensity"].get(s)) * stem_sum[s] for s in stem_sum)
        got = lufs_integrated(mix)
        inten[str(i_val)] = {"lufs": got, "game_lufs": want}
        check(f"intensity {i_val}: loudness of the playing stems matches the game", abs(got - want) <= 0.3, got,
              f"{want} +-0.3 LUFS")
    # overview: master level at 4 Hz
    ov = envelope_db(master, SR // 4)
    piece, pinfo = build_piece(vis, data, dump, envelopes, stats, ov)
    check("every event exported as a note", pinfo["notes"] == len(data["events"]), pinfo["notes"], len(data["events"]))
    unmatched = [c for c in pinfo["callouts"] if c["notes"] == 0]
    check("every declared leitmotif statement has notes", not unmatched, len(unmatched), 0)
    stmts = [c for c in pinfo["callouts"] if c["label"].startswith("Statement")]
    check("six full statements found by pattern", len(stmts) == 6 and all(c["matched"] for c in stmts),
          [c["bar"] for c in stmts if c["matched"]], "bars 5 9 21 29 33 38")
    for t in piece["tracks"]:
        env = decode_envelope(t["envelope"], floor)
        check(f"{t['id']}: envelope frames = loop", len(env) == N // hop, len(env), N // hop)
    write_json(piece_dir / "piece.json", piece, compact=True)
    # format 2 next to it (the app moves to it in plan phase P1; format 1 stays until then)
    from core.schema import load_schema, validate
    p2 = piece_v2(piece, data, vis, streams)
    errs = validate(p2, load_schema("piece-v2"))
    check("piece.v2.json valid against docs/formats/piece-v2.schema.json", not errs, errs[:3] or "valid", "valid")
    tl = p2["units"][0]["timeline"]
    check("timeline: one bar per bar and the end at the unit length", len(tl["bars"]["t"]) == data["meta"]["bars"]
          and abs(tl["end"] - p2["units"][0]["length"]) < 1e-6, [len(tl["bars"]["t"]), tl["end"]], f"{data['meta']['bars']} bars, end = length")
    write_json(piece_dir / "piece.v2.json", p2, compact=True)
    write_pieces_index(Path(a.out))
    total_bytes = sum(p.stat().st_size for p in piece_dir.rglob("*") if p.is_file())
    ogg_bytes = sum(t["ogg_bytes"] for t in per_track.values())
    stream_bytes = sum(s["bytes"] + 2 * s["packetCount"] for s in streams.values())
    report = {"pass": all(c["pass"] for c in checks), "ffmpeg": ffmpeg_version(), "codec": f"Opus {kbps} kbps VBR (libopus, bit-exact)",
              "loop_samples": N, "sample_rate": SR, "data_dir": rel(piece_dir), "data_bytes": total_bytes,
              "ogg_bytes": ogg_bytes, "stream_bytes": stream_bytes,
              "silent_blocks": sum(s["silentBlocks"] for s in streams.values()),
              "piece_json_bytes": (piece_dir / "piece.json").stat().st_size,
              "piece_v2_json_bytes": (piece_dir / "piece.v2.json").stat().st_size,
              "share_sum_residual_db": dump["sum_residual_db"], "stem_sum_residual_db": dump["stem_sum_residual_db"],
              "decoded_sum_residual_db": res_dec, "decoded_sum_lag_samples": lag_sum, "intensity": inten, "piece": pinfo, "tracks": per_track,
              "checks": checks}
    write_json(REPORT, rnd(report, 3))
    bad = [c for c in checks if not c["pass"]]
    log(f"\npiece: {pinfo['tracks']} tracks, {pinfo['notes']} notes, {len(pinfo['callouts'])} leitmotif callouts "
        f"({len(stmts)} statements); seats separated in {pinfo['seat_separation_sweeps']} sweeps")
    log(f"audio: {len(per_track)} tracks, Ogg Opus {ogg_bytes / 2 ** 20:.1f} MiB + packet streams "
        f"{stream_bytes / 2 ** 20:.1f} MiB ({sum(s['silentBlocks'] for s in streams.values())} silent 0.1 s blocks); "
        f"{total_bytes / 2 ** 20:.1f} MiB in {rel(piece_dir)} (encode+verify {enc_s:.0f} s); "
        f"share sum residual {dump['sum_residual_db']:.1f} dB, decoded sum residual {res_dec:.1f} dB")
    log("intensity: " + ", ".join(f"{k}: {v['lufs']:.1f} (game {v['game_lufs']})" for k, v in inten.items()))
    log(f"checks: {len(checks) - len(bad)}/{len(checks)} pass; report {rel(REPORT)}  ({time.time() - t_start:.0f} s)")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
