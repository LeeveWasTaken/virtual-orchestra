"""Tests for the app exporter of stream-mixed pieces (stream_export.py).

    python music/export/test_stream_export.py        # exits 1 on failure (about 25 s)

Needs ffmpeg with libopus, no sample libraries. A synthetic piece of two units (short tracks from the mixer's test
kit: tones, and cymbals of noise) is mixed by the streaming mixer and exported into a temporary folder; then:
1. both steps exit 0 and the export's own checks pass;
2. piece.v2.json is valid against the schema, has both units, the orchestra in family order and every event as a note;
3. every track's packet file, index, granules and silence bitmap agree with the unit;
4. pieces.json lists the piece with its units, and a format-2-only piece gets no format-1 path;
5. a second export writes the same bytes;
6. a track that is tacet in a unit (mixed in the other one only) gets a stream of silence there, so both units have
   the whole orchestra;
7. the first unit's chords, keys and motif statements (written into its events the way the composition kit writes
   them) are in the document with the right labels, times and notes; the second unit has none and exports with
   empty lists, as a symphony does;
8. the pieces of that: chord symbols, the score's clock through a tempo change, a pause and a 2/4 bar, and the rule
   that gives a statement its bars and notes;
9. the codec check: a healthy noise-like track passes it although its waveform comes back with a few dB of SNR,
   and a track 1 dB too loud, with its channels swapped, with another track's audio or coded at 16 kbps does not.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
MUSIC = HERE.parent
for _p in (str(HERE), str(MUSIC), str(MUSIC / "mix")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np  # noqa: E402

import core.paths as P  # noqa: E402
import opus_stream as O  # noqa: E402
import stream_export as E  # noqa: E402
import stream_mix as X  # noqa: E402
import test_stream_mix as K  # noqa: E402  (the mixer's test kit: synthetic renders)
from core.schema import load_schema, validate  # noqa: E402

results: list[tuple[str, bool, str]] = []
NAMES = ["violins1", "cellos", "flute", "timpani", "cymbals"]
TACET = "timpani"                                                       # mixed in unit i only
NOISE = "cymbals"                                                       # bursts of noise: what a codec keeps least of
UNITS = [("i", "I. First", 6.0, 3), ("ii", "II. Second", 4.0, 5)]          # id, title, seconds, seed
BPM, BPB = 120.0, 4
VISUAL = {
    "families": {"woodwinds": {"label": "Woodwinds", "colour": "#7CCB8F", "order": 2},
                 "percussion": {"label": "Percussion", "colour": "#E0435A", "order": 4},
                 "strings": {"label": "Strings", "colour": "#E9C46A", "order": 6}},
    "tracks": {"violins1": {"name": "Violins I", "short": "Vln I", "family": "strings", "players": 14},
               "cellos": {"name": "Cellos", "short": "Vc", "family": "strings", "players": 8},
               "flute": {"name": "Flute", "short": "Fl", "family": "woodwinds", "players": 2},
               "timpani": {"name": "Timpani", "short": "Timp", "family": "percussion", "players": 2},
               "cymbals": {"name": "Cymbals", "short": "Cym", "family": "percussion", "players": 1}},
    "keymaps": {}, "unpitched": ["cymbals"], "stem_labels": {"high": "High", "low": "Low", "perc": "Percussion"},
    "seat_rules": {"send_front": -14, "send_back": -4, "angle_per_pan": 1.25, "r_front": 0.3, "r_back": 1.0,
                   "x_stretch": 1.75, "no_send_depth": 0.0, "min_distance": 0.13},
    "audio": {"codec": "libopus", "bitrate_kbps": 96, "envelope_hz": 50, "envelope_floor_db": -80},
}


def test(fn):
    try:
        fn()
        results.append((fn.__name__, True, ""))
        print(f"  ok   {fn.__name__}")
    except Exception as e:  # noqa: BLE001
        results.append((fn.__name__, False, f"{type(e).__name__}: {e}"))
        print(f"  FAIL {fn.__name__}: {type(e).__name__}: {e}")
        traceback.print_exc(limit=4)
    return fn


def build(root: Path) -> tuple[Path, Path, Path]:
    """A piece folder 'synthetic' with two units, its renders, and the app data folder."""
    pieces, outs, data = root / "pieces", root / "out", root / "data"
    pd = pieces / "synthetic"
    pd.mkdir(parents=True)
    toml = ['id = "synthetic"', 'title = "Synthetic"', 'subtitle = "a test piece"', 'composer = "Nobody"', 'kind = "original"',
            'loop = false', 'key = "C minor"', 'mixer = "stream"', 'scene = "studio"', 'version = "v0"', 'source = "test kit"', ""]
    for k, (uid, title, _sec, _seed) in enumerate(UNITS):
        toml += ["[[units]]", f'id = "{uid}"', f'title = "{title}"', f'tracks = "{uid}/tracks"', f'events = "{uid}/events.json"']
        toml += ["attacca_next = true", ""] if k == 0 else [""]
    toml += ["[[credits]]", 'what = "Everything"', 'source = "this test"', 'licence = "CC0"', "", "[steps]", 'mix_config = "mix_config.json"', ""]
    (pd / "piece.toml").write_text("\n".join(toml), encoding="utf-8", newline="\n")
    X.write_json(pd / "mix_config.json", {"hall": {"rt60": 0.9}, "profile": "classical"})
    X.write_json(pd / "visual.json", VISUAL)
    for uid, _title, seconds, seed in UNITS:
        names = NAMES if uid == "i" else [n for n in NAMES if n != TACET]      # the timpani are tacet in the second unit
        folder = K.make_tracks(outs / "synthetic" / uid / "tracks", names, seconds=seconds, tail=1.0, seed=seed, special=False)
        ev = json.loads((folder / "events.json").read_text(encoding="utf-8"))
        bars = int(round(seconds * BPM / 60 / BPB))
        bar_s = 60 / BPM * BPB
        for k, e in enumerate(ev["events"]):
            e["pitch"] = float(K.ORCHESTRA[e["track"]][2] + k % 5)
            e["velocity"] = 60.0 + k % 40
            if e["track"] == "flute" and k % 2:
                e["expr"] = [[0.0, 0.5], [1.0, 1.0]]
        meta = {"title": f"Synthetic {uid}", "bpm": BPM, "beats_per_bar": BPB, "bars": bars, "length_seconds": seconds,
                "sections": [{"name": "A opening", "letter": "A", "title": "opening", "role": "intro", "start_bar": 1, "end_bar": 1,
                              "start_s": 0.0, "end_s": bar_s},
                             {"name": "B rest", "letter": "B", "title": "rest", "role": None, "start_bar": 2, "end_bar": bars,
                              "start_s": bar_s, "end_s": seconds}],
                "key_changes": [{"bar": 1, "key": "Bb minor", "start_s": 0.0}]}
        if uid == "i":                 # what a composed piece's score declares (the kit: Score.chord, key_change, motif)
            meta["key_changes"].append({"bar": 3, "key": "Bb minor -> C minor (F7 G7)", "start_s": 2 * bar_s})
            meta["harmony"] = HARMONY
            meta["leitmotif"] = MOTIFS
        (pd / uid).mkdir()
        X.write_json(pd / uid / "events.json", {"meta": meta, "events": ev["events"]})
    return pd, outs, data


# The first unit: three bars of 2 s (120 to the quarter, 4/4); section A is bar 1, section B bars 2 and 3.
HARMONY = [{"bar": 2, "beat": 2, "beats": 2, "chord": "Abmaj7", "bass": "Ab"},          # out of order on purpose
           {"bar": 1, "beat": 0, "beats": 4, "chord": "Cm", "bass": "C"},
           {"bar": 2, "beat": 0, "beats": 2, "chord": "Bb7#11", "bass": "D"},
           {"bar": 3, "beat": 0.5, "beats": 3.5, "chord": "G7b9", "bass": "G2", "bass_pc": 7}]
MOTIFS = [{"bar": 1, "tracks": ["violins1", "flute"], "form": "the idea, in Bb minor", "key": "Bb minor"},
          {"bar": 2, "tracks": ["cellos"], "form": "the answer", "key": "Bb minor", "name": "Answer", "bars": 1},
          {"bar": 2, "tracks": ["violins1", "timpani"], "form": "the idea again", "key": "Bb minor"}]


def sha(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}


STATE: dict = {}
_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
STATE["tmp"] = _TMP.name


@test
def mix_and_export_a_two_unit_piece():
    root = Path(STATE["tmp"])
    pd, outs, data = build(root)
    keep = (P.PIECES, P.OUT)
    P.PIECES, P.OUT = pd.parent, outs
    try:
        K_log, X.log = X.log, (lambda *a: None)
        try:
            assert X.main(["--piece", "synthetic"]) == 0, "the streaming mix failed"
        finally:
            X.log = K_log
        E_log, E.log = E.log, (lambda *a: None)
        try:
            code = E.main(["--piece", "synthetic", "--out", str(data)])
            first = sha(data)
            code2 = E.main(["--piece", "synthetic", "--out", str(data)])
        finally:
            E.log = E_log
    finally:
        P.PIECES, P.OUT = keep
    rep = json.loads((pd / "app_export_report.json").read_text(encoding="utf-8"))
    bad = [(c["check"], c["value"]) for c in rep["checks"] if not c["pass"]]
    assert code == 0 and code2 == 0 and rep["pass"] and not bad, f"exit {code}/{code2}, failed checks {bad}"
    STATE.update(pd=pd, outs=outs, data=data, first=first, report=rep)


@test
def document_is_valid_and_complete():
    data, pd = STATE["data"], STATE["pd"]
    doc = json.loads((data / "synthetic" / "piece.v2.json").read_text(encoding="utf-8"))
    errs = validate(doc, load_schema("piece-v2"))
    assert not errs, errs[:3]
    assert doc["format"] == 2 and doc["loop"] is False and doc["scene"] == "studio" and doc["composer"] == "Nobody"
    assert doc["key"] == "C minor" and doc["credits"][0]["licence"] == "CC0"
    assert [t["id"] for t in doc["tracks"]] == ["flute", "timpani", "cymbals", "violins1", "cellos"], "family order, then the visual order"
    assert [t["visual"] for t in doc["tracks"]] == ["section", "kettles", "cymbals", "section", "section"]
    assert [t["pitched"] for t in doc["tracks"]] == [True, True, False, True, True]
    assert all(t["pitchRange"][0] <= t["pitchRange"][1] and len(t["colour"]) == 7 and "lufs" in t for t in doc["tracks"])
    assert sorted(s["id"] for s in doc["stems"]) == ["high", "low", "perc"] and all(s["fade"] is None for s in doc["stems"])
    assert [u["id"] for u in doc["units"]] == ["i", "ii"] and doc["units"][0].get("attaccaNext") is True
    assert "attaccaNext" not in doc["units"][1]
    assert doc["exprCurves"] == [[[0.0, 0.5], [1.0, 1.0]]], "one curve, shared by both units"
    for u, (uid, title, seconds, _seed) in zip(doc["units"], UNITS):
        dump = json.loads((STATE["outs"] / "synthetic" / "mix" / uid / "shares" / "dump.json").read_text(encoding="utf-8"))
        events = json.loads((pd / uid / "events.json").read_text(encoding="utf-8"))["events"]
        n = u["notes"]
        cnt = len(n["start"])
        assert u["title"] == title and u["frames"] == dump["frames"] and abs(u["length"] - dump["frames"] / 48000) < 1e-9
        assert cnt == len(events) and all(len(v) == cnt for v in n.values()), "every event is a note; equal columns"
        assert n["id"] == list(range(cnt)) and all(a <= b for a, b in zip(n["start"], n["start"][1:]))
        assert all(0 <= t < len(doc["tracks"]) for t in n["track"]) and set(n["cell"]) == {-1}
        assert all(0 <= a < len(doc["articulations"]) for a in n["articulation"])
        assert any(e >= 0 for e in n["expr"]) and all(-1 <= e < len(doc["exprCurves"]) for e in n["expr"])
        tl = u["timeline"]
        assert len(tl["bars"]["t"]) == int(round(seconds * BPM / 60 / BPB)) and abs(tl["end"] - seconds) < 1e-9
        assert [s["letter"] for s in u["sections"]] == ["A", "B"] and u["keys"][0] == {"start": 0.0, "bar": 1, "label": "B♭ minor"}
        hop = 48000 // u["envelopes"]["hz"]
        assert all(len(base64.b64decode(e)) == u["frames"] // hop for e in u["envelopes"]["tracks"].values())
        assert len(u["overview"]["db"]) == u["frames"] // 12000
    STATE["doc"] = doc


@test
def chords_keys_and_motifs_reach_the_document():
    doc, rep = STATE["doc"], STATE["report"]
    first, second = doc["units"]
    order = [t["id"] for t in doc["tracks"]]
    # ---- a unit whose score declares nothing exports as before: empty lists, no note in a motif, one plain key
    assert second["harmony"] == [] and second["motifs"] == [] and set(second["notes"]["motif"]) == {-1}
    assert second["keys"] == [{"start": 0.0, "bar": 1, "label": "B♭ minor"}]
    assert rep["units"]["ii"]["chords"] == 0 and rep["units"]["ii"]["motifs"] == []
    assert not [c for c in rep["checks"] if c["check"].startswith("ii:") and ("chord" in c["check"] or "motif" in c["check"])]
    # ---- keys: a way between two keys keeps its arrow, the chords in brackets are the detail
    assert first["keys"] == [{"start": 0.0, "bar": 1, "label": "B♭ minor"},
                             {"start": 4.0, "bar": 3, "label": "B♭ minor → C minor", "detail": "F7 G7"}]
    # ---- chords: in order of time, on their beats, with flats and sharps set and a bass that is not the root
    got = [(c["start"], c["end"], c["bar"], c["beat"], c["chord"], c["label"], c["bass"], c["slash"]) for c in first["harmony"]]
    assert got == [(0.0, 2.0, 1, 0, "Cm", "Cm", "C", ""), (2.0, 3.0, 2, 0, "Bb7#11", "B♭7♯11", "D", "/D"),
                   (3.0, 4.0, 2, 2, "Abmaj7", "A♭maj7", "A♭", ""), (4.25, 6.0, 3, 0.5, "G7b9", "G7♭9", "G2", "")], got
    # ---- motif statements: counted per name, each with what its tracks play in its bars
    n = first["notes"]
    def played(tracks, t0, t1):
        return [i for i in n["id"] if order[n["track"][i]] in tracks and t0 - 0.05 <= n["start"][i] < t1 - 0.05]
    # in the order they sound: the second statement of the idea (bar 2, the timpani at 2.15 s) before the cellos' answer
    want = [("Statement 1", None, 1, ["violins1", "flute"], played(["violins1", "flute"], 0.0, 2.0), 0),      # bar 1: its section ends there
            ("Statement 2", None, 2, ["violins1", "timpani"], played(["violins1", "timpani"], 2.0, 6.0), 2),  # to the end of section B
            ("Statement 1", "Answer", 2, ["cellos"], played(["cellos"], 2.0, 4.0), 1)]                        # "bars": 1
    assert len(first["motifs"]) == 3 and all(len(w[4]) >= 2 for w in want), [len(w[4]) for w in want]
    for k, (m, (label, name, bar, tracks, ids, declared)) in enumerate(zip(first["motifs"], want)):
        assert (m["kind"], m["label"], m.get("name"), m["bar"], m["tracks"], m["notes"]) == ("statement", label, name, bar, tracks, ids), m
        assert m["key"] == "B♭ minor" and m["form"] == MOTIFS[declared]["form"].replace("Bb", "B♭")
        assert m["start"] == min(n["start"][i] for i in ids) and abs(m["end"] - max(n["start"][i] + n["duration"][i] for i in ids)) < 1e-5
        assert all(n["motif"][i] == k for i in ids)
    assert sum(1 for v in n["motif"] if v >= 0) == sum(len(w[4]) for w in want), "no other note is in a motif"
    names = [c["check"] for c in rep["checks"] if c["check"].startswith("i:") and ("chord" in c["check"] or "motif" in c["check"])]
    assert len(names) == 4, names          # in order and inside; on their beats; statements have notes; inside the unit
    assert rep["units"]["i"]["chords"] == 4 and [m["label"] for m in rep["units"]["i"]["motifs"]] == ["Statement 1", "Statement 2", "Statement 1"]


@test
def chord_symbols_and_the_scores_clock():
    assert E.chord_text("C#dim7") == ("C♯°7", 1) and E.chord_text("Fhd7") == ("Fø7", 5) and E.chord_text("DmM7") == ("Dm(maj7)", 2)
    assert E.chord_text("Bb7#11") == ("B♭7♯11", 10) and E.chord_text("Eb7b5b9") == ("E♭7♭5♭9", 3) and E.chord_text("F6/9") == ("F6/9", 5)
    assert E.chord_text("C/Bb") == ("C/B♭", 0) and E.chord_text("N.C.") == ("N.C.", None) and E.chord_text("Bbm6") == ("B♭m6", 10)
    assert E.chord_slash({"bass": "F"}, 5) == "" and E.chord_slash({"bass": "Bb"}, 5) == "/B♭" and E.chord_slash({"bass": "C#3"}, 9) == "/C♯"
    assert E.chord_slash({"bass": "D2", "bass_pc": 2}, 3) == "/D" and E.chord_slash({"bass_pc": 10}, 0) == "/B♭" and E.chord_slash({}, 0) == ""
    # 60 to the quarter for two bars of 4/4, half a second of air, then twice as fast: a bar of 2/4 and one of 4/4
    from core.timemap import MetreMap, TempoMap, timeline
    tempo = TempoMap().tempo(0.0, 60.0).tempo(8.0, 120.0).pause(8.0, 0.5)
    metre = MetreMap([(1, 4, 4), (3, 2, 4), (4, 4, 4)])
    meta = {"tempo_map": tempo.to_dict(), "length_qn": 14.0,
            "metre": {"changes": [list(c) for c in metre.changes], "pickup_qn": 0.0, "beat_qn": {}},
            "harmony": [{"bar": 2, "beat": 2, "beats": 2, "chord": "G7", "bass": "G"}, {"bar": 3, "beat": 0, "beats": 2, "chord": "C", "bass": "E"},
                        {"bar": 4, "beat": 1.5, "beats": 2.5, "chord": "F", "bass": "F"}]}
    clock = E.ScoreClock(meta)
    tl = timeline(tempo, metre, 14.0)
    assert tl["bars"]["t"] == [0.0, 4.0, 8.5, 9.5] and tl["end"] == 11.5
    assert [round(clock.seconds(clock.qn(b)), 6) for b in (1, 2, 3, 4)] == tl["bars"]["t"], "the clock and the bar table agree"
    got = [(c["start"], c["end"], c["label"], c["slash"]) for c in E.unit_harmony(meta, clock)]
    # the chord before the pause ends before it (8.0), the next one starts after it (8.5)
    assert got == [(6.0, 8.0, "G7", ""), (8.5, 9.5, "C", "/E"), (10.25, 11.5, "F", "")], got
    assert abs(clock.bar_end(2) - 8.0) < 1e-9 and abs(clock.bar_end(4) - 11.5) < 1e-9
    try:
        clock.qn(9)
        raise AssertionError("a bar the unit does not have must be refused")
    except SystemExit as e:
        assert "bar 9" in str(e)


@test
def a_statement_gets_its_bars_and_notes():
    # four bars of 2 s; one section over bars 1 and 2, none over bars 3 and 4
    meta = {"bpm": 120.0, "beats_per_bar": 4, "bars": 4,
            "sections": [{"name": "A", "start_bar": 1, "end_bar": 2, "start_s": 0.0, "end_s": 4.0}]}
    notes = [(0, -0.03), (0, 1.0), (1, 1.5), (0, 1.97), (0, 3.0), (1, 3.5), (0, 3.96), (0, 5.0), (1, 6.5), (0, 7.9)]   # track, start

    def run(entries, default_name=""):
        cols = {"id": list(range(len(notes))), "track": [t for t, _ in notes], "start": [s for _, s in notes],
                "duration": [0.4] * len(notes), "motif": [-1] * len(notes)}
        found, missing = E.unit_motifs({**meta, "leitmotif": entries}, cols, ["a", "b"], E.ScoreClock(meta), default_name)
        return found, missing, cols["motif"]

    # to the end of its section; a note humanized to just before its bar is the bar's, one just before the next bar is not
    found, missing, col = run([{"bar": 1, "tracks": ["a"], "form": "f", "key": "C major"}])
    assert [m["notes"] for m in found] == [[0, 1, 3, 4]] and not missing and col == [0, 0, -1, 0, 0, -1, -1, -1, -1, -1]
    assert found[0]["start"] == -0.03 and found[0]["end"] == 3.4 and found[0]["tracks"] == ["a"] and "name" not in found[0]
    # the next statement that shares a track ends it; one on another track does not
    found, _, _ = run([{"bar": 1, "tracks": ["a"], "form": "", "key": ""}, {"bar": 2, "tracks": ["b"], "form": "", "key": ""},
                       {"bar": 2, "tracks": ["a", "b"], "form": "", "key": ""}])
    assert [(m["label"], m["bar"], m["tracks"], m["notes"]) for m in found] == [
        ("Statement 1", 1, ["a"], [0, 1]), ("Statement 2", 2, ["a", "b"], [3, 4, 5]), ("Statement 3", 2, ["b"], [5])], found
    # outside any section: two bars; end_bar and bars say it exactly; the piece's name for its motif, or the entry's own
    found, _, _ = run([{"bar": 3, "tracks": ["a", "b"], "form": "", "key": ""}], "The tune")
    assert [m["notes"] for m in found] == [[6, 7, 8, 9]] and found[0]["name"] == "The tune" and found[0]["tracks"] == ["a", "b"]
    found, _, _ = run([{"bar": 4, "tracks": ["a", "b"], "form": "", "key": ""}])          # the unit ends: no bar 5 to reach into
    assert [m["notes"] for m in found] == [[8, 9]]
    found, _, _ = run([{"bar": 1, "tracks": ["a"], "end_bar": 4, "name": "Fate", "form": "", "key": ""},
                       {"bar": 1, "tracks": ["b"], "bars": 1, "kind": "answer", "form": "", "key": ""}], "The tune")
    assert [(m["kind"], m["label"], m["name"], m["notes"]) for m in found] == [
        ("statement", "Statement 1", "Fate", [0, 1, 3, 4, 6, 7, 9]), ("answer", "Answer", "The tune", [2])], found
    # a statement whose tracks play nothing there is reported, not written; a track the piece does not have is nobody
    found, missing, _ = run([{"bar": 4, "tracks": ["b", "nobody"], "form": "", "key": ""}, {"bar": 3, "tracks": ["nobody"], "form": "", "key": ""}])
    assert [m["tracks"] for m in found] == [["b"]] and missing == [{"bar": 3, "tracks": ["nobody"]}]


@test
def the_codec_check_is_fair_to_noise_and_still_a_check():
    import soundfile as sf
    rep, outs = STATE["report"], STATE["outs"]
    t = rep["units"]["i"]["tracks"]
    # the noise-like track comes back with far less waveform SNR than the tones, and passes
    tones = min(t[k]["snr_db"] for k in t if k != NOISE)
    assert t[NOISE]["snr_db"] < tones - 6 and t[NOISE]["snr_db"] < 16, (t[NOISE]["snr_db"], tones)
    assert all(v["spectrum_rms_db"] < 0.8 and abs(v["level_db"]) < 0.1 for v in t.values()), {k: v["spectrum_rms_db"] for k, v in t.items()}
    u = rep["units"]["i"]
    assert u["decoded_sum_spectrum_rms_db"] < 0.3 and abs(u["decoded_sum_level_db"]) < 0.05
    # with this much noise in the mix the old judgement of the sum's waveform (residual below -20 dB) fails a healthy export
    assert u["decoded_sum_residual_db"] > -20, u["decoded_sum_residual_db"]
    # the waveform residual of the sum is the tracks' own codec noise added up, nothing else
    assert abs(u["decoded_sum_residual_db"] - u["tracks_own_errors_sum_db"]) < 0.5, (u["decoded_sum_residual_db"], u["tracks_own_errors_sum_db"])
    names = [c["check"] for c in rep["checks"]]
    assert f"i/{NOISE}: decoded level and spectrum = the share's (band energies per 20 ms, weighted rms)" in names
    assert not [c for c in names if TACET in c and c.startswith("ii/") and "spectrum" in c], "a tacet track has no spectrum to compare"
    # ---- and it is still a check: the same decodes with a fault in them
    shares = outs / "synthetic" / "mix" / "i" / "shares"
    ogg = outs / "synthetic" / "app_export" / "ogg" / "i"
    def pair(name):
        x, _ = sf.read(str(shares / f"{name}.flac"), dtype="float32", always_2d=True)
        return x, E.decode_audio(ogg / f"{name}.ogg")
    x, y = pair(NOISE)
    good = E.spectrum_error(x, y)["rms_db"]
    assert abs(good - t[NOISE]["spectrum_rms_db"]) < 1e-3
    loud = E.spectrum_error(x, y * 10 ** (1 / 20))
    assert 0.9 < loud["rms_db"] < 1.0 + 2 * good and abs(loud["level_db"] - 1.0) < 0.05, loud       # 1 dB too loud reads 1 dB
    assert E.spectrum_error(x, pair("cellos")[1])["rms_db"] > 3.0, "another track's audio"
    low = Path(STATE["tmp"]) / "low.ogg"
    E.encode_opus(shares / f"{NOISE}.flac", low, 16)
    assert E.spectrum_error(x, E.decode_audio(low)[: len(x)])["rms_db"] > 3.0, "coded at 16 kbps: the top of the spectrum is gone"
    xv, yv = pair("violins1")                                   # seated left of the middle: its channels differ
    assert E.spectrum_error(xv, yv)["rms_db"] < 0.5 < E.spectrum_error(xv, yv[:, ::-1])["rms_db"], "channels swapped"
    assert E.spectrum_error(x, x)["rms_db"] == 0.0 and E.spectrum_error(np.zeros((9600, 2), np.float32), y[:9600]) is None


@test
def streams_match_the_units():
    doc, base = STATE["doc"], STATE["data"] / "synthetic"
    for u in doc["units"]:
        audio = u["audio"]
        assert audio["blockFrames"] == 4800 and audio["prerollPackets"] == 50 and sorted(audio["tracks"]) == sorted(NAMES)
        for tid, a in audio["tracks"].items():
            ogg = STATE["outs"] / "synthetic" / "app_export" / "ogg" / u["id"] / f"{tid}.ogg"
            assert "file" not in a and ogg.exists() and not list(base.rglob("*.ogg")), f"{tid}: the Ogg file stays out of the app's data"
            sizes = O.read_index(base / a["index"])
            assert len(sizes) == a["packetCount"] and sum(sizes) == (base / a["packets"]).stat().st_size == a["bytes"], tid
            assert a["finalGranule"] - a["preSkip"] == u["frames"] and a["packetSamples"] == 960, tid
            assert a["packetCount"] * 960 >= a["finalGranule"] > (a["packetCount"] - 1) * 960, tid
            st = O.demux(ogg)
            assert (base / a["packets"]).read_bytes() == b"".join(st["audio"]) and base64.b64decode(a["opusHead"]) == st["head"], tid
            bits = np.unpackbits(np.frombuffer(base64.b64decode(a["silence"]), np.uint8), bitorder="little")
            blocks = -(-u["frames"] // 4800)
            assert len(bits) >= blocks and not bits[blocks:].any() and int(bits[:blocks].sum()) == a["silentBlocks"], tid
            assert bits[blocks - 1] == 1, f"{tid}: the unit ends in silence (the hall has rung out)"
            if u["id"] == "ii" and tid == TACET:                    # a track that does not play: a stream of silence, never decoded
                assert a["silentBlocks"] == blocks, "every block of a tacet track is in the silence bitmap"
                assert not np.frombuffer(base64.b64decode(u["envelopes"]["tracks"][tid]), np.uint8).any()
            else:
                assert a["silentBlocks"] < blocks, tid


@test
def index_lists_the_piece_and_a_second_export_is_identical():
    data = STATE["data"]
    index = json.loads((data / "pieces.json").read_text(encoding="utf-8"))
    assert len(index) == 1
    e = index[0]
    assert e["id"] == "synthetic" and e["pathV2"] == "synthetic/piece.v2.json" and "path" not in e
    assert e["kind"] == "original" and e["composer"] == "Nobody" and e["loop"] is False
    assert [u["id"] for u in e["units"]] == ["i", "ii"] and all(u["length"] > 0 for u in e["units"])
    again = sha(data)
    assert again == STATE["first"], [k for k in again if again[k] != STATE["first"].get(k)]


if __name__ == "__main__":
    _TMP.cleanup()
    bad = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(bad)}/{len(results)} tests pass")
    sys.exit(1 if bad else 0)
