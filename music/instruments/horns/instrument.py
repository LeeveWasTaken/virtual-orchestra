"""French horns, section a4 (sounding pitch). See README.md for ranges, params, sources and measurements.

Section model. Each note is played by "players" (virtual horns). A lone note = the whole section in unison
(4 players); simultaneous notes split the section like real divisi (2 notes -> 2 players each, 3 -> 2+1+1,
4 -> 1 each), so a 4-note chord is as loud as the unison, as with four real horns. Every player has a seat
(pan), a lateness, a tuning offset, independent pitch drift/jitter, a level and dynamic offset, and continues
in a different stretch of the sampled take after the attack (horns_zones.spliced), so the unison does not
phase like copies of one recording. Where two sample roots are about equally near, players also take
different source recordings.

Phrase model. Legato notes linked to a predecessor (start within 40 ms of its end) form a phrase per player
that is rendered as ONE continuous tone: the pitch curve glides at each slur (lip slur, 35-70 ms) and the
source keeps reading - no new attack, no crossfade - as long as the source recording stays the same. When the
best source changes (e.g. across the 60/74 sample gap) the next stream starts in its sustain, is aligned to
the outgoing waveform within +-1 period and crossfaded with a law matched to their correlation.

Timbre model. One sampled take at a time (two takes of a note mixed continuously beat against each other):
the take whose own brightness is nearest the target for the dynamic, switched with short correlation-
compensated crossfades during swells; then a calibrated tilt moves it exactly onto a shared brightness
curve that runs from that root's softest take (pp) to the same player's ff staccato (at least 22 dB
brighter). Brighter = nonlinear wave steepening (shock-wave physics of the bore) + a bell 'ring' shelf;
darker = a high shelf above 2.5 f0; below pp a tracking low-pass. Variable-rate sinc resampling for pitch,
drift and glides; level curve; per-pitch trims at pp/f/ff anchors; a section-summation stage (horns_dsp).
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import numpy as np
from scipy import signal

from core import SR
from core.dsp import mix_into, raised_cosine, release_curve
from core.events import NoteEvent
from core.instrument import Instrument

from horns_dsp import CTRL, SectionSum, sosfiltfilt_inplace, tilt, tv_lowpass, var_resample
from horns_zones import calibration_extra, extended, load_zones, prepared

N_PLAYERS = 4
LEGATO_GAP = 0.04
MIN_SPAN_DB = 22.0       # brightness span pp -> ff guaranteed at every root (brass index, dB)
LAYER_XF = 0.08          # s, crossfade when the played take changes inside a note (crescendo)


def bright_curve(d):
    """Shared brightness curve: 0 at pp (d <= 0.15) .. 1 at ff; convex, so the tone opens fastest near
    the top, as real brass does (spectra brighten much faster than they get louder at f-ff)."""
    return np.clip((np.asarray(d, dtype=float) - 0.15) / 0.85, 0.0, 1.0) ** 1.6


@dataclass
class ArtCfg:
    zones: str                    # 'sus' | 'stac'
    release: float = 0.28         # s after note-off
    release_shape: float = 3.5
    one_shot: bool = False
    max_len: float = 1.6          # s, one-shots
    gain_db: float = 0.0
    timing_spread: float = 1.0
    legato_skip: float = 0.45     # s into the source where a new stream inside a phrase starts (sustain)
    xfade: float = 0.06           # s stream crossfade inside a phrase


class Horns(Instrument):
    id = "horns"
    name = "French horns (section a4)"
    family = "brass"
    ranges = {"sustain": (41, 77), "legato": (41, 77), "marcato": (41, 77), "staccato": (41, 77)}
    max_polyphony = 4
    tail = 2.0

    VEL_CURVE = 1.0
    STAC_SECONDARY_DB = -6.0     # staccato/accent: the leading player of the note, the others blend under

    def __init__(self, **options):
        super().__init__(**options)
        self.zones = load_zones()
        ex = {} if options.get("calibrating") else calibration_extra()
        # per-pitch level trims at dynamic anchors (velocity 40 / 96 / 120), interpolated in d: the register
        # balance stays flat at pp and ff too, not only at the contract's velocity 96
        self.trims = {}
        for art, key in (("sus", "range_trim_db"), ("stac", "range_trim_stac_db")):
            tab = ex.get(key, {})
            if tab and isinstance(next(iter(tab.values())), dict):
                akeys = sorted(tab, key=float)
                ks = sorted(int(k) for k in tab[akeys[0]])
                self.trims[art] = (np.array([float(a) for a in akeys]), np.array(ks, dtype=float),
                                   np.array([[tab[a][str(k)] for k in ks] for a in akeys]))
            elif tab:
                ks = sorted(int(k) for k in tab)
                self.trims[art] = (np.array([1.0]), np.array(ks, dtype=float), np.array([[tab[str(k)] for k in ks]]))
        self.art_gain = ex.get("art_gain_db", {})
        cal = calibration_extra()          # timbre tables are needed even while calibrating levels
        self.tau_grid = np.array(cal.get("tilt_grid", [0.0]))
        self.tilt_tab = cal.get("tilt", {})
        self.bi_pp = {int(k): v for k, v in cal.get("bi_pp", {}).items()}
        self.bi_ff = {int(k): v for k, v in cal.get("bi_ff", {}).items()}
        self.cfg = {
            "sus": ArtCfg("sus", gain_db=self.art_gain.get("sustain", 0.0)),
            "stac": ArtCfg("stac", one_shot=True, release=0.08, gain_db=self.art_gain.get("staccato", 0.0),
                           timing_spread=0.5),
        }
        self.by_root: dict[str, dict[int, list]] = {}
        for z in self.zones:
            self.by_root.setdefault(z.art, {}).setdefault(z.nominal, []).append(z)
        # the four players: seat (pan), lateness (s), tuning (cents), dynamic offset, level (dB) and where in
        # the take each continues after the attack (s). Fixed, like real people.
        self.p_pan = np.array([-0.5, -0.17, 0.17, 0.5])
        self.p_late = np.array([0.000, 0.011, 0.006, 0.017])
        self.p_cents = np.array([-2.0, 0.85, -0.7, 1.85])
        self.p_dyn = np.array([0.02, -0.025, 0.01, -0.01])
        self.p_gain = np.array([0.0, -1.2, -0.6, -1.8])
        self.p_splice = np.array([0.0, 1.37, 2.61, 0.83])

    # ------------------------------------------------------------------------------------------ helpers
    @staticmethod
    def art_of(e: NoteEvent) -> str:
        return "stac" if e.articulation == "staccato" else "sus"

    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    def dyn_db(self, d):
        """Level (dB re ff) from the dynamic: 30 dB per unit up to d = 0.8, then 20 dB per unit - at the top
        a horn gets much brighter but only a little louder (and keeps its headroom)."""
        d = np.clip(d, 0.0, 1.0)
        return np.where(d < 0.8, -30.0 * (0.8 - d) - 4.0, -20.0 * (1.0 - d))

    def range_trim(self, art: str, pitch, d=0.756):
        """Level trim (dB) for pitch(es) at dynamic(s) d: per-pitch tables at the dynamic anchors, linear in d."""
        if art not in self.trims:
            return np.zeros(np.shape(pitch)) if np.ndim(pitch) else 0.0
        anchors, ks, tab = self.trims[art]
        pitch = np.asarray(pitch, dtype=float)
        rows = np.array([np.interp(pitch, ks, tab[i]) for i in range(len(anchors))])   # (anchors, ...)
        if len(anchors) == 1:
            out = rows[0]
        else:
            dd = np.broadcast_to(np.asarray(d, dtype=float), pitch.shape)
            i = np.clip(np.searchsorted(anchors, dd) - 1, 0, len(anchors) - 2)
            f = np.clip((dd - anchors[i]) / (anchors[i + 1] - anchors[i]), 0.0, 1.0)
            out = np.take_along_axis(rows, i[None], 0)[0] * (1 - f) + np.take_along_axis(rows, (i + 1)[None], 0)[0] * f
        return out if out.ndim else float(out)

    def roots(self, art: str) -> list[int]:
        return sorted(self.by_root[art])

    def root_weights(self, art: str, pitch: float) -> list[tuple[int, float]]:
        """Candidate source roots for a pitch and how likely a player takes each (nearer = likelier)."""
        # kernel width grows with the distance between the two roots that bracket the pitch: in the dense low
        # register (roots 3-4 semitones apart) players stay on the nearest take; across the 60..74 gap they
        # hand over gradually (F#4 3/1, G4 2/2, G#4 1/3) instead of all switching on one semitone
        rs = self.roots(art)
        lo = max([r for r in rs if r <= pitch], default=rs[0])
        hi = min([r for r in rs if r >= pitch], default=rs[-1])
        width = max(2.6, 0.36 * (hi - lo))
        cands = [(r, float(np.exp(-(abs(pitch - r) / (width if r in (lo, hi) else 2.6)) ** 2)))
                 for r in rs if abs(pitch - r) <= 8.0]
        if not cands:
            cands = [(min(self.roots(art), key=lambda r: abs(r - pitch)), 1.0)]
        cands.sort(key=lambda c: -c[1])
        best = cands[0][1]
        cands = [c for c in cands if c[1] >= 0.12 * best][:2]
        tot = sum(c[1] for c in cands)
        return [(r, w / tot) for r, w in cands]

    def choose_roots(self, art: str, pitch: float, players: list[int], key: int) -> dict[int, int]:
        """Stratified, deterministic allocation of players to source roots (a 50/50 split gives 2/2)."""
        cw = self.root_weights(art, pitch)
        n = len(players)
        counts = [int(np.floor(w * n)) for _, w in cw]
        rem = n - sum(counts)
        order = sorted(range(len(cw)), key=lambda i: -(cw[i][1] * n - counts[i]))
        for i in order[:rem]:
            counts[i] += 1
        seq = []
        for (r, _), c in zip(cw, counts):
            seq += [r] * c
        k = key % max(1, n)
        seq = seq[k:] + seq[:k]
        return {p: seq[i] for i, p in enumerate(players)}

    def bi_target(self, root: int, d: np.ndarray) -> np.ndarray:
        """Target brass index at dynamic d for a root: from its softest take (pp) to the same player's ff
        staccato (at least MIN_SPAN_DB brighter, never darker than its brightest sustain take)."""
        pp = self.bi_pp[root]
        tops = [self.tilt_tab[z.file]["bi"] for z in self.by_root["sus"][root]]
        ff = max(self.bi_ff[root], max(tops), pp + MIN_SPAN_DB)
        return pp + (ff - pp) * bright_curve(d)

    def tau_for(self, z, dbi: np.ndarray) -> np.ndarray:
        """Invert the take's calibrated tilt table: tau giving a brass-index change dbi (dB)."""
        tab = np.array(self.tilt_tab[z.file]["dbi"])
        return np.interp(dbi, tab, self.tau_grid)

    # ------------------------------------------------------------------------------------------ section logic
    def assign_players(self, notes: list[NoteEvent]) -> list[list[int]]:
        out = []
        for i, e in enumerate(notes):
            if "players" in e.params:
                out.append(list(range(int(np.clip(int(e.params["players"]), 1, N_PLAYERS)))))
                continue
            group = [k for k, o in enumerate(notes)
                     if abs(o.start - e.start) < 0.03 or (o.start < e.start and o.end > e.start + 0.045)]
            group.sort(key=lambda k: (-notes[k].pitch, k))
            kk, r = len(group), group.index(i)
            if kk == 1:
                ids = [0, 1, 2, 3]
            elif kk == 2:
                ids = [[0, 2], [1, 3]][r]
            elif kk == 3:
                ids = [[0, 2], [1], [3]][r]
            else:
                ids = [r % N_PLAYERS]
            out.append(ids)
        return out

    def legato_links(self, notes, players):
        """(note, player) -> predecessor note (slur in) and -> successor note (slur out), per player."""
        link_in, link_out = {}, {}
        for i, e in enumerate(notes):
            if not self.is_legato(e) or self.art_of(e) == "stac":
                continue
            for j in players[i]:
                best = None
                for k, o in enumerate(notes):
                    if k == i or j not in players[k] or self.art_of(o) == "stac" or (k, j) in link_out:
                        continue
                    if abs(o.end - e.start) < LEGATO_GAP and o.start < e.start:
                        dp = abs(o.pitch - e.pitch)
                        if best is None or dp < best[0]:
                            best = (dp, k)
                if best is not None:
                    link_in[(i, j)] = best[1]
                    link_out[(best[1], j)] = i
        return link_in, link_out

    # ------------------------------------------------------------------------------------------ rendering
    def render_notes(self, notes, n, rng):
        if not notes:
            return np.zeros((n, 2), dtype=np.float64)
        # column-major (each channel contiguous), the layout the whole-piece sosfiltfilt used to return: render()'s
        # float32 copy keeps it, so even layout-sensitive reductions downstream (a mean over time) stay identical
        out = np.zeros((n, 2), dtype=np.float64, order="F")
        seed = int(rng.integers(0, 2 ** 31 - 1))
        players = self.assign_players(notes)
        link_in, link_out = self.legato_links(notes, players)
        roots = [self.choose_roots(self.art_of(e), e.pitch, players[i], key=i + int(round(e.pitch * 7)) + seed % 5)
                 for i, e in enumerate(notes)]
        ens = SectionSum(n) if self.options.get("section_sum", True) else None
        # every buffer of note k starts at or after round(notes[k].start * SR) (lateness >= 0), so after note i
        # nothing reaches back before the earliest later start: the section stage can put those frames away
        later = np.minimum.accumulate(np.array([e.start for e in notes])[::-1])[::-1]

        def put(buf, s0):
            mix_into(out, buf, s0)
            if ens is not None:
                ens.add(buf, s0)

        for i, e in enumerate(notes):
            if ens is not None and i > 0:
                ens.release(int(np.floor(later[i] * SR)))
            for j in players[i]:
                if (i, j) in link_in:
                    continue            # rendered inside its phrase
                prng = np.random.default_rng([seed, i, j])
                if self.art_of(e) == "stac":
                    take = self.stac_takes(e.pitch, e.velocity / 127.0, players[i])[j]
                    buf, s0 = self.stac_voice(e, j, take, prng, lead=(j == players[i][0]))
                    put(buf, s0)
                    continue
                chain = [i]
                while (chain[-1], j) in link_out:
                    chain.append(link_out[(chain[-1], j)])
                marc = e.articulation == "marcato"
                buf, s0 = self.phrase([notes[c] for c in chain], [roots[c][j] for c in chain], j, prng,
                                      marcato=marc, rr_key=i + j)
                put(buf, s0)
                if marc:
                    take = self.stac_takes(e.pitch, min(1.0, e.velocity / 127.0 + 0.12), players[i])[j]
                    acc, s1 = self.stac_voice(e, j, take, prng, accent=True, lead=(j == players[i][0]))
                    put(acc, s1)
        out = ens.apply(out) if ens is not None else out          # in place, in blocks
        # final DC / subsonic block (zero-phase 15 Hz; the lowest note is 87 Hz): sosfiltfilt's exact result,
        # computed in place
        return sosfiltfilt_inplace(signal.butter(2, 15.0, "high", fs=SR, output="sos"), out)

    def voice(self, e: NoteEvent, art: str, j: int, root: int, prng, accent: bool = False, rr_key: int = 0,
              body_dip: bool = False):
        """One player, one note, one source root (used by calibration and tests)."""
        if art == "stac":
            take = self.stac_takes(root, e.velocity / 127.0, [j])[j]
            return self.stac_voice(e, j, take, prng, accent=accent)
        return self.phrase([e], [root], j, prng, marcato=body_dip, rr_key=rr_key)

    # ---- the sustained phrase (one player) ---------------------------------------------------------------
    def phrase(self, notes: list[NoteEvent], roots: list[int], j: int, prng, marcato: bool = False,
               rr_key: int = 0):
        cfg = self.cfg["sus"]
        e0, eL = notes[0], notes[-1]
        spread = float(e0.params.get("spread", 1.0))
        sp1 = min(1.0, spread)
        late = max(0.0, self.p_late[j] * spread + float(prng.uniform(-0.002, 0.002)) * spread)
        T0 = e0.start
        sync = late                  # players enter with their own lateness but slur together: a glide
        #                              at the same instant adds the same phase to every player, so the
        #                              section's interference state carries through the slur
        dur = eL.end - T0 - sync
        n_out = int(np.ceil((dur + cfg.release) * SR))
        nb = n_out // CTRL + 2
        tb = np.arange(nb) * CTRL / SR
        # ---- control curves over the phrase: pitch (with slur glides), dynamic, root per block
        cents = self.p_cents[j] * spread + float(e0.params.get("detune", 0.0)) + float(prng.uniform(-0.4, 0.4))
        p = np.full(nb, float(e0.pitch))
        d = np.zeros(nb)
        kof = np.zeros(nb, dtype=int)
        juncs = []
        for k, e in enumerate(notes):
            s, t_end = e.start - T0, (e.end - T0 if k == len(notes) - 1 else notes[k + 1].start - T0)
            if k > 0:
                s -= sync
            if k < len(notes) - 1:
                t_end -= sync
            else:
                t_end = dur
            sel = (tb >= s) if k == len(notes) - 1 else ((tb >= s) & (tb < t_end))
            if k == 0:
                sel = (tb < t_end) if len(notes) > 1 else np.ones(nb, dtype=bool)
            if e.expr:
                pts = np.asarray(e.expr, dtype=float)
                ex = np.interp(np.minimum(tb[sel] - s, e.duration), pts[:, 0], pts[:, 1])
            else:
                ex = 1.0
            d[sel] = (float(e.velocity) / 127.0) ** self.VEL_CURVE * ex
            kof[sel] = k
            if k > 0:
                iv = e.pitch - notes[k - 1].pitch
                tg = 0.035 + 0.003 * min(abs(iv), 12)
                p += iv * self._smooth((tb - (s - 0.4 * tg)) / tg)
                juncs.append((s, tg))
        if juncs:   # a slur does not re-articulate: smooth dynamic steps over ~40 ms
            w = max(1, int(0.04 * SR / CTRL))
            d = np.convolve(np.pad(d, (w, w), mode="edge"), np.ones(2 * w + 1) / (2 * w + 1), mode="valid")
        d = np.clip(d + self.p_dyn[j] * spread, 0.0, 1.0)
        d_t = np.clip(d + float(e0.params.get("bright", 0.0)) * 0.3, 0.0, 1.0)
        drift = (self._drift(nb, prng, 0.6) * 1.5 + self._drift(nb, prng, 4.0) * 0.6) / 100.0 * spread
        p = p + cents / 100.0 + drift
        root_b = np.array([roots[k] for k in kof], dtype=float)
        # ---- streams: runs of notes with the same source root
        streams = []
        for k, r in enumerate(roots):
            if streams and streams[-1][0] == r:
                streams[-1][2] = k
            else:
                streams.append([r, k, k])
        Y = np.zeros((n_out, 2))
        TAU = np.zeros(n_out)
        X = int(cfg.xfade * SR)
        M = int(0.012 * SR)          # alignment margin
        for si, (r, k0, k1) in enumerate(streams):
            first, last = si == 0, si == len(streams) - 1
            ts = 0 if first else int(round((notes[k0].start - T0 - sync) * SR)) - M
            te = n_out if last else int(round((notes[k1 + 1].start - T0 - sync) * SR)) + X
            te = min(te, n_out)
            skip = 0.0 if first else cfg.legato_skip
            y, tau = self._stream(r, p, d_t, tb, ts, te, skip, j, rr_key, spread)
            if first:
                Y[ts:te] += y
                TAU[ts:te] = tau
                continue
            tj = ts + M
            A = Y[tj:tj + X].mean(axis=1)
            lag, rcorr = self._align(A, y[:, :].mean(axis=1), M, X, notes[k0].pitch)
            yb = y[lag:]
            u = (np.arange(X) + 0.5) / X
            a, b = np.sin(0.5 * np.pi * u), np.cos(0.5 * np.pi * u)
            kk = 1.0 / np.sqrt(np.maximum(a * a + b * b + 2.0 * rcorr * a * b, 0.25))
            Y[tj:tj + X] *= (b * kk)[:, None]
            Y[tj + X:] = 0.0
            nn = min(len(yb), n_out - tj)
            fin = np.ones(nn)
            fin[:X] = a * kk
            Y[tj:tj + nn] += yb[:nn] * fin[:, None]
            tb_new = tau[lag:lag + nn]
            TAU[tj:tj + X] = TAU[tj:tj + X] * b * b + tb_new[:X] * a * a
            TAU[tj + X:tj + nn] = tb_new[X:nn]
        # ---- dynamic timbre: tilt onto the target brightness (loud: steepened + ring; between takes: shelf),
        #      and below pp a tracking low-pass (distant, round)
        f0_b = 440.0 * 2 ** ((p - 69.0) / 12.0)
        fc = f0_b * 2.0 ** (0.5 + 9.0 * d_t)
        if fc.min() < 0.4 * SR:
            Y = tv_lowpass(Y, fc)
        idx = np.arange(n_out)
        Y = tilt(Y, TAU, np.interp(idx, tb * SR, f0_b), float(np.median(f0_b)))
        # ---- level: dynamic, calibration, per-pitch trim, player, a slight give at each slur
        lvl = self.dyn_db(d) + cfg.gain_db + self.range_trim("sus", p, d) + self.p_gain[j] * sp1
        for (s, tg) in juncs:
            lvl -= 1.5 * np.exp(-0.5 * ((tb - s - 0.1 * tg) / 0.015) ** 2)
        g = 10 ** (np.interp(idx, tb * SR, lvl) / 20.0)
        # ---- envelope: attack, marcato body, release
        env = np.ones(n_out)
        att = 0.003 + 0.03 * (1.0 - float(d[0])) ** 2 + (0.012 if self.is_legato(e0) else 0.0)
        a_n = max(1, int(att * SR))
        env[:a_n] = raised_cosine(a_n, True)
        if marcato:
            tt = idx / SR
            env *= (0.35 + 0.65 * self._smooth((tt - 0.02) / 0.16)) * (1.0 - 0.2 * self._smooth((tt - 0.05) / 0.3))
        gate = int(round(dur * SR))
        if n_out > gate:
            env[gate:] *= release_curve(n_out - gate, cfg.release_shape)
        Y *= (g * env)[:, None]
        self._seat(Y, j, spread)
        return Y, int(round((T0 + late) * SR))

    def _stream(self, root, p, d_t, tb, ts, te, skip, j, rr_key, spread):
        """Render the phrase span [ts, te) (output samples) from one source root. One take at a time: the take
        whose own brightness is nearest the target (and whose dynamic position is near d), switched with a
        short correlation-compensated crossfade; returns the audio and the tilt tau per output sample that
        moves the take onto the target brightness."""
        zs = sorted(self.by_root["sus"][root], key=lambda z: (z.v, z.rr))
        n = te - ts
        t_out = (ts + np.arange(n)) / SR
        step = 2.0 ** ((np.interp(t_out, tb, p) - float(root)) / 12.0)
        pos = skip * SR + np.concatenate([[0.0], np.cumsum(step[:-1])])
        need = int(pos[-1]) + 80
        # decisions at control rate
        nb = n // CTRL + 1
        tbl = (ts + np.arange(nb) * CTRL) / SR
        db = np.interp(tbl, tb, d_t)
        target = self.bi_target(root, db)
        bis = np.array([self.tilt_tab[z.file]["bi"] for z in zs])
        qs = np.array([z.layer for z in zs])
        score = np.abs(target[None, :] - bis[:, None]) + 25.0 * np.abs(qs[:, None] - db[None, :])
        choice = np.empty(nb, dtype=int)
        cur = int(np.argmin(score[:, 0]))
        for b in range(nb):
            best = int(np.argmin(score[:, b]))
            if best != cur and score[best, b] < score[cur, b] - 2.0:   # hysteresis: no toggling
                cur = best
            choice[b] = cur
        tau = np.array([self.tau_for(zs[c], target[b] - bis[c]) for b, c in enumerate(choice)])
        # per-take weights with crossfades at switches
        xs = int(LAYER_XF * SR / CTRL)
        w = np.zeros((len(zs), nb))
        w[choice[0], :] = 0.0
        sw = [0] + [b for b in range(1, nb) if choice[b] != choice[b - 1]]
        used = sorted(set(choice.tolist()))
        xs_src = {li: extended(zs[li], need, self.p_splice[j] * min(1.0, spread)) for li in used}
        for k, b0 in enumerate(sw):
            b1 = sw[k + 1] if k + 1 < len(sw) else nb
            li = choice[b0]
            w[li, b0:b1] = 1.0
            if k > 0:   # crossfade from the previous take, equal energy for their measured correlation
                prev = choice[b0 - 1]
                m = min(xs, nb - b0)
                u = (np.arange(m) + 0.5) / max(1, xs)
                a, bb = np.sin(0.5 * np.pi * u), np.cos(0.5 * np.pi * u)
                s0 = int(pos[min(n - 1, b0 * CTRL)])
                s1 = min(need, s0 + int(LAYER_XF * SR))
                xa, xb = xs_src[prev][s0:s1].mean(axis=1), xs_src[li][s0:s1].mean(axis=1)
                rho = float(np.dot(xa, xb) / (np.linalg.norm(xa) * np.linalg.norm(xb) + 1e-12)) if s1 > s0 + 16 else 0.0
                kk = 1.0 / np.sqrt(np.maximum(1.0 + 2.0 * rho * a * bb, 0.25))
                w[li, b0:b0 + m] = a * kk
                w[prev, b0:b0 + m] = bb * kk
                tau[b0:b0 + m] = tau[b0 - 1] + (tau[b0:b0 + m] - tau[b0 - 1]) * u
        t_of_s = np.interp(np.arange(need), pos, np.arange(n)) / CTRL
        src = np.zeros((need, 2))
        for li in used:
            src += xs_src[li][:need].astype(np.float64) * np.interp(t_of_s, np.arange(nb), w[li])[:, None]
        y = var_resample(src, pos, step)
        return y, np.interp(np.arange(n) / CTRL, np.arange(nb), tau)

    @staticmethod
    def _align(A, B, M, X, pitch):
        """Lag (0..2M) of B whose first X samples best match A (low band), and that correlation."""
        sos = signal.butter(2, 1500.0, "low", fs=SR, output="sos")
        a = signal.sosfiltfilt(sos, A)
        bb = signal.sosfiltfilt(sos, B[: 2 * M + X + 1])
        best, lag = -2.0, M
        na = np.linalg.norm(a) + 1e-12
        for L in range(0, 2 * M + 1):
            seg = bb[L:L + X]
            if len(seg) < X:
                break
            c = float(np.dot(a, seg) / (na * (np.linalg.norm(seg) + 1e-12)))
            if c > best:
                best, lag = c, L
        return lag, float(np.clip(best, 0.0, 1.0))

    # ---- staccato (and the marcato accent): one-shot samples ---------------------------------------------
    def stac_takes(self, pitch: float, d: float, players: list[int]) -> dict:
        """Distinct staccato takes for the players of one note: both round robins of the nearest layer at the
        nearest root, then the adjacent layer, then the second-nearest root. Two players on the same take a
        few ms apart would comb-filter (and smear the pitch of a short note)."""
        rs = sorted(self.roots("stac"), key=lambda r: abs(r - pitch))
        cand = []
        for r in rs[:2]:
            if r != rs[0] and abs(r - pitch) > 5:
                continue
            zs = self.by_root["stac"][r]
            layers = sorted({z.v for z in zs}, key=lambda v: abs(next(z.layer for z in zs if z.v == v) - d))
            for v in layers:
                cand += [z for z in sorted([z for z in zs if z.v == v], key=lambda z: z.rr) if z not in cand]
        return {pl: cand[k % len(cand)] for k, pl in enumerate(players)}

    def stac_voice(self, e: NoteEvent, j: int, z, prng, accent: bool = False, lead: bool = True):
        """One player's staccato (or marcato accent) from the given take z (one-shot, played out)."""
        cfg = self.cfg["stac"]
        root = z.nominal
        spread = float(e.params.get("spread", 1.0)) * cfg.timing_spread
        late = max(0.0, self.p_late[j] * spread + float(prng.uniform(-0.002, 0.002)) * spread)
        cents = self.p_cents[j] * min(1.0, spread) + float(e.params.get("detune", 0.0)) + float(prng.uniform(-0.4, 0.4))
        d = float(np.clip((float(e.velocity) / 127.0) ** self.VEL_CURVE * (e.expr[0][1] if e.expr else 1.0)
                          + self.p_dyn[j] * spread, 0.0, 1.0))
        if accent:
            d = min(1.0, d + 0.12)
        d_t = float(np.clip(d + float(e.params.get("bright", 0.0)) * 0.3, 0.0, 1.0))
        n_out = int(cfg.max_len * SR)
        step = 2.0 ** ((e.pitch + cents / 100.0 - float(root)) / 12.0)
        need = int(n_out * step) + 80
        src = self._pad(prepared(z)[0], need)[:need].astype(np.float64)
        pos = np.arange(n_out) * step
        y = var_resample(src, pos, np.full(n_out, step))
        f0 = 440.0 * 2 ** ((e.pitch - 69.0) / 12.0)
        fc = f0 * 2.0 ** (0.5 + 9.0 * d_t)
        if fc < 0.4 * SR:
            y = tv_lowpass(y, np.full(n_out // CTRL + 2, fc))
        lvl = self.dyn_db(d) + cfg.gain_db + float(self.range_trim("stac", e.pitch, d)) + self.p_gain[j] * min(1.0, spread)
        if not lead:
            lvl += self.STAC_SECONDARY_DB
        if accent:
            lvl += 1.0
        env = np.ones(n_out)
        a_n = int(0.002 * SR)
        env[:a_n] = raised_cosine(a_n, True)
        r = int(cfg.release * SR)
        env[n_out - r:] *= release_curve(r, 3.0)
        y *= (10 ** (lvl / 20.0) * env)[:, None]
        self._seat(y, j, spread)
        return y, int(round((e.start + late) * SR))

    # ------------------------------------------------------------------------------------------ small pieces
    def _seat(self, y: np.ndarray, j: int, spread: float) -> None:
        th = (self.p_pan[j] * min(1.0, spread) + 1.0) * np.pi / 4.0
        y[:, 0] *= np.cos(th) * np.sqrt(2.0)
        y[:, 1] *= np.sin(th) * np.sqrt(2.0)

    @staticmethod
    def _smooth(x):
        x = np.clip(x, 0.0, 1.0)
        return x * x * (3 - 2 * x)

    @staticmethod
    def _drift(nb: int, prng, rate: float = 0.6) -> np.ndarray:
        """Smooth random wander in -1..1 at about `rate` Hz: a held horn note is never perfectly still."""
        k = max(4, int(nb * CTRL / SR * rate) + 4)
        pts = prng.uniform(-1, 1, k)
        xp = np.linspace(0, nb, k)
        from scipy.interpolate import CubicSpline
        return np.clip(CubicSpline(xp, pts)(np.arange(nb)), -1.5, 1.5) / 1.5

    @staticmethod
    def _pad(x, need):
        if len(x) >= need:
            return x
        return np.concatenate([x, np.zeros((need - len(x), 2), dtype=x.dtype)])


INSTRUMENTS = {"horns": lambda **kw: Horns(**kw)}

# one player per note with a mute: horn_muted (horns_muted.py, engine horns_voice.py). The section above shares no
# code and no data with it
from horns_muted import INSTRUMENTS as _ONE_PLAYER  # noqa: E402

INSTRUMENTS.update(_ONE_PLAYER)
