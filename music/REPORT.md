# The virtual orchestra: report

**What exists now.** A virtual orchestra of 105 instrument voices in 35 folders (`music/instruments/`), each built,
calibrated and tested on its own.

**The honest headline.** Nothing here was heard by its makers. Every judgement below is a measurement or an argument
from how real instruments behave.

Each instrument can be heard alone in its audition: `music/instruments/<name>/audition/<id>_v<N>.wav` (highest N is
current; `_dry` without the hall), rendered by the folder's `make_audition.py`.

## 1. The sound source, and why

**A hybrid** (`music/CONTRACT.md`):

* **CC0 samples played by our own sampler** for everything a real orchestra records well: the pipe organ, strings,
  brass, woodwinds, piano, tubular bells, harp, timpani, percussion. The sources are the VS Chamber Orchestra: Community Edition
  (VSCO 2 CE) and the Versilian Community Sample Library (VCSL), both by Versilian Studios. Both were already on this
  machine, so nothing was downloaded. Both are CC0: commercial use with no conditions. The samples are only an input to
  the render; none is redistributed.
* **Procedural synthesis (our own code)** where no CC0 recording exists: the choir (neither library has voices),
  the church bell (modal synthesis of a cast bell, minor-third tierce and all), celesta and music box, the synth
  layer, risers and sub booms. The hall reverb is a generated impulse response, not a third-party one.
* There is no FluidSynth or SoundFont. `music/core/` reads the libraries' SFZ files and WAVs directly: an SFZ parser, a
  band-limited windowed-sinc resampler, and a multi-sample player with layer crossfades, expression, legato and releases.

The shared core was written before any instrument existed. All instruments are measured with one yardstick: the
same loudness reference (-20 LUFS for a mid-range note at velocity 96), pitch meter and click detector. Four flaws
in that yardstick were found by the instrument agents and fixed centrally.

## 2. The orchestra: per-instrument quality notes

All 19 test suites pass (0 failures; the first 17 were re-run independently by the lead, the two v2 additions by their
own runs and the full build). "Spread" = loudness spread across the range at velocity 96; "dyn" = loudness gained
from velocity 30 to 120; pitch = worst measured error after calibration (the raw libraries were up to 17-19 cents off
and 7-20 dB uneven). **v2** marks what the first piece, a game theme, used in its second version.

| Instrument (id) | v2 | Source | Range | Checks | Pitch / spread / dyn | Weakest point (its own self-critique) |
| --- | --- | --- | --- | --- | --- | --- |
| organ, organ_pedal | yes | VSCO Keys/Organ (soft flute 8', full principal chorus, 16' pedal) | C2-C7, C1-G3 | 212 | 1.7 c / <= 0.8 dB / 13-14 dB (swell box) | dense loud chords are held by an output limiter; the soft stop is one nearly pure flute rank |
| church_bell | yes | procedural modal bell | D2-D4 | 113 (tower_bells) | <= 1.6 c on prime, nominal, hum and tierce / 0.9 dB / 14 dB | not fitted to a real bell recording (none exists in the libraries); its ring is cut at 15 s (a real one sings 30-60 s) |
| tubular_bells | yes | VCSL Tubular Bells 1-3 | C4-F5 | (tower_bells) | 0.7 c (mode 4) / 0.5 dB / 16 dB | round robins come from different recording sessions; the top notes' virtual pitch can sound flat (as on real chimes) |
| violins | yes | VSCO ensembles | G3-G6 | 156 | 2.7 c / 1.7 dB / 20-26 dB | legato is a 70-160 ms crossfade (no recorded transitions) |
| violas | yes | VSCO ensembles | C3-E6 | 263 | 2.6 c / 1.4 dB / 22.6 dB | the two dynamic layers beat at mf; marcato onset may sound doubled |
| cellos | yes | VSCO ensembles | C2-G5 | 144 | 4.1 c / 1.4 dB / 18.1 dB | spiccato lands within 0.3 ms of the beat; legato synthetic; two recorded dynamics |
| basses | yes | VSCO solo contrabass made into 3 "desks" | E1-C4 | 195 | 1.7 c / 1.0-1.7 dB / 16-20 dB | one player multiplied: exposed notes may sound like one thick bass |
| horns (a4) | yes | VSCO solo horn | F2-F5 | 103 | 4.2 c / 1.6 dB / 18 dB | no recordings between C4 and D5: those notes are transposed up to 8 semitones |
| trumpets (a3) | yes, low | VSCO solo trumpet | F#3-D6 | 119 | 2.3 c / 1.2 dB / 24 dB | true ff not recorded: EQ plus a brass-steepening model |
| trombones (a3) | yes, lead | VSCO tenor trombones | Bb1-D5 | 106 | 2.1 c / 0.9 dB / 21 dB | high ff lacks 3-8 kHz bite (v2 keeps them low, where they are strongest) |
| tuba | yes | VSCO | D1-F4 | 141 | 3.9 c / 2.0 dB / 20 dB | D1-G1 come from one unsteady pedal take, flattened |
| clarinet, bassoon (a2) | yes | VSCO | D3-G6, Bb1-E5 | 308 (woodwinds) | 2.6 c / 1.7-4.7 dB / 16-22 dB | legato is a phase-aligned crossfade |
| flute, oboe (a2) | v1 only (revived as v5 for Beethoven 5) | VSCO | C4-C7, Bb3-F6 | 342 (woodwinds, all four) | loudness rises with velocity at every semitone; colour continuous across the layers | fast exposed passagework; the low flute is weak and breathy (see the folder's README) |
| piano_felt, piano_concert | yes | VCSL Steinway B | A0-C8 | 186 | 2.9 c / 5.3, 4.0 dB / 21, 18 dB | three recorded layers, one round robin; felt is derived |
| choir (SATB) | yes, mostly T/B | procedural: glottal sources, formants, 6-12 singers per part | E2-B5 | 230 | 4.0 c / 2.4-5.7 dB / 22 dB | **no consonants or breaths: exposed and dry it reads as synthetic**; singers beat against each other |
| timpani | yes | VCSL Timpani 2 (rolls built stroke by stroke) | D2-A3 | 65 | 0.24 c / 1.6 dB / 16 dB | loud low strokes dip ~20 cents flat for 0.3 s |
| taiko, bass_drum, snare | taiko, bass drum | VCSL + VSCO drums, procedural taiko boom | key maps | 399 | onsets within 1.6 ms of the beat | **no taiko recording exists**: a giant ethnic drum plus a synthesised boom |
| cymbals, fx | yes | VCSL cymbals and gongs, VSCO legacy gong, procedural fx | key maps | 261 | swells peak within 21 ms; tonal fx on D/F/A within 13 c | **no tam-tam exists**: a large gong pitched down |
| synth_sub | yes | procedural | C1-G3 | 191 (synth) | 0.03 c; no aliasing (-122 dB) | (arp and pad: v1 only) |
| music_box, coins | once, far away; sparse | procedural; VCSL + VSCO | | 202 (bells) | 0.2 c | coin clinks may read as tiny bells |
| piccolo, contrabassoon | no (Beethoven 5, finale) | VSCO piccolo (ten recordings, one dynamic); the contrabassoon is derived: the bassoon at half speed | D5-C8, Bb0-Bb3 | 536 (woodwinds, all six) | 0.7-0.9 c held; velocity steps monotonic at every semitone | the contrabassoon was never compared with a real one; the piccolo's colour does not change with velocity |
| trombone_alto, trombone_tenor, trombone_bass | no (Beethoven 5, finale) | VSCO tenor trombone; alto and bass derived from it, ff partials partly synthesised | A2-F5, E2-D5, Bb1-G4 | 464 (trombones, all four ids) | 1.0-1.4 c held; -20 LUFS at velocity 96 at every semitone | the synthesised ff partials and the alto's top fifth |
| xylophone, marimba, vibraphone | no (added for the app's palette) | VCSL | F4-C8, F2-C7, F3-F6 | 246 (mallets) | tuned to A4 = 440 by measurement | one take per bar and dynamic (round robin borrows the neighbouring bar); rolls and the vibraphone's motor are models; loud xylophone chords hit the safety limiter |
| celesta, glockenspiel, harp, synth_arp, synth_pad | v1 only | | | (bells, harp, synth) | | retired in v2: the "magic" palette |

Dropped as unconvincing: muted horns, muted trumpets, cello marcato, the piccolo. Every folder's README holds its
iterations with before -> after numbers (at least three each) and its full self-critique.

**Judged by ear (the owner, 2026-12-06):** the auditions of the flute and oboe (v5) and of the xylophone, marimba
and vibraphone (v1) "sound good". That is the only listening verdict on these five; the points their self-critiques
list as unjudged (the mallet rolls, the vibraphone's synthesised motor, fast exposed woodwind passagework) were not
commented on one by one.

## 3. Licences

| Source | Licence | Commercial use |
| --- | --- | --- |
| VSCO 2 CE (Versilian Studios), pinned commit 6dd651d | CC0 1.0; its readme permits any use, asks not to sell the samples themselves and asks for credit and a link (given in `CREDITS.md`) | yes; only rendered music is shared |
| VCSL (Versilian Studios), pinned commit c1ea7bc | CC0 1.0, "no royalties, no credit, no special terms" (credited anyway) | yes |
| Everything procedural: choir, church bell, music box, synths, fx, the hall impulse response, all DSP, the scores | our own code and its output | yes |

`CREDITS.md` lists every source per instrument, including the libraries added since (24 are pinned in
`music/libraries.json`; `docs/LIBRARIES.md` has each one's licence). The libraries live outside the repository:
`python music/tools/fetch_libraries.py` gets them on another machine, `python music/vo.py libraries <piece> --fetch`
only those a piece needs.

## 4. What could not be judged without ears

* **The synthetic voices**: the choir, the church bell, the taiko boom and the fx were designed from published
  acoustics and checked against targets, never against a recording.
* **Realism of legato**: every slur is a crossfade.

## 5. Known gaps

* The church bell's ring is capped at 15 s; a longer, natural decay would need longer files.
