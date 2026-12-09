"""Standard MIDI File (type 1) writer and a small reader. No third-party dependency.

    write_midi(path, tracks={"violins1": events_in_beats, ...}, bpm=96)
    tracks = read_midi(path)      # {track_name: [NoteEvent in beats]}

Velocity is rounded to 1..127, pitch to the nearest integer (microtones are lost), expression curves are
written as CC11 ramps, articulations as text meta events ("art:staccato") just before each note-on.
"""
from __future__ import annotations

import struct

import numpy as np

from .events import NoteEvent

PPQ = 480

# General MIDI program per instrument id (for previewing the .mid in any player)
GM_PROGRAM = {"violins": 48, "violas": 48, "cellos": 48, "basses": 43, "horns": 60, "trumpets": 56,
              "trombones": 57, "tuba": 58, "flute": 73, "oboe": 68, "clarinet": 71, "bassoon": 70,
              "piano_concert": 0, "piano_felt": 0, "harp": 46, "celesta": 8, "glockenspiel": 9, "music_box": 10,
              "choir": 52, "timpani": 47, "synth_sub": 38, "synth_arp": 81, "synth_pad": 89}


def _vlq(n: int) -> bytes:
    n = int(n)
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def _track(events: list[tuple[int, bytes]]) -> bytes:
    events.sort(key=lambda e: e[0])
    data = b""
    t = 0
    for tick, msg in events:
        data += _vlq(tick - t) + msg
        t = tick
    data += _vlq(0) + b"\xFF\x2F\x00"
    return b"MTrk" + struct.pack(">I", len(data)) + data


def write_midi(path, tracks: dict[str, list[NoteEvent]], bpm: float = 96.0, time_sig=(4, 4)) -> None:
    """Events in BEATS. One MIDI track per entry; channel 10 (index 9) if the instrument is percussion."""
    mt = []
    tempo = int(round(60_000_000 / bpm))
    meta = [(0, b"\xFF\x51\x03" + tempo.to_bytes(3, "big")),
            (0, b"\xFF\x58\x04" + bytes([time_sig[0], int(np.log2(time_sig[1])), 24, 8])),
            (0, b"\xFF\x59\x02\xFF\x00")]  # key signature: 1 flat, minor (D minor)
    mt.append(_track(meta))
    ch_i = 0
    for name, evs in tracks.items():
        inst = evs[0].instrument if evs else ""
        perc = inst in ("drums", "cymbals", "taiko", "snare", "bass_drum", "fx") or inst.startswith("perc")
        ch = 9 if perc else (ch_i % 15 if ch_i % 15 < 9 else ch_i % 15 + 1)
        if not perc:
            ch_i += 1
        tev: list[tuple[int, bytes]] = []
        nm = name.encode("utf-8")[:120]
        tev.append((0, b"\xFF\x03" + _vlq(len(nm)) + nm))
        if not perc:
            tev.append((0, bytes([0xC0 | ch, GM_PROGRAM.get(inst, 48)])))
        for e in evs:
            on = int(round(e.start * PPQ))
            off = max(on + 1, int(round(e.end * PPQ)))
            p = int(np.clip(round(e.pitch), 0, 127))
            v = int(np.clip(round(e.velocity), 1, 127))
            art = f"art:{e.articulation}".encode()
            tev.append((on, b"\xFF\x01" + _vlq(len(art)) + art))
            tev.append((on, bytes([0x90 | ch, p, v])))
            tev.append((off, bytes([0x80 | ch, p, 0])))
        mt.append(_track(tev))
    hdr = b"MThd" + struct.pack(">IHHH", 6, 1, len(mt), PPQ)
    with open(path, "wb") as f:
        f.write(hdr + b"".join(mt))


def read_midi(path) -> dict[str, list[NoteEvent]]:
    """Notes per track, in beats (tempo ignored). Articulation text events are honoured."""
    data = open(path, "rb").read()
    assert data[:4] == b"MThd"
    _, fmt, ntr, ppq = struct.unpack(">IHHH", data[4:14])
    pos = 14
    out: dict[str, list[NoteEvent]] = {}
    for ti in range(ntr):
        assert data[pos:pos + 4] == b"MTrk"
        ln = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        tr = data[pos + 8: pos + 8 + ln]
        pos += 8 + ln
        i = 0; t = 0; status = 0; name = f"track{ti}"; art = "sustain"
        active: dict[tuple[int, int], tuple[int, int, str]] = {}
        notes: list[NoteEvent] = []
        while i < len(tr):
            d = 0
            while True:
                b = tr[i]; i += 1
                d = (d << 7) | (b & 0x7F)
                if not b & 0x80:
                    break
            t += d
            b = tr[i]
            if b == 0xFF:
                typ = tr[i + 1]; i += 2
                l = 0
                while True:
                    c = tr[i]; i += 1
                    l = (l << 7) | (c & 0x7F)
                    if not c & 0x80:
                        break
                payload = tr[i:i + l]; i += l
                if typ == 0x03:
                    name = payload.decode("utf-8", "replace")
                elif typ == 0x01 and payload.startswith(b"art:"):
                    art = payload[4:].decode()
                continue
            if b & 0x80:
                status = b; i += 1
            hi = status & 0xF0
            if hi in (0x80, 0x90):
                p, v = tr[i], tr[i + 1]; i += 2
                if hi == 0x90 and v > 0:
                    active[(status & 0xF, p)] = (t, v, art)
                elif (status & 0xF, p) in active:
                    t0, v0, a0 = active.pop((status & 0xF, p))
                    notes.append(NoteEvent(pitch=p, start=t0 / ppq, duration=(t - t0) / ppq, velocity=v0, articulation=a0, track=name))
            elif hi in (0xC0, 0xD0):
                i += 1
            else:
                i += 2
        if notes:
            out[name] = notes
    return out
