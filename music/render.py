"""Render a score (events JSON) to one dry WAV per track.

    python music/render.py music/score/theme_events.json --out music/out/theme/tracks [--jobs 6] [--only violins1 horns]

Events are grouped by their `track`; each track is played by the instrument named in its events'
`instrument` field (core.registry). Every track file has the same length: the score's `meta.length_seconds`
(or the last note end) plus `--tail` seconds (default 16, the longest instrument tail), so the mixer can fold the tails back onto the loop start.
A track is re-rendered only when its events, its instrument folder or the core changed (cache key in a
sidecar .key file). Output: 48 kHz float32 stereo WAV + <out>/tracks.json (track -> instrument, file, peak).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

MUSIC = Path(__file__).resolve().parent
sys.path.insert(0, str(MUSIC))

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from core import SR  # noqa: E402
from core.events import load_events  # noqa: E402


def _folder_fingerprint(folder: Path) -> str:
    """Hash of the code and data that decide a render: every .py/.json in the folder (not tests, auditions or
    scratch), by CONTENT, so a fresh checkout or another worktree reuses a cache made from the same code."""
    h = hashlib.sha1()
    for p in sorted(folder.rglob("*")):
        if p.is_file() and p.suffix in (".py", ".json") and "_work" not in p.parts and "audition" not in p.parts \
                and "__pycache__" not in p.parts and not p.name.startswith("test_") and p.name != "test_results.json":
            h.update(p.relative_to(folder).as_posix().encode() + b"|" + hashlib.sha1(p.read_bytes()).digest())
    return h.hexdigest()


def _seed(track: str) -> int:
    return int(hashlib.sha1(track.encode()).hexdigest()[:8], 16)


def _render_one(args):
    track, inst_id, events, total_len, out_path = args
    sys.path.insert(0, str(MUSIC))
    from core.events import NoteEvent
    from core.registry import create
    t0 = time.time()
    inst = create(inst_id)
    evs = [NoteEvent.from_dict(e) for e in events]
    y = inst.render(evs, seed=_seed(track))
    n = int(round(total_len * SR))
    out = np.zeros((n, 2), dtype=np.float32)
    k = min(n, len(y))
    out[:k] = y[:k]
    lost = float(np.abs(y[k:]).max()) if len(y) > k else 0.0
    sf.write(out_path, out, SR, subtype="FLOAT")
    return track, inst_id, float(np.abs(out).max()), time.time() - t0, lost


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("events")
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--tail", type=float, default=16.0, help="seconds rendered past the end (folded by the mixer); 16 s = the longest instrument tail (cymbals/tam-tam)")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    events, meta = load_events(a.events)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    length = float(meta.get("length_seconds") or max(e.end for e in events))
    total = length + a.tail
    by_track: dict[str, list] = {}
    for e in events:
        by_track.setdefault(e.track or e.instrument, []).append(e)
    from core.paths import INSTRUMENTS
    from core.registry import available
    folders = available()
    core_fp = _folder_fingerprint(MUSIC / "core")
    jobs, manifest = [], {}
    for track, evs in sorted(by_track.items()):
        inst_ids = {e.instrument for e in evs}
        if len(inst_ids) != 1:
            raise SystemExit(f"track {track} mixes instruments {inst_ids}")
        inst_id = inst_ids.pop()
        if inst_id not in folders:
            raise SystemExit(f"track {track}: unknown instrument {inst_id} (have {sorted(folders)})")
        payload = [e.to_dict() for e in evs]
        key = hashlib.sha1(json.dumps([payload, inst_id, total, core_fp,
                                       _folder_fingerprint(INSTRUMENTS / folders[inst_id])], sort_keys=True).encode()).hexdigest()
        wav = out / f"{track}.wav"
        manifest[track] = {"instrument": inst_id, "file": wav.name, "events": len(evs)}
        if a.only and track not in a.only:
            continue
        kf = wav.with_suffix(".key")
        if not a.force and wav.exists() and kf.exists() and kf.read_text() == key:
            continue
        jobs.append(((track, inst_id, payload, total, str(wav)), kf, key))
    print(f"render: {len(by_track)} tracks, {len(jobs)} to render, {length:.2f} s + {a.tail:.0f} s tail")
    if jobs:
        with ProcessPoolExecutor(max_workers=max(1, a.jobs)) as ex:
            for (job, kf, key), res in zip(jobs, ex.map(_render_one, [j[0] for j in jobs])):
                track, inst_id, peak, secs, lost = res
                kf.write_text(key, newline="\n")
                warn = f"  WARNING: {lost:.3f} peak cut past the tail" if lost > 1e-3 else ""
                print(f"  {track:<18} {inst_id:<14} peak {20*np.log10(max(peak,1e-9)):6.1f} dBFS  {secs:5.1f} s{warn}")
    (out / "tracks.json").write_text(json.dumps({"length_seconds": length, "total_seconds": total, "sr": SR,
                                                 "tracks": manifest, "meta": meta}, indent=1), encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
