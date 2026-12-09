"""A new piece folder that builds as it stands, from one instrument to the whole orchestra.

    python music/vo.py new <id> --ensemble string-quartet --title "..." [--key "D minor"] [--bpm 72] [--metre 3/4]
    python music/vo.py new <id> --parts cello=cello_solo          # any instruments: track=instrument pairs
    python music/vo.py new --list                                 # the ensembles

Writes music/pieces/<id>/: piece.toml, score.py (the parts declared, and a four-bar sound check, I IV V I in the
key, where the music goes, so the piece renders before a note of it is composed), check.py, mix_config.json,
visual.json and a README to fill in. Then runs the score step and types the music's length into piece.toml.
It never overwrites a folder that exists.

The sound check is placed by rule, not composed: every pitched part plays chord tones in the middle of its own
range (the lowest line the roots, the highest an arpeggio, keyboards and harps the chord), a drum kit plays a
plain beat. It is there to prove that the instruments, the libraries, the render and the mix work; replace it.
"""
from __future__ import annotations

import importlib.util
import json
import keyword
import math
import re
import shutil
import sys
from pathlib import Path

MUSIC = Path(__file__).resolve().parents[1]
if str(MUSIC) not in sys.path:
    sys.path.insert(0, str(MUSIC))

from perform.instruments import describe  # noqa: E402  (the snapshot: no sample library needed)

BARS = 4
# (track, instrument, name, short, players); a section instrument (violins, horns ...) is several players
STRINGS = [("violins1", "violins", "Violins I", "Vln I", 14), ("violins2", "violins", "Violins II", "Vln II", 12),
           ("violas", "violas", "Violas", "Vla", 10), ("cellos", "cellos", "Cellos", "Vc", 8),
           ("basses", "basses", "Basses", "Cb", 6)]
WINDS = [("flutes", "flute", "Flutes", "Fl", 2), ("oboes", "oboe", "Oboes", "Ob", 2),
         ("clarinets", "clarinet", "Clarinets", "Cl", 2), ("bassoons", "bassoon", "Bassoons", "Bsn", 2)]
ENSEMBLES: dict[str, dict] = {
    # one player
    "piano": {"about": "solo piano", "parts": [("piano", "piano_concert", "Piano", "Pno", 1)]},
    "guitar": {"about": "solo classical guitar", "parts": [("guitar", "guitar_classical", "Guitar", "Gtr", 1)]},
    "harp": {"about": "solo harp", "parts": [("harp", "harp", "Harp", "Hp", 1)]},
    "organ": {"about": "church organ, manuals and pedal", "scene": "nave",
              "parts": [("organ", "organ", "Organ", "Org", 1), ("pedal", "organ_pedal", "Pedal", "Ped", 1)]},
    # duos and chamber music
    "violin-piano": {"about": "violin and piano", "parts": [("violin", "violin_solo", "Violin", "Vln", 1),
                                                            ("piano", "piano_concert", "Piano", "Pno", 1)]},
    "cello-piano": {"about": "cello and piano", "parts": [("cello", "cello_solo", "Cello", "Vc", 1),
                                                          ("piano", "piano_concert", "Piano", "Pno", 1)]},
    "piano-trio": {"about": "violin, cello and piano", "parts": [("violin", "violin_solo", "Violin", "Vln", 1),
                                                                 ("cello", "cello_solo", "Cello", "Vc", 1),
                                                                 ("piano", "piano_concert", "Piano", "Pno", 1)]},
    "string-quartet": {"about": "two violins, viola and cello",
                       "parts": [("violin1", "violin_solo", "Violin I", "Vln I", 1),
                                 ("violin2", "violin_solo", "Violin II", "Vln II", 1),
                                 ("viola", "viola_solo", "Viola", "Vla", 1), ("cello", "cello_solo", "Cello", "Vc", 1)]},
    "wind-quintet": {"about": "flute, oboe, clarinet, horn and bassoon",
                     "parts": [("flute", "flute", "Flute", "Fl", 1), ("oboe", "oboe", "Oboe", "Ob", 1),
                               ("clarinet", "clarinet", "Clarinet", "Cl", 1), ("horn", "horns", "Horn", "Hn", 1),
                               ("bassoon", "bassoon", "Bassoon", "Bsn", 1)]},
    "brass-quintet": {"about": "two trumpets, horn, trombone and tuba",
                      "parts": [("trumpet1", "trumpet_solo", "Trumpet I", "Tpt I", 1),
                                ("trumpet2", "trumpet_solo", "Trumpet II", "Tpt II", 1),
                                ("horn", "horns", "Horn", "Hn", 1), ("trombone", "trombone_tenor", "Trombone", "Tbn", 1),
                                ("tuba", "tuba", "Tuba", "Tba", 1)]},
    "sax-quartet": {"about": "soprano, alto, tenor and baritone saxophones",
                    "parts": [("soprano", "soprano_sax", "Soprano Sax", "S.Sx", 1),
                              ("alto", "alto_sax", "Alto Sax", "A.Sx", 1), ("tenor", "tenor_sax", "Tenor Sax", "T.Sx", 1),
                              ("baritone", "baritone_sax", "Baritone Sax", "B.Sx", 1)]},
    "recorder-consort": {"about": "soprano, alto, tenor and bass recorders",
                         "parts": [("soprano", "recorder_soprano", "Soprano Recorder", "S.Rec", 1),
                                   ("alto", "recorder_alto", "Alto Recorder", "A.Rec", 1),
                                   ("tenor", "recorder_tenor", "Tenor Recorder", "T.Rec", 1),
                                   ("bass", "recorder_bass", "Bass Recorder", "B.Rec", 1)]},
    "vocal-quartet": {"about": "four solo singers, SATB",
                      "parts": [("soprano", "voice_soprano", "Soprano", "S", 1), ("alto", "voice_mezzo", "Alto", "A", 1),
                                ("tenor", "voice_tenor", "Tenor", "T", 1), ("bass", "voice_bass", "Bass", "B", 1)]},
    "choir": {"about": "chamber choir of real voices", "parts": [("choir", "chamber_choir", "Chamber Choir", "Ch", 20)]},
    # bands (the game profile: a record's mastering; a studio)
    "jazz-trio": {"about": "piano, upright bass and brushes", "style": "band",
                  "parts": [("piano", "piano_concert", "Piano", "Pno", 1), ("bass", "bass_upright", "Upright Bass", "Bass", 1),
                            ("drums", "drumkit_brushes", "Drums (brushes)", "Dr", 1)]},
    "jazz-combo": {"about": "tenor sax, piano, upright bass and brushes", "style": "band",
                   "parts": [("sax", "tenor_sax", "Tenor Saxophone", "Ten", 1),
                             ("piano", "piano_concert", "Piano", "Pno", 1), ("bass", "bass_upright", "Upright Bass", "Bass", 1),
                             ("drums", "drumkit_brushes", "Drums (brushes)", "Dr", 1)]},
    "rock-band": {"about": "overdriven guitar, drawbar organ, electric bass and drum kit", "style": "band",
                  "parts": [("guitar", "guitar_overdrive", "Guitar", "Gtr", 1), ("organ", "organ_drawbar", "Organ", "Org", 1),
                            ("bass", "bass_electric_pick", "Bass", "Bass", 1), ("drums", "drumkit", "Drums", "Dr", 1)]},
    "electronic": {"about": "synth lead, pad, bass and drum kit", "style": "band",
                   "parts": [("lead", "synth_lead", "Synth Lead", "Lead", 1), ("pad", "synth_pad", "Synth Pad", "Pad", 1),
                             ("bass", "synth_bass", "Synth Bass", "Bass", 1), ("drums", "drumkit", "Drums", "Dr", 1)]},
    # orchestras
    "string-orchestra": {"about": "the string section", "parts": STRINGS},
    "chamber-orchestra": {"about": "double winds, two horns, timpani and strings",
                          "parts": WINDS + [("horns", "horns", "Horns", "Hn", 2), ("timpani", "timpani", "Timpani", "Timp", 1)]
                          + [(t, i, n, sh, max(2, p // 2)) for t, i, n, sh, p in STRINGS]},
    "orchestra": {"about": "the symphony orchestra: winds, brass, percussion, harp and strings",
                  "parts": WINDS + [("horns", "horns", "Horns", "Hn", 4), ("trumpets", "trumpets", "Trumpets", "Tpt", 3),
                                    ("trombones", "trombones", "Trombones", "Tbn", 3), ("tuba", "tuba", "Tuba", "Tba", 1),
                                    ("timpani", "timpani", "Timpani", "Timp", 1), ("cymbals", "cymbals", "Cymbals", "Cym", 1),
                                    ("bass_drum", "bass_drum", "Bass Drum", "BD", 1), ("harp", "harp", "Harp", "Hp", 1)]
                  + STRINGS},
}
ENSEMBLES["orchestra-and-choir"] = {"about": "the symphony orchestra and the chamber choir",
                                    "parts": ENSEMBLES["orchestra"]["parts"]
                                    + [("choir", "chamber_choir", "Chamber Choir", "Ch", 20)]}
BAND_INSTRUMENTS = re.compile(r"^(drumkit.*|guitar_electric|guitar_overdrive|bass_electric.*|synth_.*|rhodes|wurlitzer|"
                              r"pianet|electric_grand|organ_drawbar)$")
SECTION_PLAYERS = {"violins": 12, "violas": 10, "cellos": 8, "basses": 6, "horns": 4, "trumpets": 3, "trombones": 3,
                   "choir": 24, "chamber_choir": 20, "flute": 2, "oboe": 2, "clarinet": 2, "bassoon": 2}
FAMILY = {  # describe() family -> the app's family (label, colour): the library's colours, one per family
    "strings": ("strings", "Strings", "#E9C46A"), "woodwinds": ("woodwinds", "Woodwinds", "#7CCB8F"),
    "brass": ("brass", "Brass", "#EE7A3B"), "percussion": ("percussion", "Percussion", "#E0435A"),
    "keys": ("keys", "Keys", "#3FC8D4"), "choir": ("choir", "Voices", "#B7A6F2"),
    "mallets": ("bells", "Mallets & Bells", "#D9ECFF"), "synth": ("synth", "Synth", "#E35DCB"),
    "fx": ("synth", "Synth", "#E35DCB"), "plucked": ("plucked", "Plucked", "#F4A261")}
FAMILY_ORDER = ["bells", "woodwinds", "brass", "percussion", "keys", "plucked", "synth", "choir", "strings"]
SEAT_RULES = {"hall": {"send_front": -14, "send_back": -4, "angle_per_pan": 1.25, "r_front": 0.3, "r_back": 1.0,
                       "x_stretch": 1.75, "no_send_depth": 0.0, "min_distance": 0.13}}
SEAT_RULES["studio"] = SEAT_RULES["nave"] = SEAT_RULES["hall"]
HUMAN = {"strings": (7, 3.0), "woodwinds": (6, 3.0), "brass": (6, 3.0), "percussion": (4, 2.5), "keys": (5, 3.0),
         "plucked": (5, 3.0), "mallets": (4, 2.5), "choir": (8, 2.5), "synth": (3, 2.0), "fx": (3, 2.0)}
RESERVED = {"s", "ch", "tempo", "bar", "BARS", "build", "Score", "Changes", "HERE", "sys", "Path", "MetreMap",
            "TempoMap", "swing", "ex", "swell", "cresc", "dim"}

_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
SHARPS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLATS = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]


class ScaffoldError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------- the key and chords
def parse_key(key: str) -> tuple[int, bool, list[str]]:
    """'D minor' -> (2, True, spelling). Accepts 'Eb major', 'F# minor', 'C', 'Am'."""
    m = re.fullmatch(r"\s*([A-Ga-g])([#b]?)\s*(major|minor|maj|min|m)?\s*", key)
    if not m:
        raise ScaffoldError(f"cannot read the key {key!r} (write it like 'D minor' or 'Eb major')")
    tonic = (_PC[m.group(1).upper()] + {"#": 1, "b": -1, "": 0}[m.group(2)]) % 12
    minor = (m.group(3) or "major") in ("minor", "min", "m")
    major_tonic = (tonic + 3) % 12 if minor else tonic                 # the relative major sets the spelling
    flats = major_tonic in (5, 10, 3, 8, 1, 6) and not (major_tonic == 6 and m.group(2) == "#")
    names = list(FLATS if flats else SHARPS)
    if minor:                                                          # the leading tone is a raised seventh: C# in D minor
        names[(tonic + 11) % 12] = SHARPS[(tonic + 11) % 12]
    return tonic, minor, names


def key_name(key: str) -> str:
    tonic, minor, names = parse_key(key)
    return f"{names[tonic]} {'minor' if minor else 'major'}"


def progression(key: str) -> list[tuple[str, list[int]]]:
    """I IV V I (minor: i iv V i): [(symbol, [root, third, fifth] as pitch classes)]."""
    tonic, minor, names = parse_key(key)
    out = []
    for deg, quality in ((0, "m" if minor else ""), (5, "m" if minor else ""), (7, ""), (0, "m" if minor else "")):
        root = (tonic + deg) % 12
        third = (root + (3 if quality == "m" else 4)) % 12
        out.append((names[root] + quality, [root, third, (root + 7) % 12]))
    return out


def name(midi: int, names: list[str]) -> str:
    return f"{names[midi % 12]}{midi // 12 - 1}"


def nearest(pc: int, target: float, lo: int, hi: int) -> int | None:
    cands = [m for m in range(lo, hi + 1) if m % 12 == pc]
    return min(cands, key=lambda m: (abs(m - target), m)) if cands else None


# ---------------------------------------------------------------------------------------------- parts
def parse_metre(metre: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d+)\s*/\s*(\d+)\s*", metre)
    if not m or int(m.group(2)) not in (2, 4, 8) or not 1 <= int(m.group(1)) <= 12:
        raise ScaffoldError(f"metre {metre!r}: write it like 4/4, 3/4, 6/8 (2, 4 or 8 below)")
    return int(m.group(1)), int(m.group(2))


def resolve_parts(ensemble: str | None, extra: list[str] | None) -> tuple[list[tuple], dict]:
    """The parts of an ensemble plus track=instrument pairs; and the ensemble's settings."""
    parts: list[tuple] = []
    settings: dict = {}
    if ensemble:
        if ensemble not in ENSEMBLES:
            raise ScaffoldError(f"no ensemble '{ensemble}'; there are: {', '.join(ENSEMBLES)}")
        settings = {k: v for k, v in ENSEMBLES[ensemble].items() if k != "parts"}
        parts = [tuple(p) for p in ENSEMBLES[ensemble]["parts"]]
    for pair in extra or []:
        if "=" not in pair:
            raise ScaffoldError(f"--parts takes track=instrument pairs (cello=cello_solo), not {pair!r}")
        track, inst = (x.strip() for x in pair.split("=", 1))
        try:
            d = describe(inst)
        except KeyError:
            raise ScaffoldError(f"no instrument '{inst}' (python music/vo.py instruments lists them)") from None
        players = SECTION_PLAYERS.get(inst, 1)
        nm = re.sub(r"\s*\(.*", "", d["name"]).split(",")[0].strip()
        parts.append((track, inst, nm, track[:4].capitalize(), players))
    if not parts:
        raise ScaffoldError("name an --ensemble or some --parts (track=instrument)")
    seen = set()
    for track, inst, *_ in parts:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", track):
            raise ScaffoldError(f"track {track!r}: lower-case letters, digits and _ (it becomes a file name)")
        if track in seen:
            raise ScaffoldError(f"two tracks named {track!r}")
        seen.add(track)
        describe(inst)                                                  # raises on an unknown id
    return parts, settings


def short_name(inst: str, most: int) -> str:
    """An instrument's name for a comment: what comes before its parenthesis, cut at a word to `most` characters."""
    words, out = describe(inst)["name"].split(" (")[0].split(), ""
    for w in words:
        if len(out) + len(w) + 1 > most:
            break
        out = f"{out} {w}".strip()
    return out or inst


def variable(track: str) -> str:
    v = re.sub(r"\W", "_", track)
    return v + "_" if (keyword.iskeyword(v) or v in RESERVED) else v


def info(inst: str) -> dict:
    d = describe(inst)
    ranges = d["ranges"]
    art = "sustain" if "sustain" in ranges else next(iter(ranges))
    lo, hi = ranges[art]
    fam = d["family"]
    chordal = (not d["unpitched"]) and d["max_polyphony"] >= 4 and fam in ("keys", "plucked", "mallets", "choir", "synth")
    tuned_perc = (not d["unpitched"]) and fam == "percussion"
    return {"d": d, "art": art, "lo": int(lo), "hi": int(hi), "family": fam, "chordal": chordal,
            "tuned_perc": tuned_perc, "unpitched": bool(d["unpitched"]), "poly": d["max_polyphony"]}


def drum_keys(inst: str, lo: int, hi: int) -> dict:
    """Kick, snare and hi-hat for a drum kit (General MIDI keys, as the kits map them), else the lowest key."""
    if inst.startswith("drumkit"):
        return {"kick": 36, "snare": 38, "hat": 42}
    return {"hit": lo}


def sound_check(parts: list[tuple], key: str, num: int, den: int) -> list[str]:
    """The code lines of the four-bar sound check, one or more per part."""
    chords = progression(key)
    names = parse_key(key)[2]
    bar_units = num * 8 // den                                          # units are eighths
    beat_units = 8 // den
    infos = {p[0]: info(p[1]) for p in parts}
    lines_ = [t for t, *_ in parts if not (infos[t]["chordal"] or infos[t]["unpitched"] or infos[t]["tuned_perc"])]
    lines_.sort(key=lambda t: (infos[t]["lo"] + infos[t]["hi"]) / 2)
    has_chords = any(infos[t]["chordal"] for t, *_ in parts)
    roles = {}
    centre = {t: (infos[t]["lo"] + infos[t]["hi"]) / 2 for t in infos}
    chord_centres = [centre[t] for t, *_ in parts if infos[t]["chordal"]]
    if len(lines_) == 1:                                                # under the chords: their bass (an organ pedal)
        low = chord_centres and centre[lines_[0]] < min(chord_centres) - 5
        roles[lines_[0]] = "bass" if low else "melody"
    elif lines_:
        roles[lines_[0]] = "bass"
        roles[lines_[-1]] = "melody"
        for k, t in enumerate(lines_[1:-1]):
            roles[t] = ("inner", k)
    out = []
    for track, inst, *_ in parts:
        i, var = infos[track], variable(track)
        lo, hi, span = i["lo"], i["hi"], i["hi"] - i["lo"]
        if i["unpitched"]:
            keys = drum_keys(inst, lo, hi)
            out.append("    for bar in range(1, BARS + 1):")
            if "kick" in keys:
                out.append(f"        {var}.hits({keys['kick']}, s.at(bar), [0], vel=64)")
                if bar_units >= 4:
                    out.append(f"        {var}.hits({keys['snare']}, s.at(bar), [{bar_units // 2}], vel=56)")
                out.append(f"        {var}.hits({keys['hat']}, s.at(bar), {list(range(bar_units))}, vel=44)")
            else:
                out.append(f"        {var}.hits({keys['hit']}, s.at(bar), [0], vel=60)")
            continue
        bars = []
        if i["tuned_perc"]:                                             # timpani, bells: roots on the downbeat
            prev = None
            for _, pcs in chords:
                p = nearest(pcs[0], prev if prev is not None else lo + 0.4 * span, lo, hi) or lo
                prev = p
                bars.append(f"{name(p, names)}:{bar_units}")
            vel = 60
        elif i["chordal"]:
            for _, pcs in chords:
                root = nearest(pcs[0], lo + 0.5 * span - 4, lo, hi) or lo
                triad = [root, root + (pcs[1] - pcs[0]) % 12, root + 7]
                while triad[-1] > hi and triad[0] - 12 >= lo:
                    triad = [x - 12 for x in triad]
                triad = [x for x in triad if lo <= x <= hi]
                notes = triad
                if span >= 48 and not lines_:                           # a keyboard alone: a root in the left hand
                    bass = nearest(pcs[0], lo + 0.22 * span, lo, min(hi, triad[0] - 5))
                    if bass is not None:
                        notes = [bass] + triad
                bars.append("+".join(name(n, names) for n in notes) + f":{bar_units}")
            vel = 56
        else:
            role = roles[track]
            if role == "melody":
                for k, (_, pcs) in enumerate(chords):
                    want = lo + 0.35 * span                             # each bar's arpeggio from the same register
                    root = nearest(pcs[0], want, lo, max(lo, hi - 7)) or nearest(pcs[0], want, lo, hi) or lo
                    tones = [root, root + (pcs[1] - pcs[0]) % 12, root + 7]
                    if k == len(chords) - 1 or span < 7 or tones[-1] > hi:
                        bars.append(f"{name(root, names)}:{bar_units}")
                        continue
                    order = [0, 1, 2, 1] * 3
                    bars.append(" ".join(f"{name(tones[order[b]], names)}:{beat_units}" for b in range(num)))
                vel = 66
            else:
                prev = None
                member = 0 if role == "bass" else (1, 2, 0)[role[1] % 3]
                for _, pcs in chords:
                    if role == "bass":
                        p = nearest(pcs[0], prev if prev is not None else lo + 0.3 * span, lo, hi)
                    elif prev is None:
                        p = nearest(pcs[member], lo + 0.5 * span, lo, hi)
                    else:
                        cands = [nearest(pc, prev, lo, hi) for pc in pcs]
                        p = min((c for c in cands if c is not None), key=lambda c: abs(c - prev), default=None)
                    p = p if p is not None else lo
                    prev = p
                    bars.append(f"{name(p, names)}:{bar_units}")
                vel = 56
        out.append(f'    {var}.phrase("{" | ".join(bars)} |", s.at(1), vel={vel})')
    return out


# ---------------------------------------------------------------------------------------------- the files
def score_py(pid: str, title: str, about: str, parts: list[tuple], key: str, bpm: float, num: int, den: int) -> str:
    chords = progression(key)
    decl = []
    for track, inst, *_ in parts:
        i = info(inst)
        timing, sd = HUMAN.get(i["family"], (6, 3.0))
        extra = ", mono=True" if i["poly"] == 1 else ""
        decl.append(f'    {variable(track)} = s.part("{track}", "{inst}", timing_ms={timing}, vel_sd={sd}{extra})')
    width = max(len(x) for x in decl)
    decl = [x + " " * (width - len(x)) + "   # " + short_name(inst, max(16, 114 - width))
            for x, (_, inst, *_) in zip(decl, parts)]
    symbols = ", ".join(f'"{c}"' for c, _ in chords)
    return f'''"""{title}: {about}. The score as code (the kit: music/compose/COMPOSING.md).

    python music/vo.py score {pid}        # writes events.json and score.mid next to this file
    python music/vo.py build {pid}        # libraries, score, check, render, mix (add --app for the visualizer)

Made by `python music/vo.py new`: the players are declared, and a four-bar sound check (I IV V I in {key_name(key)})
stands where the music goes, so the piece builds before a note of it is composed. Replace the sound check with the
music, set BARS, the tempo and the metre, and write the sections, the chords and the keys the app shows.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))                      # music/

from compose import Changes, Score, cresc, dim, ex, swell, swing, voicings  # noqa: E402,F401
from core.timemap import MetreMap, TempoMap  # noqa: E402

BARS = {BARS}


def build() -> Score:
    tempo = TempoMap.constant({bpm:g})
    s = Score("{pid}", {json.dumps(title)}, tempo, MetreMap.common({num}, {den}), key="{key_name(key)}", length_bars=BARS)

    # The players: track, instrument id (`python music/vo.py instruments <id>`; read the instrument's README
    # before writing its part: its weak registers, where its dynamics change colour, its articulations)
{chr(10).join(decl)}

    ch = Changes(s)                                            # the chord table (the app shows it; bass lines,
    ch.rows(1, [{symbols}])                    # comping and pads can be drawn from it)
    ch.write()

    # ---- the sound check: replace it with the music ----
{chr(10).join(sound_check(parts, key, num, den))}
    # ----

    s.section("A", "Sound check", 1, BARS, role="intro")
    s.key_change(1, "{key_name(key)}")
    return s


if __name__ == "__main__":
    print(build().write(HERE))                                 # {{'notes': ..., 'length_seconds': ..., 'bars': ...}}
'''


def check_py(pid: str, title: str, parts: list[tuple], seconds: float) -> str:
    plays = ", ".join(f'"{t}": "A"' for t, *_ in parts)
    lo, hi = math.floor(seconds * 0.8), math.ceil(seconds * 1.25)
    return f'''"""{title}, the check step. Exits 1 on any failure; writes check_report.json next to this file.

    python music/vo.py check {pid}        (run the score step first; the playability check needs the libraries)

The kit's general checks (events.json is what score.py writes, determinism, playability by each instrument's own
rules, the bars and the length, the sections, the chords, piece.toml's length, who plays where, humanization), then
the rules this piece sets itself: write each intent that can fail as one line (music/compose/COMPOSING.md).
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))                      # music/
sys.path.insert(0, str(HERE))

import score as score_mod  # noqa: E402
from compose.checks import Check  # noqa: E402

c = Check(HERE, score_mod.build)
c.general(bars=score_mod.BARS, seconds=({lo}, {hi}),      # the length you intend, in seconds
          plays={{{plays}}})          # track -> the sections it plays in
# The piece's own rules, one line each, for example:
#   c.pitch_range("violin", "G3", "E6")        a part stays where its instrument sounds best (its README says where)
#   c.breath("flute", 9.0)                     a wind player or a singer gets a rest of 0.2 s every 9 s at least
#   c.one_at_a_time("sax")                     a monophonic line never overlaps itself
#   c.loudest("piano", 100)                    a part never goes past a velocity
#   c.check("the last chord is the tonic", ..., value)
sys.exit(c.finish())
'''


def piece_toml(pid: str, title: str, about: str, key: str, settings: dict, seconds: float, tail: float,
               credits: list[dict]) -> str:
    style = settings.get("style", "classical")
    scene = settings.get("scene") or ("studio" if style == "band" else "hall")
    cred = "".join(f'\n[[credits]]\nwhat = {json.dumps(c["what"])}\nsource = {json.dumps(c["source"])}\n'
                   f'licence = {json.dumps(c["licence"])}\n' for c in credits)
    return f'''# {title}: {about}. Made by `python music/vo.py new`; read by music/vo.py.
id = "{pid}"
title = {json.dumps(title)}
composer = "Claude (virtual orchestra)"
kind = "original"            # composed here
loop = false                 # it ends
length_seconds = {seconds:.2f}       # the music's length: the check step holds it against the score (it prints the number)
key = "{key_name(key)}"
mixer = "stream"             # music/mix/stream_mix.py (mix_config.json: the profile, seats, room)
scene = "{scene}"               # the visualizer's room: hall, studio or nave
version = "v1"
{cred}
[steps]
score = ["score.py"]
check = "check.py"
mix_config = "mix_config.json"   # merged over music/mix/stream_config.json, key by key

[[steps.render]]                 # one dry WAV per track in music/out/{pid}/tracks
events = "events.json"
out = "tracks"
tail = {tail:g}                     # seconds rendered after the last note (the longest ring)
'''


def mix_config(settings: dict) -> dict:
    if settings.get("style") == "band":
        return {"_doc": "What differs from the streaming mixer's defaults (music/mix/stream_config.json): a band in a "
                        "studio. The game profile (stem compressors, glue, a true-peak limiter) mastered to -16.5 LUFS "
                        "as Lemon Street is; a live room of 1.1 s. Seats, gains and stems are the defaults until the "
                        "piece is balanced by measurement (music/compose/COMPOSING.md, 'The mix'; Lemon Street's "
                        "mix_config.json is the worked example).",
                "profile": "game", "hall": {"rt60": 1.1, "predelay": 0.012}, "master": {"target_lufs": -16.5}}
    return {"_doc": "What differs from the streaming mixer's defaults (music/mix/stream_config.json): nothing yet. "
                    "The classical profile: no compressors, no limiter, one gain for the whole piece so its loudest "
                    "peak sits at -1 dBTP; an orchestra's seats in a 2.4 s hall. Every instrument is calibrated per "
                    "note, so the balance is the score's and this file's work, set by measurement (The Far Shore's "
                    "mix_config.json is the worked example for an orchestra).",
            "profile": "classical"}


def visual_json(pid: str, parts: list[tuple], settings: dict) -> dict:
    families, tracks, keymaps, unpitched = {}, {}, {}, []
    for track, inst, nm, short, players in parts:
        d = describe(inst)
        fam, label, colour = FAMILY.get(d["family"], ("keys", "Keys", "#3FC8D4"))
        families[fam] = {"label": label, "colour": colour, "order": FAMILY_ORDER.index(fam) + 1}
        tracks[track] = {"name": nm, "short": short, "family": fam, "players": players}
        if d["unpitched"]:
            unpitched.append(track)
            km = live_keymap(inst)
            if km:
                keymaps[track] = km
    scene = settings.get("scene") or ("studio" if settings.get("style") == "band" else "hall")
    return {"_doc": f"How the app shows each track (read by music/export/stream_export.py). Made by `vo new`: "
                    f"names, families (the library's colours), players; a seat comes from the mix's pan and hall "
                    f"send, and a 'seat' override ({{x, y, z}}) moves one. The figure on the stage comes from the "
                    f"instrument's visual kind (VISUAL_KIND in music/export/app_export.py).",
            "families": dict(sorted(families.items(), key=lambda kv: kv[1]["order"])), "tracks": tracks,
            "keymaps": keymaps, "unpitched": unpitched, "motif_name": "",
            "seat_rules": SEAT_RULES[scene] | {"_doc": "as The Far Shore's (see its visual.json)"},
            "audio": {"codec": "libopus", "bitrate_kbps": 96, "envelope_hz": 50, "envelope_floor_db": -80}}


def live_keymap(inst: str) -> dict:
    """A key-mapped instrument's key names, if it can be opened here (it may need its sample library)."""
    try:
        from core.registry import create
        km = create(inst).describe().get("keymap") or {}
        return {str(k): (v.get("name", "") if isinstance(v, dict) else str(v)) for k, v in km.items()}
    except Exception:  # noqa: BLE001  (no library on this machine: the app then shows key numbers)
        return {}


def readme(pid: str, title: str, about: str, parts: list[tuple], key: str) -> str:
    rows = "\n".join(f"| `{t}` | `{i}` | {n} | {p} |" for t, i, n, _, p in parts)
    return f"""# {title}

{about[0].upper() + about[1:]}, in {key_name(key)}. Made by `python music/vo.py new`; at the moment the score is a
four-bar sound check (I IV V I) that proves the instruments, the libraries, the render and the mix work.

| Track | Instrument | Name | Players |
| --- | --- | --- | --- |
{rows}

## The piece, bar by bar

(What the music is: its form, its sections, its themes, where it goes.)

## Measured

(The check step, the mix report: loudness, true peak, the limiter; the balance by section; what was changed
because of a measurement.)

## What an ear should check first

Nobody heard this piece while it was written. Where to listen, in minutes and seconds, for what the numbers cannot
say: whether the tune is a tune, whether the balance is right, whether a legato sounds played.
"""


# ---------------------------------------------------------------------------------------------- make
def credits_for(parts: list[tuple]) -> list[dict]:
    """[[credits]] for the libraries with an attribution licence that the parts' instrument folders use."""
    sys.path.insert(0, str(MUSIC / "tools"))
    import fetch_libraries as fl
    man = fl.manifest()
    m = fl.library_map()
    out = []
    for lib in sorted({lib for _, inst, *_ in parts for lib in m[inst]["libraries"]}):
        lic = man[lib].get("license", "")
        if "BY" not in lic.upper():
            continue
        users = sorted({describe(inst)["name"].split(" (")[0] for _, inst, *_ in parts if lib in m[inst]["libraries"]})
        out.append({"what": ", ".join(users), "source": f"{man[lib]['title']}, {man[lib]['author']}",
                    "licence": lic})
    return out


def load_score(folder: Path):
    spec = importlib.util.spec_from_file_location(f"_vo_new_{folder.name.replace('-', '_')}", folder / "score.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make(pid: str, title: str | None = None, ensemble: str | None = None, parts: list[str] | None = None,
         key: str = "D minor", bpm: float | None = None, metre: str = "4/4", about: str | None = None,
         pieces: Path | None = None) -> dict:
    """Write the folder, run the score step, type the length into piece.toml. Returns what was written."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", pid):
        raise ScaffoldError(f"piece id {pid!r}: lower-case letters, digits and hyphens (it is a folder and an address)")
    folder = (pieces or MUSIC / "pieces") / pid
    if folder.exists():
        raise ScaffoldError(f"{folder} exists already: pick another id (nothing was overwritten)")
    plist, settings = resolve_parts(ensemble, parts)
    if not ensemble and any(BAND_INSTRUMENTS.match(i) for _, i, *_ in plist):
        settings["style"] = "band"
    parse_key(key)
    num, den = parse_metre(metre)
    title = title or pid.replace("-", " ").title()
    about = about or settings.get("about") or ", ".join(n for _, _, n, *_ in plist)
    bpm = bpm or (104 if settings.get("style") == "band" else 72)
    tail = min(20.0, max(6.0, math.ceil(max(describe(i)["tail"] for _, i, *_ in plist) + 2)))
    folder.mkdir(parents=True)

    def put(name: str, text: str) -> None:
        (folder / name).write_text(text, encoding="utf-8", newline="\n")

    try:
        credits = credits_for(plist)
        put("score.py", score_py(pid, title, about, plist, key, bpm, num, den))
        put("piece.toml", piece_toml(pid, title, about, key, settings, 0.0, tail, credits))
        built = load_score(folder).build().write(folder)                # the score step: events.json, score.mid
        seconds = float(built["length_seconds"])
        put("piece.toml", piece_toml(pid, title, about, key, settings, seconds, tail, credits))
        put("check.py", check_py(pid, title, plist, seconds))
        put("mix_config.json", json.dumps(mix_config(settings), indent=1, ensure_ascii=False) + "\n")
        put("visual.json", json.dumps(visual_json(pid, plist, settings), indent=1, ensure_ascii=False) + "\n")
        put("README.md", readme(pid, title, about, plist, key))
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)                       # nothing half-written stays behind
        raise
    return {"ok": True, "piece": pid, "folder": folder, "title": title, "ensemble": ensemble,
            "style": settings.get("style", "classical"),
            "parts": [{"track": t, "instrument": i, "name": n, "players": p} for t, i, n, _, p in plist],
            "key": key_name(key), "bpm": bpm, "metre": f"{num}/{den}", "notes": built["notes"],
            "length_seconds": seconds, "files": sorted(p.name for p in folder.iterdir())}


def list_ensembles() -> list[dict]:
    return [{"name": k, "about": v["about"], "style": v.get("style", "classical"),
             "parts": [f"{t}={i}" for t, i, *_ in v["parts"]]} for k, v in ENSEMBLES.items()]
