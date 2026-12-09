"""Minimal Standard MIDI File reader (format 0/1) for the S2 checks. No dependencies.

read_notes(path) -> (division, tracks), tracks = [{"name", "instrument", "notes": [(start_tick, end_tick,
channel, pitch, velocity)], "tempos": [(tick, us_per_quarter)], "other_meta": {...}}].
Note-offs are paired with note-ons per (channel, pitch) first-in-first-out; a note-on with velocity 0 is a note-off.
"""
from __future__ import annotations

from collections import defaultdict, deque
from pathlib import Path


def _varlen(data: bytes, i: int) -> tuple[int, int]:
    v = 0
    while True:
        b = data[i]
        i += 1
        v = (v << 7) | (b & 0x7F)
        if not b & 0x80:
            return v, i


def read_notes(path: str | Path):
    data = Path(path).read_bytes()
    if data[:4] != b"MThd":
        raise ValueError(f"{path}: not a MIDI file")
    hlen = int.from_bytes(data[4:8], "big")
    fmt, ntrk, division = (int.from_bytes(data[8 + 2 * k:10 + 2 * k], "big") for k in range(3))
    if division & 0x8000:
        raise ValueError("SMPTE time division is not supported")
    i = 8 + hlen
    tracks = []
    for _ in range(ntrk):
        if data[i:i + 4] != b"MTrk":
            raise ValueError(f"{path}: bad track header at {i}")
        tlen = int.from_bytes(data[i + 4:i + 8], "big")
        j, end = i + 8, i + 8 + tlen
        i = end
        tick, status = 0, None
        open_notes = defaultdict(deque)
        tr = {"name": "", "instrument": "", "notes": [], "tempos": [], "timesigs": [], "unmatched_off": 0,
              "unclosed_on": 0}
        while j < end:
            dt, j = _varlen(data, j)
            tick += dt
            b = data[j]
            if b == 0xFF:
                mtype = data[j + 1]
                ln, j = _varlen(data, j + 2)
                payload = data[j:j + ln]
                j += ln
                if mtype == 0x03:
                    tr["name"] = payload.decode("latin-1")
                elif mtype == 0x04:
                    tr["instrument"] = payload.decode("latin-1")
                elif mtype == 0x51:
                    tr["tempos"].append((tick, int.from_bytes(payload, "big")))
                elif mtype == 0x58:
                    tr["timesigs"].append((tick, payload[0], 2 ** payload[1]))
                continue
            if b in (0xF0, 0xF7):
                ln, j = _varlen(data, j + 1)
                j += ln
                continue
            if b & 0x80:
                status = b
                j += 1
            if status is None:
                raise ValueError("running status without a status byte")
            kind, ch = status & 0xF0, status & 0x0F
            nbytes = 1 if kind in (0xC0, 0xD0) else 2
            args = data[j:j + nbytes]
            j += nbytes
            if kind == 0x90 and args[1] > 0:
                open_notes[(ch, args[0])].append((tick, args[1]))
            elif kind == 0x80 or (kind == 0x90 and args[1] == 0):
                q = open_notes[(ch, args[0])]
                if q:
                    t0, vel = q.popleft()
                    tr["notes"].append((t0, tick, ch, args[0], vel))
                else:
                    tr["unmatched_off"] += 1
        tr["unclosed_on"] = sum(len(q) for q in open_notes.values())
        tr["notes"].sort()
        tracks.append(tr)
    return {"format": fmt, "division": division, "tracks": tracks}
