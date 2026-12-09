"""Tests for the visualizer exporter (app_export.py) and the mixer's --dump-tracks option.

    python music/export/test_app_export.py          # exits 1 on failure (about half a minute)

1. Pure functions: note, key and chord names, seats from the mix, seat separation, colours, the intensity curve,
   the envelope code, the alignment probe, the leitmotif search and the callouts.
2. The dump, on a short synthetic loop (no sample libraries needed): music/mix/mix.py with and without
   --dump-tracks writes byte-identical masters and stems, and the track shares sum to the master and to each stem.
3. The Opus packet stream (opus_stream.py) on a real encode (needs ffmpeg with libopus), and every exported piece's
   streams (app/public/data/*/piece.v2.json, if the app's data has been exported) against its piece.v2.json.
"""
from __future__ import annotations

import json
import math
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
MUSIC = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(MUSIC))
sys.path.insert(0, str(MUSIC / "mix"))

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

import app_export as A  # noqa: E402
from core import SR  # noqa: E402
from core.theory import LEITMOTIF  # noqa: E402

results: list[tuple[str, bool, str]] = []


def test(fn):
    try:
        fn()
        results.append((fn.__name__, True, ""))
        print(f"  ok   {fn.__name__}")
    except Exception as e:  # noqa: BLE001
        results.append((fn.__name__, False, f"{type(e).__name__}: {e}"))
        print(f"  FAIL {fn.__name__}: {type(e).__name__}: {e}")
        traceback.print_exc(limit=3)
    return fn


def close(a, b, tol=1e-9):
    assert abs(a - b) <= tol, f"{a} != {b} (tol {tol})"


# ------------------------------------------------------------------------------------------ 1. pure functions
@test
def names():
    assert A.note_name(62) == "D4" and A.note_name(70) == "B♭4" and A.note_name(61) == "C♯4"
    assert A.pretty_key("Eb minor") == "E♭ minor"
    assert A.pretty_key("D minor -> Eb minor (Gm Abm Fo7 Bb7b9)") == "D minor -> E♭ minor (Gm A♭m Fo7 B♭7b9)"
    assert A.pretty_key("Bb minor") == "B♭ minor" and A.pretty_key("bass") == "bass"
    assert A.chord_label("C#dim7") == ("C♯°7", 1)
    assert A.chord_label("Fhd7") == ("Fø7", 5)
    assert A.chord_label("A7b9") == ("A7♭9", 9)
    assert A.chord_label("EbmM7") == ("E♭m(maj7)", 3)
    assert A.chord_label("Dm") == ("Dm", 2)
    assert A.section_parts("A The Drowned Nave") == ("A", "The Drowned Nave")
    assert A.section_parts("Coda") == ("", "Coda")


@test
def intensity_curve():
    f = [0.12, 0.3]
    assert A.stem_gain(0.0, f) == 0.0 and A.stem_gain(0.12, f) == 0.0
    close(A.stem_gain(0.21, f), 0.5)
    assert A.stem_gain(0.3, f) == 1.0 and A.stem_gain(1.0, f) == 1.0
    assert A.stem_gain(0.0, None) == 1.0


@test
def seats_follow_the_contract():
    rules = json.loads((MUSIC / "pieces" / "the-far-shore" / "visual.json").read_text(encoding="utf-8"))["seat_rules"]
    vln = A.seat_from_mix(-0.55, -13, rules, None)
    vc = A.seat_from_mix(0.40, -13, rules, None)
    hn = A.seat_from_mix(-0.40, -9, rules, None)
    choir = A.seat_from_mix(0.0, -5, rules, {"y": 0.16})
    bell = A.seat_from_mix(0.3, -4, rules, None)
    assert vln["x"] < 0 < vc["x"], "pan sets left/right"
    assert vln["z"] < hn["z"] < choir["z"] < bell["z"] + 0.2, "more hall send = further back"
    assert choir["y"] == 0.16 and vln["y"] == 0.0
    assert A.seat_from_mix(0.0, None, rules, None)["depth"] == rules["no_send_depth"]
    close(A.seat_from_mix(0.0, -100, rules, None)["depth"], 0.0)
    close(A.seat_from_mix(0.0, 20, rules, None)["depth"], 1.0)


@test
def seat_separation():
    seats = {k: {"x": 0.0, "y": 0.0, "z": 0.5} for k in ("taiko", "bass_drum", "cymbals", "fx")}
    seats["organ"] = {"x": 0.0, "y": 0.6, "z": 0.5}
    a = json.dumps(seats)
    A.separate_seats(seats, 0.13)
    keys = sorted(seats)
    for i, p in enumerate(keys):
        for q in keys[i + 1:]:
            d = math.dist([seats[p][c] for c in "xyz"], [seats[q][c] for c in "xyz"])
            assert d >= 0.13 - 1e-6, f"{p}-{q} {d}"
    assert all(seats[k]["z"] == 0.5 for k in keys), "depth is kept"
    s2 = json.loads(a)
    A.separate_seats(s2, 0.13)
    assert s2 == seats, "deterministic"


@test
def colours():
    c = [A.shade("#E9C46A", k, 5) for k in range(5)]
    assert all(len(x) == 7 and x.startswith("#") for x in c) and len(set(c)) == 5
    assert A.shade("#E9C46A", 0, 1).upper() == A.shade("#E9C46A", 0, 1)


@test
def envelope_code():
    x = np.zeros((SR, 2))
    x[: SR // 2] = 0.1
    env = A.envelope_db(x, SR // 50)
    assert len(env) == 50
    close(env[0], -20.0, 1e-6)
    assert env[-1] < -150
    back = A.decode_envelope(A.encode_envelope(env, -80.0), -80.0)
    assert np.all(np.abs(back[:25] - env[:25]) <= 80 / 255 / 2 + 1e-9)
    assert np.all(back[25:] == -80.0)


@test
def alignment_probe():
    rng = np.random.default_rng(3)
    x = rng.standard_normal((SR * 2, 2))
    for k in (0, 5, -17, 300):
        y = np.roll(x, k, axis=0)
        close(A.lag_samples(x, y), float(k), 0.05)
    assert A.lag_samples(np.zeros((1000, 2)), np.zeros((1000, 2))) == 0.0


def motif_notes(t0_beats: float, root: int, scale: float = 1.0, spb: float = 0.625) -> list[tuple[float, float, float]]:
    return [((t0_beats + b * scale) * spb, p - 62 + root, l * scale * spb) for p, b, l in LEITMOTIF]


@test
def leitmotif_search():
    spb = 0.625
    notes = []
    for s, p, d in motif_notes(0, 62) + motif_notes(16, 63) + motif_notes(32, 50, 2.0):
        notes.append((len(notes), s, float(p), d))
    notes.append((len(notes), 4.0 * spb + 0.01, 55.0, 0.5))                  # a lower voice with the G4 (one onset cluster)
    found = A.find_motifs({"cellos": notes}, spb)
    full = [m for m in found if m["kind"] == "full"]
    assert [round(m["start"] / spb) for m in full] == [0, 16, 32], full
    assert [m["root"] for m in full] == [62, 63, 50]
    assert full[2]["detail"] == "half time"
    assert full[0]["notes"] == list(range(9))
    heads = [m for m in found if m["kind"] == "head"]
    assert any(m["start"] == 0 for m in heads) and any(abs(m["start"] - 16 * spb) < 1e-9 for m in heads)
    # bells: the head cell tolled in half notes
    bell = [(i, (2 + 2 * i) * spb, float(p), spb) for i, p in enumerate((50, 57, 58, 57))]
    hb = [m for m in A.find_motifs({"church_bell": bell}, spb) if m["kind"] == "head"]
    assert len(hb) == 1 and hb[0]["detail"].startswith("tolled in halves") and hb[0]["notes"] == [0, 1, 2, 3]


@test
def callouts():
    spb, bar = 0.625, 2.5
    rows = [{"track": "cellos", "start": s, "pitch": p, "duration": d} for s, p, d in motif_notes(16, 62)]
    rows += [{"track": "church_bell", "start": 40 * bar + k * 0.6, "pitch": p, "duration": 0.6} for k, p in enumerate((50, 57))]
    motifs = A.find_motifs({"cellos": [(i, r["start"], r["pitch"], r["duration"]) for i, r in enumerate(rows) if r["track"] == "cellos"]}, spb)
    entries = [{"bar": 5, "tracks": ["cellos"], "key": "D minor", "form": "full statement"},
               {"bar": 41, "tracks": ["church_bell"], "key": "D minor", "form": "D - A tolled, no more"}]
    c = A.build_callouts(entries, motifs, rows, bar)
    assert c[0]["label"] == "Statement 1" and c[0]["matched"] and c[0]["notes"] == list(range(9))
    close(c[0]["start"], 10.0)
    assert c[1]["kind"] == "head" and c[1]["bell"] and not c[1]["matched"] and c[1]["notes"] == [9, 10]


# ------------------------------------------------------------------------------------------ 2. the dump
def synthetic_loop(d: Path, loop_s: float = 8.0) -> None:
    """Six short tracks (+1 s ringing past the loop end) over every stem, with sections, onsets and a section strip."""
    rng = np.random.default_rng(7)
    n, tail = int(loop_s * SR), SR
    t = np.arange(n + tail) / SR
    env = np.exp(-((t % 2.0) * 1.5))
    sig = {
        "cellos": 0.2 * np.sign(np.sin(2 * np.pi * 73.4 * t)) * env,
        "violins1": 0.15 * np.sin(2 * np.pi * 587.3 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.25 * t)),
        "choir": 0.2 * (np.sin(2 * np.pi * 146.8 * t) + 0.5 * np.sin(2 * np.pi * 220 * t)),
        "timpani": 0.4 * rng.standard_normal(len(t)) * np.exp(-((t % 1.0) * 8)),
        "organ": 0.2 * np.sin(2 * np.pi * 293.7 * t) * np.minimum(1, t),
        "sub": 0.3 * np.sin(2 * np.pi * 36.7 * t),
    }
    inst = {"cellos": "cellos", "violins1": "violins", "choir": "choir", "timpani": "timpani", "organ": "organ", "sub": "synth_sub"}
    tracks = {}
    for k, x in sig.items():
        st = np.stack([x, 0.9 * x], axis=1)
        st[-int(0.05 * SR):] *= np.linspace(1, 0, int(0.05 * SR))[:, None]
        sf.write(str(d / f"{k}.wav"), st.astype(np.float32), SR, subtype="FLOAT")
        tracks[k] = {"instrument": inst[k], "file": f"{k}.wav", "events": 1}
    q = loop_s / 4
    meta = {"length_seconds": loop_s, "loop": {"start_s": 0.0, "end_s": loop_s},
            "sections": [{"name": n_, "role": r, "start_s": i * q, "end_s": (i + 1) * q}
                         for i, (n_, r) in enumerate((("A", "intro"), ("B", "build"), ("C", "climax"), ("D", "resolution")))]}
    (d / "tracks.json").write_text(json.dumps({"length_seconds": loop_s, "total_seconds": loop_s + 1, "sr": SR,
                                               "tracks": tracks, "meta": meta}), encoding="utf-8", newline="\n")
    events = [{"pitch": 50, "start": float(s), "duration": 0.5, "velocity": 90, "articulation": "hit", "track": "timpani",
               "instrument": "timpani"} for s in np.arange(0, loop_s, 1.0)]
    (d / "events.json").write_text(json.dumps({"meta": meta, "events": events}), encoding="utf-8", newline="\n")


@test
def dump_reproduces_master_and_sums():
    import contextlib
    import io
    import mix
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "tracks").mkdir()
        synthetic_loop(d / "tracks")

        def run(tag, dump):
            args = ["--theme-only", "--tracks", str(d / "tracks"), "--events", str(d / "tracks" / "events.json"),
                    "--out", str(d / tag), "--report", str(d / f"{tag}.json"), "--spectrogram", str(d / f"{tag}_s.png"),
                    "--loudness-plot", str(d / f"{tag}_l.png")]
            if dump:
                args += ["--dump-tracks", str(d / "shares")]
            with contextlib.redirect_stdout(io.StringIO()):
                mix.main(args)                              # synthetic material fails musical checks: irrelevant here
        run("plain", False)
        run("dumped", True)
        for f in ["music_theme.wav"] + [f"stems/music_theme_{s}.wav" for s in ("synth", "keys", "choir", "high", "low", "perc")]:
            assert (d / "plain" / f).read_bytes() == (d / "dumped" / f).read_bytes(), f"{f} differs with --dump-tracks"
        info = json.loads((d / "shares" / "dump.json").read_text(encoding="utf-8"))
        assert sorted(info["tracks"]) == ["cellos", "choir", "organ", "sub", "timpani", "violins1"]
        assert info["sum_residual_db"] < -150, info["sum_residual_db"]
        m = sf.read(str(d / "plain" / "music_theme.wav"), dtype="float64")[0]
        total = np.zeros_like(m)
        stems: dict[str, np.ndarray] = {}
        for tr, ti in info["tracks"].items():
            x = sf.read(str(d / "shares" / ti["file"]), dtype="float64")[0]
            assert x.shape == m.shape, (tr, x.shape, m.shape)
            assert np.any(x), f"{tr} share is silent"
            total += x
            stems[ti["stem"]] = stems.get(ti["stem"], 0) + x
        res = 10 * np.log10(np.mean((total - m) ** 2) / np.mean(m ** 2))
        assert res < -100, f"float32 shares vs 24-bit master: {res:.1f} dB"   # 24-bit quantisation of the master: ~-130
        for st, x in stems.items():
            ref = sf.read(str(d / "plain" / "stems" / f"music_theme_{st}.wav"), dtype="float64")[0]
            r = 10 * np.log10(np.mean((x - ref) ** 2) / np.mean(ref ** 2))
            assert r < -100, f"stem {st}: {r:.1f} dB"
        # the timpani share is the only perc track, so it IS the perc stem: the replayed compressor gain must match
        assert stems.keys() >= {"perc", "keys", "synth"}


# ------------------------------------------------------------------------------------------ 3. exported data
@test
def packet_stream_roundtrip():
    """opus_stream on a real ffmpeg/libopus encode: the packets + u16 index rebuild every packet, the granules
    match, and a corrupted page is refused."""
    import base64
    import struct
    import opus_stream as O
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        n = SR * 2 + 777                                  # not a whole number of packets
        t = np.arange(n) / SR
        x = np.zeros((n, 2), np.float32)
        x[: SR, 0] = 0.3 * np.sin(2 * np.pi * 440 * t[: SR])
        x[: SR, 1] = 0.2 * np.sin(2 * np.pi * 660 * t[: SR])   # the second second is digital silence
        sf.write(str(d / "x.wav"), x, SR, subtype="FLOAT")
        A.encode_opus(d / "x.wav", d / "x.ogg", 96)
        st = O.demux(d / "x.ogg")
        assert st["packet_samples"] == [960] and st["channels"] == 2
        assert st["final"] - st["pre_skip"] == n, (st["final"], st["pre_skip"], n)
        assert len(st["sizes"]) * 960 >= st["final"] > (len(st["sizes"]) - 1) * 960
        O.write_stream(st, d / "x.packets", d / "x.idx")
        sizes = O.read_index(d / "x.idx")
        blob = (d / "x.packets").read_bytes()
        assert sizes == st["sizes"] and sum(sizes) == len(blob)
        offs = np.concatenate([[0], np.cumsum(sizes)]).astype(int)
        assert all(blob[offs[i]:offs[i + 1]] == st["audio"][i] for i in range(len(sizes)))
        head = st["head"]
        assert head[:8] == b"OpusHead" and struct.unpack_from("<H", head, 10)[0] == st["pre_skip"]
        assert base64.b64decode(base64.b64encode(head)) == head
        bad = bytearray((d / "x.ogg").read_bytes())
        bad[len(bad) // 2] ^= 0xFF
        (d / "bad.ogg").write_bytes(bytes(bad))
        try:
            O.demux(d / "bad.ogg")
        except ValueError:
            pass
        else:
            raise AssertionError("a corrupted page was accepted")


def check_streams(p: Path) -> None:
    import base64
    import opus_stream as O
    piece = json.loads(p.read_text(encoding="utf-8"))
    for unit in piece["units"]:
        audio = unit["audio"]
        bf = audio["blockFrames"]
        assert bf % 960 == 0 and audio["prerollPackets"] >= 1
        for tid, a in audio["tracks"].items():
            sizes = O.read_index(p.parent / a["index"])
            assert len(sizes) == a["packetCount"], tid
            assert sum(sizes) == (p.parent / a["packets"]).stat().st_size == a["bytes"], tid
            assert a["packetSamples"] == 960 and a["finalGranule"] - a["preSkip"] == unit["frames"], tid
            assert a["packetCount"] * 960 >= a["finalGranule"] > (a["packetCount"] - 1) * 960, tid
            assert base64.b64decode(a["opusHead"])[:8] == b"OpusHead", tid
            bits = np.unpackbits(np.frombuffer(base64.b64decode(a["silence"]), np.uint8), bitorder="little")
            blocks = -(-unit["frames"] // bf)
            assert len(bits) >= blocks and not bits[blocks:].any(), tid
            assert int(bits[:blocks].sum()) == a["silentBlocks"], tid


@test
def exported_streams_are_consistent():
    """Every exported piece.v2.json: its streaming fields agree with the files next to it."""
    found = sorted(A.APP_DATA.glob("*/piece.v2.json"))
    if not found:
        print("       (no exported data yet: skipped)")
        return
    for p in found:
        check_streams(p)


if __name__ == "__main__":
    bad = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(bad)}/{len(results)} tests pass")
    sys.exit(1 if bad else 0)
