# Sample libraries

The orchestra began with two CC0 libraries, VSCO 2 Community Edition and VCSL (pinned git commits in
`music/libraries.json`; Beethoven needs only these). On 2026-12-07 the owner lifted the limit to those
two and approved the first set below, for the everyday instruments an orchestra library does not have.

Status of the first set (the voices came later and have their own section below): all 20 downloaded on 2026-12-07 from the addresses below (5.5 GiB of archives, 7.0 GiB
unpacked), each pinned by size and sha256 in `music/libraries.json`. The licence was read in every archive (17 carry
a licence file that says what the table says) or, for the three that carry none, on the source's own page (TinySOL:
Zenodo's record, CC BY 4.0; the two University of Iowa sets: its page, "used for any projects, without
restrictions"). Instruments were built from 19 of them by 2026-12-08 (`CREDITS.md` says which; the FreePats
accordion was measured but is in no render yet). Nobody has heard these libraries: what they are good for is
decided by measurement when an instrument is built, as with the first two.

`python music/tools/fetch_libraries.py` gets and checks them; `--check` lists what is found where.

The rule for which libraries may be used: free to download from their author, and usable in music and in an
app that may be shared or sold. That is CC0 or public domain, attribution licences (credited in `CREDITS.md`), and
"free for any use" statements. Not: non-commercial licences, share-alike licences, samples locked in a player, or
copies not offered by the author. The owner approves each download. Libraries are never committed to this
repository; on this machine they sit beside the first two.

## The first set

The three FreePats entries were fetched from the project's own repositories at pinned commits (the same samples
as the .7z releases named here, which need 7-Zip to unpack).

| For | Library | Licence | Size | Download (the author's own) |
|---|---|---|---|---|
| Clean electric guitar | Karoryfer Black And Green Guitars | CC0 | 459 MiB | https://github.com/sfzinstruments/karoryfer.black-and-green-guitars/releases/download/v1.000/Karoryfer_Black_And_Green_Guitars_1000.zip |
| Acoustic guitar (an archtop, microphone and pickup) | Karoryfer Shinyguitar | CC0 | 351 MiB | https://github.com/sfzinstruments/karoryfer.shinyguitar/releases/download/v1.002/Karoryfer.Shinyguitar.v1.002.zip |
| Classical guitar | University of Iowa MIS, Guitar (mono 16-bit) | free for any use | 114 MiB | https://theremin.music.uiowa.edu/sound%20files/MIS/Piano_Other/guitar/Guitar.mono.1644.1.zip |
| Electric bass, fingers and pick | Karoryfer Black And Blue Basses | CC0 | 961 MiB | https://github.com/sfzinstruments/karoryfer.black-and-blue-basses/releases/download/v1.002/Black_And_Blue_Basses_1002.zip |
| Upright bass, plucked and bowed | Karoryfer Meatbass | CC0 | 243 MiB | https://github.com/sfzinstruments/karoryfer.meatbass/releases/download/v1.001/Karoryfer.Meatbass.v1.001.zip |
| Drum kit: sticks, brushes, mallets | Karoryfer Big Rusty Drums | CC0 | 590 MiB | https://github.com/sfzinstruments/karoryfer.big-rusty-drums/releases/download/v1.100/Big_Rusty_Drums_1100.zip |
| Drum kit: a jazz kit with many dynamic layers | Virtuosity Drums (Versilian Studios, Karoryfer) | CC0 | 1,170 MiB | https://versilian-studios.com/Distro/Virtuosity_Drums_v0.925.zip |
| Rhodes electric piano | jRhodes3d (Jeff Learman) | CC BY 4.0 | 92 MiB | https://github.com/sfzinstruments/jlearman.jRhodes3d/archive/refs/heads/master.zip |
| Wurlitzer, CP80 electric grand, Pianet | Greg Sullivan's E-Pianos | CC BY | 20.5 MiB | https://github.com/sfzinstruments/GregSullivan.E-Pianos/archive/refs/heads/master.zip |
| Solo cello (recorded without vibrato) | Karoryfer x bigcat cello | CC0 | 126 MiB | https://github.com/sfzinstruments/karoryfer-bigcat.cello/releases/download/v1.001/Karoryfer_Bigcat_cello.v1.001.zip |
| Solo viola, a second cello, accordion, French horn and more: single notes at pp, mf, ff | TinySOL (Ircam) | CC BY 4.0 | 979 MiB | https://zenodo.org/records/3685367/files/TinySOL.tar.gz |
| Alto saxophone | Karoryfer Weresax | CC0 | 188 MiB | https://github.com/sfzinstruments/karoryfer.weresax/releases/download/v1.003/Karoryfer.Weresax.v.1.003.zip |
| Baritone saxophone | Karoryfer Bear Sax | CC0 | 125 MiB | https://github.com/sfzinstruments/karoryfer.bear-sax/releases/download/v1.004/Karoryfer.Bear_Sax.v1.004.zip |
| Soprano saxophone (and the other three) | MTG Solo Sax | CC BY 4.0 | 106 MiB | https://github.com/sfzinstruments/MTG.SoloSax/archive/refs/heads/master.zip |
| Bass clarinet (loud notes only) | University of Iowa MIS | free for any use | 14 MiB | https://theremin.music.uiowa.edu/sound%20files/MIS%20Pitches%20-%202014/Woodwinds/Bass%20Clarinet/BassClarinet.ff.stereo.zip |
| Ukulele | FreePats Ukulele | CC0 | 2.3 MiB | https://github.com/freepats/ukulele1/releases/download/2026-08-11/Ukulele-SFZ+FLAC-20260811.7z |
| Steel pan | jSteelDrum v2 (Jeff Learman) | public domain (Unlicense) | 38 MiB | https://github.com/sfzinstruments/jlearman.SteelDrum/archive/refs/heads/main.zip |
| Banjo (a six-string guitar-banjo) | ganjo | CC0 | 22 MiB | https://github.com/sfzinstruments/ganjo/archive/refs/heads/main.zip |
| Accordion (a small button accordion) | FreePats Button Accordion HN | CC0 | 4.8 MiB | https://github.com/freepats/button-accordion-HN/releases/download/2024-03-29/ButtonAccordionHN-SFZ+FLAC-20240329.7z |
| Bagpipe (in G, not a Highland pipe) | FreePats Bagpipe | CC0 | 15.5 MiB | https://github.com/freepats/bagpipe/releases/download/2026-08-06/Bagpipe-SFZ+FLAC-20260806.7z |

## The voices (2026-12-08)

The orchestra's choir is synthesised and there was no solo singer. The owner asked for a voice on 2026-12-08 and
approved these two, both held back until then. Downloaded and pinned the same day; six voices were built from
them on 2026-12-09 (`music/instruments/voice/`: four soloists, a voice with recorded slurs, a chamber choir).

| For | Library | Licence | Size | Download (the author's own) |
|---|---|---|---|---|
| Solo singers: 20 professional voices (9 women, 11 men), five vowels, long tones, scales and arpeggios in several techniques | VocalSet 1.1 (Julia Wilkins, Prem Seetharaman, Alison Wahl, Bryan Pardo; Northwestern University) | CC BY 4.0 | 1,981 MiB | https://zenodo.org/records/1442513/files/VocalSet11.zip |
| One voice on "a" with recorded legato: 23 sustains (C3 to B-flat 4), short notes, 396 transitions | Karoryfer legato vocal tutorial samples (the "a" of Karoryfer's Hadzi-Fia) | CC0 | 156 MiB | https://github.com/sfzinstruments/legato_vocal_tutorial (commit fac6461) |

What was checked. VocalSet: 3,613 recordings, all 44.1 kHz mono 16-bit, 8.8 hours; the archive is the size Zenodo
states (2,077,243,579 bytes) and carries no licence file, so the licence is the one on its Zenodo record (CC BY 4.0,
doi:10.5281/zenodo.1442513). Zenodo's md5 was not compared (the archive is deleted after unpacking; the pin is our
own sha256). It is a research dataset: whole exercises in one take, not single notes, so every note has to be found
and cut before it is an instrument. It also holds three sung songs per singer (`excerpts`), which no instrument
needs. The legato vocal: its `LICENSE` file is CC0 1.0; 511 recordings, 44.1 kHz stereo 24-bit.

## Held back for now

| | Why |
|---|---|
| Karoryfer Swirly Drums (brushes only, CC0, 828 MiB) | Big Rusty Drums already has brush strokes; add it if those are not enough |
| Sonatina Symphonic Orchestra (English horn, choir, celesta; CC Sampling Plus 1.0) | its licence allows sharing copies only non-commercially: it could not be bundled with an app that is sold |
| SM Drums, Naked Drums (very deep kits) | the licence could not be confirmed on the authors' own pages |

## Not found anywhere with a usable licence

A sampled Hammond organ (a drawbar organ can be built by synthesis instead), English horn, flugelhorn, mandolin,
tin whistle, clavinet, a real five-string banjo, a flat-top steel-string guitar (the archtop is the nearest), a
choir with several vowels (ours is synthesised), a solo cello recorded with vibrato.

## Already in the two libraries we have

Harmonicas (three, in VCSL) and muted trumpet and muted horn (in VSCO 2 CE): not built yet, no download needed.
