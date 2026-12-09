# Credits and licences

The orchestra renders music from these sources. No sample file is redistributed, in this repository or anywhere
else; only the project's own code, measurements and (when exported) rendered audio, which may be shared.

| What | Source | Licence | Notes |
| --- | --- | --- | --- |
| The cathedral pipe organ (Keys/Organ: manuals and 16' pedal; VCSL holds byte-identical copies), strings (violins, violas, cellos, basses), French horns, trumpets, trombones, tuba, flute, oboe, clarinet, bassoon, harp (two alternate takes), snare takes, a bell-tree take, and the VSCO 1 legacy percussion folder: the large gong that plays the tam-tam, suspended-cymbal roll crescendos, the giant ethnic drum under the taiko and the impact body | **VS Chamber Orchestra: Community Edition (VSCO 2 CE) 1.1**, Versilian Studios: recorded by Sam Gossner and Simon Dalzell (Ivy Audio), sample cutting by Elan Hickler / Soundemote. https://github.com/sgossner/VSCO-2-CE (commit 6dd651d), homepage http://vis.versilstudios.net/vsco-community.html | **CC0 1.0** (public domain dedication). Its readme permits use "for ANY purpose", asks not to sell the samples themselves (only rendered music is shared) and asks for credit and a link, given here | Used only to render the music; no sample file is redistributed |
| Grand piano (Steinway B), tubular bells (Tubular Bells 1, 2 and 3-Legacy), concert harp, timpani, glockenspiel, mark tree, bell tree, finger cymbals, hand chimes, bass drums, frame drum, toms, snares, suspended and clash cymbals, gongs | **Versilian Community Sample Library (VCSL)**, Versilian Studios LLC and contributors. https://github.com/sgossner/VCSL (commit c1ea7bc) | **CC0 1.0** ("you can do whatever you want with these sounds (even make commercial software), no royalties, no credit, no special terms"; we credit it anyway) | Used only to render the music |
| Choir, the church bell (modal synthesis of a cast bell), celesta, music box, coin clinks (in part), dark synth layer (sub bass, arpeggio, pad), the organ's synthetic 32' (optional), risers, downlifter, sub booms, the hall reverb | Procedural synthesis in `music/instruments/{choir,tower_bells,bells,synth,organ,cymbals_fx,drums}/` and `music/core/reverb.py` | Our own code and its output: the project's own | No third-party recordings, presets or impulse responses |

Exact folders and files per instrument: each `music/instruments/<name>/README.md`. Pinned library versions:
`music/libraries.json`.

Requested attribution (VSCO 2 CE readme): samples by Versilian Studios / Sam Gossner and Ivy Audio / Simon Dalzell,
http://vis.versilstudios.net/vsco-community.html

## Instruments added after version 0.1

| Instrument | Source | Licence | Notes |
| --- | --- | --- | --- |
| Harpsichord (`harpsichord`) | VCSL, `Chordophones/Zithers`: the harpsichord of unknown make as the main instrument, the Flemish one (8' and 4') through `params` | CC0-1.0 | `music/instruments/harpsichord/README.md` |
| Recorder consort (`recorder_soprano`, `_alto`, `_tenor`, `_bass`) | VCSL, `Aerophones/Edge-blown Aerophones`: the four baroque recorders | CC0-1.0 | `music/instruments/recorders/README.md` |
| Small percussion (`aux_percussion`, `hand_drums`, `toms`: 48 key-mapped sounds) | VCSL struck idiophones and membranophones; VSCO 2 CE percussion and miscellany | CC0-1.0 | `music/instruments/small_percussion/README.md` |
| Solo violin (`violin_solo`) | VSCO 2 CE, `Strings/Solo Violin` | CC0-1.0 | `music/instruments/solo_violin/README.md` |
| Solo cello and viola (`cello_solo`, `viola_solo`) | Karoryfer x bigcat cello; TinySOL (Ircam) | CC0-1.0; CC BY 4.0 | TinySOL's attribution is below; the viola's short notes and pizzicato are derived. `music/instruments/solo_strings/README.md` |
| Guitars (`guitar_electric`, `guitar_overdrive`, `guitar_acoustic`, `guitar_classical`) | Karoryfer Black And Green Guitars (recorded by Brian Wood) and Shinyguitar (played by D. Smolken); University of Iowa Musical Instrument Samples, guitar (Lawrence Fritts) | CC0-1.0; free for any use | `guitar_overdrive` is the clean electric guitar through an amplifier modelled in our own code. `music/instruments/guitars/README.md` |
| Ukulele and banjo (`ukulele`, `banjo`) | FreePats Ukulele (recorded by Mateusz Dąbrowski); ganjo (itsclipping), a six-string guitar-banjo | CC0-1.0 | `music/instruments/ukulele_banjo/README.md` |
| Rhythm basses (`bass_electric`, `bass_electric_pick`, `bass_upright`) | Karoryfer Black And Blue Basses and Meatbass | CC0-1.0 | `music/instruments/rhythm_bass/README.md` |
| Drum kit (`drumkit`, `drumkit_brushes`) | Karoryfer Big Rusty Drums | CC0-1.0 | `music/instruments/drumkit/README.md` |
| Jazz drum kit (`drumkit_jazz`) | Versilian Studios and Karoryfer Samples, Virtuosity Drums 0.925 (played by Austin McMahon) | CC0-1.0 | `music/instruments/drumkit/README.md` |
| Electric pianos (`rhodes`, `wurlitzer`, `electric_grand`, `pianet`) | jRhodes3d (Jeff Learman); Greg Sullivan's E-Pianos | CC BY 4.0; CC BY | attributions below. `music/instruments/epianos/README.md` |
| Pianos (`piano_kawai`, `piano_upright`) | VCSL Kawai grand and upright pianos; VSCO 2 CE upright | CC0-1.0 | `music/instruments/piano/README.md` |
| Organs (`organ_drawbar`, `organ_chamber`) | the drawbar organ is our own synthesis; the chamber organ is VCSL's Renaissance Organ | (synthesis); CC0-1.0 | `music/instruments/organ_extra/README.md` |
| Synthesizers (`synth_lead`, `synth_bass`, `synth_keys`, `synth_strings`) | our own synthesis | (synthesis) | `music/instruments/synth/README.md` |
| Saxophones (`soprano_sax`, `alto_sax`, `tenor_sax`, `baritone_sax`, `saxello`) | VCSL tenor saxophone and saxello; Karoryfer Weresax (alto) and Bear Sax (baritone); MTG Solo Sax (soprano) | CC0-1.0; CC BY 4.0 for MTG | attribution below. `music/instruments/saxophones/README.md` |
| Bass clarinet and English horn (`bass_clarinet`, `english_horn`) | University of Iowa Musical Instrument Samples, bass clarinet; the English horn is derived from the VSCO 2 CE oboe; TinySOL as a reference | free for any use; CC0-1.0; CC BY 4.0 | `music/instruments/woodwinds/README.md` |
| Solo and muted brass (`trumpet_solo`, `trumpet_muted`, `horn_muted`) | VSCO 2 CE trumpet and horn, open and muted; TinySOL | CC0-1.0; CC BY 4.0 | `music/instruments/trumpets/README.md`, `music/instruments/horns/README.md` |
| Accordion, harmonica, bagpipe (`accordion`, `harmonica`, `bagpipe`) | TinySOL accordion; VCSL Hohner harmonicas; FreePats Bagpipe (FreePats Button Accordion HN was measured, not used) | CC BY 4.0; CC0-1.0 | attribution below. `music/instruments/reeds/README.md` |
| Folk and plucked (`kalimba`, `mbira`, `dan_tranh`, `psaltery`, `folk_harp`, `strumstick`, `balafon`) | VCSL | CC0-1.0 | `music/instruments/folk/README.md` |
| Steel pan, hand chimes, wine glasses (`steel_pan`, `hand_chimes`, `wine_glasses`) | jSteelDrum (Jeff Learman); VCSL | public domain (Unlicense); CC0-1.0 | `music/instruments/mallets/README.md` |
| Sung voices (`voice_soprano`, `voice_mezzo`, `voice_tenor`, `voice_bass`, `chamber_choir`; `voice_legato`) | VocalSet 1.1 (Wilkins, Seetharaman, Wahl, Pardo; Northwestern University); Karoryfer legato vocal tutorial samples | CC BY 4.0; CC0-1.0 | attribution below; the recordings are changed (notes cut out of exercises, put on pitch, levelled, looped). `music/instruments/voice/README.md` |

Attributions the CC BY sources ask for, wherever these instruments are heard:
- Rhodes: jRhodes3d by Jeff Learman, https://github.com/sfzinstruments/jlearman.jRhodes3d (CC BY 4.0).
- Wurlitzer, electric grand, Pianet: samples by Greg Sullivan, http://www.sullivang.net/ (CC BY).
- Accordion, solo viola and what else names TinySOL above: Carmine Emanuele Cella, Daniele Ghisi, Vincent Lostanlen,
  Fabien Lévy, Joshua Fineberg and Yan Maresz, "TinySOL: an audio dataset of isolated musical notes" (version 6.0),
  Ircam, Zenodo, doi:10.5281/zenodo.3685367 (CC BY 4.0).
- Soprano saxophone: Music Technology Group, Universitat Pompeu Fabra, MTG Solo Sax, packaged by kinwie (CC BY 4.0).
- Solo voices and chamber choir: Julia Wilkins, Prem Seetharaman, Alison Wahl and Bryan Pardo, "VocalSet: A
  Singing Voice Dataset", Proc. ISMIR 2018, doi:10.5281/zenodo.1442513 (CC BY 4.0). Notes were cut from the
  exercises, retuned, levelled and looped; the singers are anonymous in the dataset.

## Sample libraries added for the everyday instruments (2026-12-07)

Downloaded from their authors with the owner's approval, pinned by size and sha256 in `music/libraries.json`, the
licence of each read in its own archive or on its own page. The instruments built from them are in the table above
(2026-12-08); the FreePats accordion was measured but is in no render yet.

| For | Source | Licence | Notes |
| --- | --- | --- | --- |
| Clean electric guitars (two hollowbodies) | **Karoryfer Black And Green Guitars 1.000**, Karoryfer Samples (D. Smolken). https://github.com/sfzinstruments/karoryfer.black-and-green-guitars | CC0-1.0 |  |
| Acoustic archtop guitar, microphone and pickup | **Karoryfer Shinyguitar 1.002**, Karoryfer Samples (D. Smolken). https://github.com/sfzinstruments/karoryfer.shinyguitar | CC0-1.0 |  |
| Classical guitar | **University of Iowa Musical Instrument Samples: Guitar (mono 16-bit 44.1 kHz)**, University of Iowa Electronic Music Studios (Lawrence Fritts). https://theremin.music.uiowa.edu/sound%20files/MIS/Piano_Other/guitar/Guitar.mono.1644.1.zip | free for any use (the page: no restrictions; no formal licence) | The page: the recordings "may be downloaded and used for any projects, without restrictions". No formal licence: fetched from the source, never redistributed as files |
| Electric bass: fingers (hollowbody) and pick (solidbody) | **Karoryfer Black And Blue Basses 1.002**, Karoryfer Samples (D. Smolken). https://github.com/sfzinstruments/karoryfer.black-and-blue-basses | CC0-1.0 |  |
| Upright bass, pizzicato and arco | **Karoryfer Meatbass 1.001**, Karoryfer Samples (D. Smolken). https://github.com/sfzinstruments/karoryfer.meatbass | CC0-1.0 |  |
| Drum kit: sticks, brushes, mallets | **Karoryfer Big Rusty Drums 1.100**, Karoryfer Samples (D. Smolken). https://github.com/sfzinstruments/karoryfer.big-rusty-drums | CC0-1.0 |  |
| Jazz drum kit, many dynamic layers | **Virtuosity Drums 0.925**, Versilian Studios and Karoryfer Samples. https://versilian-studios.com/Distro/Virtuosity_Drums_v0.925.zip | CC0-1.0 |  |
| Rhodes electric piano | **jRhodes3d**, Jeff Learman. https://github.com/sfzinstruments/jlearman.jRhodes3d | CC-BY-4.0 | Attribution required: jRhodes3d by Jeff Learman, https://github.com/sfzinstruments/jlearman.jRhodes3d |
| Wurlitzer EP200, Yamaha CP80, Hohner Pianet T | **Greg Sullivan's E-Pianos**, Greg Sullivan. https://github.com/sfzinstruments/GregSullivan.E-Pianos | CC-BY (3.0 in the repository, 4.0 on the author's site) | Attribution required: Greg Sullivan, http://www.sullivang.net/ |
| Solo cello, recorded without vibrato | **Karoryfer x bigcat cello 1.001**, Karoryfer Samples and bigcat instruments. https://github.com/sfzinstruments/karoryfer-bigcat.cello | CC0-1.0 |  |
| Single notes at pp, mf, ff: viola, cello, accordion, horn, alto sax and nine more | **TinySOL**, Ircam: Carmine Emanuele Cella, Daniele Ghisi, Vincent Lostanlen, Fabien Levy, Joshua Fineberg, Yan Maresz. https://zenodo.org/records/3685367/files/TinySOL.tar.gz | CC-BY-4.0 | Attribution required: Cella, Ghisi, Lostanlen, Lévy, Fineberg, Maresz, "TinySOL: an audio dataset of isolated musical notes" (version 6.0), Zenodo, doi:10.5281/zenodo.3685367 |
| Alto saxophone | **Karoryfer Weresax 1.003**, Karoryfer Samples (D. Smolken). https://github.com/sfzinstruments/karoryfer.weresax | CC0-1.0 |  |
| Baritone saxophone | **Karoryfer Bear Sax 1.004**, Karoryfer Samples (D. Smolken). https://github.com/sfzinstruments/karoryfer.bear-sax | CC0-1.0 |  |
| Soprano, alto, tenor and baritone saxophone | **MTG Solo Sax**, Music Technology Group, Universitat Pompeu Fabra; packaged by kinwie. https://github.com/sfzinstruments/MTG.SoloSax | CC-BY-4.0 | Attribution required: Music Technology Group, Universitat Pompeu Fabra (sounds from Freesound pack 20251), packaged by kinwie |
| Bass clarinet, loud notes only | **University of Iowa Musical Instrument Samples: Bass Clarinet (ff, stereo)**, University of Iowa Electronic Music Studios (Lawrence Fritts). https://theremin.music.uiowa.edu/sound%20files/MIS%20Pitches%20-%202014/Woodwinds/Bass%20Clarinet/BassClarinet.ff.stereo.zip | free for any use (the page: no restrictions; no formal licence) | As the Iowa guitar |
| Tenor ukulele | **FreePats Ukulele (2026-08-11)**, FreePats project. https://github.com/freepats/ukulele1 | CC0-1.0 |  |
| Tenor steel pan | **jSteelDrum v2**, Jeff Learman. https://github.com/sfzinstruments/jlearman.SteelDrum | Unlicense (public domain) |  |
| Six-string guitar-banjo | **ganjo**, itsclipping. https://github.com/sfzinstruments/ganjo | CC0-1.0 |  |
| Button accordion | **FreePats Button Accordion HN (2024-03-29)**, FreePats project. https://github.com/freepats/button-accordion-HN | CC0-1.0 |  |
| Bagpipe in G | **FreePats Bagpipe (2026-08-06)**, FreePats project. https://github.com/freepats/bagpipe | CC0-1.0 |  |

## Sample libraries added for the voice (2026-12-08)

Downloaded from their authors with the owner's approval and pinned by size and sha256 in `music/libraries.json`.
The sung voices in the table above are built from them (2026-12-09).

| For | Source | Licence | Notes |
| --- | --- | --- | --- |
| Solo singers: 20 voices, five vowels, several techniques | **VocalSet: A Singing Voice Dataset (version 1.1)**, Julia Wilkins, Prem Seetharaman, Alison Wahl and Bryan Pardo, Northwestern University. https://zenodo.org/records/1442513 | CC-BY-4.0 | Attribution required: Wilkins, Seetharaman, Wahl and Pardo, "VocalSet: A Singing Voice Dataset", ISMIR 2018, Zenodo, doi:10.5281/zenodo.1442513 |
| One voice on "a" with recorded legato transitions | **Legato vocal tutorial samples** (the "a" of Hadzi-Fia), Karoryfer Samples (D. Smolken). https://github.com/sfzinstruments/legato_vocal_tutorial | CC0-1.0 |  |

## Scores of the classics

| What | Source | Licence | Notes |
| --- | --- | --- | --- |
| Beethoven, Symphony No. 5 in C minor, Op. 67: movement I (Allegro con brio) | **Mutopia Project, piece 941**: typeset by Stelios Samelis, adapted to LilyPond 2.16.2 by Johannes Heinecke, from the Breitkopf & Härtel complete edition (1862-1865). https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=941 | **Public Domain** ("placed in the public domain by the typesetter") | The LilyPond files are kept unmodified in `music/pieces/beethoven-5/source/` (`SOURCE.md`: URLs, sha256); their MIDI file is used only to verify the import |
| Beethoven, Symphony No. 5: movement II (Andante con moto) | **Mutopia Project, piece 1437**: the same typesetters and edition. https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=1437 | **Public Domain** | as above |
| Beethoven, Symphony No. 5: movements III and IV (Scherzo and finale), from the complete score | **Brandon Amaro's MuseScore edition**, musescore.com score 7878515 (user "omega13a"), MusicXML written by MuseScore Studio 4.7.3 on 2026-06-28. https://musescore.com/user/41033328/scores/7878515 | **CC0 1.0** (the page's "Creative Commons copyright waiver"; on IMSLP as #1043778, "Public Domain (dedicated)") | `music/pieces/beethoven-5/source/SOURCE.md` has the hash and what the file holds |
| Tempi | Beethoven's own metronome marks (1817): I half note = 108; II eighth note = 92, Più moto 116 | Public Domain | The editions' hidden MIDI tempi are not used |
| Reading the scores | LilyPond 2.24.4 (https://lilypond.org), used as a tool at import time only; not shipped | GPL 3 (the tool; its output, our event logs and scores, carries no licence of its own) | `music/perform/importers/lilypond.py` |

## The Orchestra Visualizer (app/)

| What | Source | Licence |
| --- | --- | --- |
| Rendering | PixiJS 8 (https://pixijs.com) | MIT |
| Fonts | Cinzel (Natanael Gama), Cormorant Garamond (Christian Thalmann), Inter (Rasmus Andersson), bundled via @fontsource | SIL Open Font License 1.1 |
| Audio | Rendered from this repository's own mix (`music/export/app_export.py`); no library sample is shipped | as above |
| Everything else (scenery, textures, particles) | Procedural, our own code | ours |

