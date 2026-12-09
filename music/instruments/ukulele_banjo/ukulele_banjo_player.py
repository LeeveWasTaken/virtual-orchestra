"""Ukulele and banjo: fretted strings, plucked. See README.md; the recordings are in ukulele_banjo_takes.py.

How a note is played
  * Strings. Every note is put on a string of the tuning (the lowest cost of: not cutting a note that is still
    held, a low fret, staying near the hand's last position, a small stretch inside a chord). A note rings until
    its written end (the finger lifts: `RELEASE` seconds, the upper partials go first), until its string is
    plucked again (a 16 ms choke), or - `params.let_ring` - until it has died away. Notes starting together are a
    chord: one string each, or the render is refused. `params.string` forces a string (1 = the first string,
    the last one a down strum reaches).
  * The pluck is one recorded take of the nearest recorded note, resampled so that the measured pitch of the
    take lands on the note (A4 = 440). Banjo: the takes of that note in turn (round robin; a note with one take
    borrows the neighbouring note's). Both: a seeded pluck-point comb, a +-0.7 dB attack and a +-0.25 dB level
    variation, so no two plucks are the same samples.
  * Velocity. d = velocity / 127 (x expr at the note's start). Level: 20 P_LO log10(d / d_ref) dB below velocity
    96, 20 P_HI log10 above. Colour: a spectral tilt above the fundamental, TAU dB per octave for every dB of
    level: the recordings hold ONE dynamic, the tilt is fitted to recorded finger and pick plucks of other
    instruments (calibration.json "force"). The filter's own loudness change is taken out again, so the level
    law is exact.
  * staccato: the palm on the strings at the bridge. What lies above MUTE_SPLIT x the fundamental dies with a
    T60 of 60 ms, the rest with 0.16..0.30 s; each take is retuned for it (a short note is heard at the pitch of
    the take's first tenth of a second) and levelled 5 dB under a ringing note of the same velocity.
  * Strums: notes of one chord with params.strum "down" / "up" are plucked string by string, `strum_ms` apart
    (jittered +-25 %), each string a little lighter than the one before.
  * ukulele: `chuck` (the strum into damped strings; it stops every ringing string) and `tap` (a knock on the
    body) are the two recorded noises; their pitch is ignored.
  * A look-ahead limiter at -1.5 dBFS guards the output; single notes and ordinary chords leave it idle.
"""
from __future__ import annotations

from collections import OrderedDict
from itertools import permutations

import numpy as np
from scipy import signal

from core import SR
from core.dsp import mix_into, release_curve
from core.instrument import Instrument
from core.resample import resample
from core.theory import midi_to_hz, midi_to_name

from ukulele_banjo_common import (LN1000, band_spectrum, end_fit, load_calibration, loudness_change_db, rise,
                                  safety_limiter, tilt_db, tilt_sos)
from ukulele_banjo_takes import LEAD, inventory, prepared

D_REF = 96.0 / 127.0
PERC = ("chuck", "tap")
GROUP_EPS = 0.001             # s: notes starting within 1 ms of each other are one chord
FORCE_DEFAULT = {"finger": {"tau": 0.3, "pivot": 1.4, "octaves": 5.0}, "pick": {"tau": 0.12, "pivot": 1.4, "octaves": 5.0}}


class _Zone:
    __slots__ = ("key", "root", "hz", "stiff", "gain_db", "nominal", "stac_cents", "bands", "seconds")

    def __init__(self, key, root, hz, gain_db, nominal, stac_cents=0.0, stiff=0.0):
        self.key, self.root, self.hz, self.gain_db, self.nominal = key, float(root), float(hz), float(gain_db), nominal
        self.stiff = float(stiff)
        self.stac_cents = float(stac_cents)      # a damped stroke lets you hear only the take's first 0.1 s
        self.bands = None
        self.seconds = 0.0


class FrettedPlucked(Instrument):
    INST = ""
    family = "plucked"
    unpitched = False
    TUNINGS: dict = {}            # name -> open strings, in the order a DOWN strum meets them
    DEFAULT_TUNING = ""
    MAX_FRET = 17
    POOL_MARGIN = 0.0             # semitones: takes this much farther than the nearest one share the round robin
    RR_NEIGHBOUR = 0.0            # a note with ONE take borrows the next recorded note's if it is this close
    FORCE = "finger"
    P_LO, P_HI = 1.5, 1.0         # level ~ d ** P below / above velocity 96
    TILT_MIN, TILT_MAX = -6.0, 1.5    # dB per octave: the limits of the force filter
    RELEASE = ((60, 0.16), (86, 0.10))       # (pitch, seconds): a stopped string
    DARK_T = 0.04                 # stopping darkens first: low-pass at 3 x f0 faded in over 40 ms
    MUTE_T60 = ((60, 0.30), (86, 0.18))      # staccato: T60 of what lies below MUTE_SPLIT x f0 ...
    MUTE_T60_HIGH = 0.06          # ... and of what lies above
    MUTE_SPLIT = 2.2
    CHOKE_PRE, CHOKE_LEN = 0.004, 0.016      # a string plucked again: the fade begins 4 ms before the new pluck
    HAND_MUTE = 0.025             # chuck: the hand stops every string in 25 ms
    STRUM_GAP = 0.011             # s between neighbouring strings of a strum (params.strum_ms overrides)
    STRUM_JITTER = 0.25
    STRUM_TAPER = 0.03            # each later string of a strum is plucked this much lighter (share of d)
    UP_STROKE = 0.88              # an up stroke is lighter than a down stroke (-1.7 dB before the taper)
    PINCH = 0.003                 # s: notes plucked "together" land within this
    COMB_A = (0.08, 0.20)
    COMB_DELTA = (0.05, 0.24)     # x the period
    ATTACK_VAR, ATTACK_T = 0.08, 0.025
    LEVEL_JIT, FORCE_JIT = 0.25, 0.02
    RING = 2.5                    # s a let-ring note keeps its string "busy" when strings are chosen
    PLUCK_CEILING_DB = -3.3       # no single pluck peaks above this (plucks are 10..18 dB above their loudness)
    CACHE_BYTES = 400 << 20

    def __init__(self, humanize: bool = True, limiter: bool = True, trims: bool = True, **options):
        super().__init__(**options)
        cal = load_calibration()
        tk = cal.get("takes", {})
        self.humanize, self.limiter = humanize, limiter
        self.zones: list[_Zone] = []
        self.perc: dict = {}
        for t in inventory():
            if t.inst != self.INST:
                continue
            c = tk.get(t.key, {})
            if t.perc:
                self.perc[t.key.split("/")[1]] = (t.key, float(c.get("gain_db", 0.0)))
                continue
            self.zones.append(_Zone(t.key, c.get("root", t.nominal), c.get("hz", midi_to_hz(t.nominal)),
                                    c.get("gain_db", 0.0), t.nominal, c.get("stac_cents", 0.0) if trims else 0.0,
                                    c.get("B", 0.0)))
        self.zones.sort(key=lambda z: (z.root, z.key))
        self.force = dict(FORCE_DEFAULT[self.FORCE])
        self.force.update({k: v for k, v in cal.get("force", {}).get(self.FORCE, {}).items() if k in ("tau", "pivot", "octaves")})
        lvl = cal.get("level", {}).get(self.INST, {})
        self.global_db = float(lvl.get("global_db", -4.0))
        self.trims = {a: {int(k): float(v) for k, v in t.items()}
                      for a, t in (cal.get("trims", {}).get(self.INST, {}) if trims else {}).items()}
        self._cache: OrderedDict = OrderedDict()
        self._cache_bytes = 0
        self._pools: dict = {}
        self._ceiling = 10 ** ((self.PLUCK_CEILING_DB - 0.5) / 20.0)
        self.last_gr_db = 0.0             # the output limiter's largest gain reduction in the last render (dB)
        self.last_ceiling_db = 0.0        # the largest dip the pluck ceiling made in the last render (dB)
        self.last_plan: list = []

    # ---------------------------------------------------------------------------------------- strings
    def tuning_of(self, notes) -> tuple[str, tuple, list]:
        errs = []
        names = sorted({str(e.params["tuning"]) for e in notes if e.params.get("tuning") is not None})
        name = names[0] if names else self.DEFAULT_TUNING
        if len(names) > 1:
            errs.append(f"{self.id}: more than one params.tuning in one part ({names})")
        if name not in self.TUNINGS:
            errs.append(f"{self.id}: params.tuning '{name}' unknown (have {sorted(self.TUNINGS)})")
            name = self.DEFAULT_TUNING
        return name, self.TUNINGS[name], errs

    def _basic(self, e) -> str | None:
        art = e.articulation
        if art not in self.ranges:
            return f"{self.id}: articulation '{art}' not supported (have {sorted(self.ranges)}) at t={e.start:.2f}"
        lo, hi = self.ranges[art]
        if not (lo <= e.pitch <= hi):
            return f"{self.id}: pitch {e.pitch} outside {art} range {lo}..{hi} at t={e.start:.2f}"
        if e.duration <= 0:
            return f"{self.id}: non-positive duration at t={e.start:.2f}"
        if not (1 <= e.velocity <= 127):
            return f"{self.id}: velocity {e.velocity} outside 1..127 at t={e.start:.2f}"
        if e.start < 0:
            return f"{self.id}: negative start {e.start}"
        return None

    def assign(self, notes) -> tuple[list, list]:
        """(per note: None or {"string": index, "fret": f, "group": g}, problems). Deterministic, no randomness."""
        tuning, opens, errs = self.tuning_of(notes)
        ns = len(opens)
        top = self.ranges["sustain"][1]
        plan: list = [None] * len(notes)
        ok = []
        for i, e in enumerate(notes):
            msg = self._basic(e)
            if msg:
                errs.append(msg)
            else:
                ok.append(i)
        order = sorted(ok, key=lambda i: (notes[i].start, notes[i].pitch))
        busy = [-np.inf] * ns
        cur = [None] * ns
        pos = None
        gi = 0
        i = 0
        while i < len(order):
            t0 = notes[order[i]].start
            j = i
            while j < len(order) and notes[order[j]].start - t0 <= GROUP_EPS:
                j += 1
            group = order[i:j]
            i = j
            gi += 1
            for k in group:
                if notes[k].articulation in PERC:
                    plan[k] = {"perc": True, "group": gi}
            if any(notes[k].articulation == "chuck" for k in group):
                busy = [-np.inf] * ns                       # the hand stops every string
            pl = [k for k in group if notes[k].articulation not in PERC]
            if not pl:
                continue
            strums = sorted({str(notes[k].params["strum"]) for k in pl if notes[k].params.get("strum") is not None})
            if len(strums) > 1 or (strums and strums[0] not in ("down", "up")):
                errs.append(f"{self.id}: params.strum must be 'down' or 'up' for the whole chord at t={t0:.2f} (got {strums})")
            if len(pl) > ns:
                errs.append(f"{self.id}: {len(pl)} notes at once at t={t0:.2f} (the instrument has {ns} strings)")
                continue
            cands = []
            bad = False
            for k in pl:
                p = float(notes[k].pitch)
                c = {s: p - o for s, o in enumerate(opens) if -1e-6 <= p - o <= self.MAX_FRET + 1e-6 and p <= top + 1e-6}
                want = notes[k].params.get("string")
                if want is not None:
                    try:
                        s = ns - int(want)
                    except (TypeError, ValueError):
                        s = -1
                    if s not in c:
                        errs.append(f"{self.id}: {midi_to_name(int(round(p)))} cannot be played on string {want} "
                                    f"(tuning {tuning}) at t={t0:.2f}")
                        bad = True
                    c = {s: c[s]} if s in c else {}
                if not c and not bad:
                    errs.append(f"{self.id}: {midi_to_name(int(round(p)))} is on no string of tuning {tuning} at t={t0:.2f}")
                    bad = True
                cands.append(c)
            if bad:
                continue
            best = None
            for perm in permutations(range(ns), len(pl)):
                cost = 0.0
                fr = []
                for idx, s in enumerate(perm):
                    c = cands[idx]
                    if s not in c:
                        cost = None
                        break
                    f = c[s]
                    cost += 0.02 * f
                    same = cur[s] is not None and abs(cur[s] - float(notes[pl[idx]].pitch)) < 1e-6
                    if same:
                        cost -= 0.5
                    elif busy[s] > t0 + 1e-6:
                        cost += 4.0
                    if f > 0.5 and pos is not None:
                        cost += 0.15 * min(abs(f - pos), 12.0)
                    fr.append(f)
                if cost is None:
                    continue
                fretted = [f for f in fr if f > 0.5]
                if len(fretted) > 1:
                    cost += 0.3 * max(0.0, max(fretted) - min(fretted) - 4.0)
                if best is None or cost < best[0] - 1e-9:
                    best = (cost, perm, fr)
            if best is None:
                names = " ".join(midi_to_name(int(round(notes[k].pitch))) for k in pl)
                errs.append(f"{self.id}: no fingering for [{names}] at t={t0:.2f}: two of them need the same string "
                            f"(tuning {tuning}: {' '.join(midi_to_name(int(o)) for o in opens)})")
                continue
            _, perm, fr = best
            for idx, s in enumerate(perm):
                e = notes[pl[idx]]
                plan[pl[idx]] = {"string": s, "fret": fr[idx], "group": gi, "strum": strums[0] if strums else None}
                busy[s] = e.start + (self.RING if e.params.get("let_ring") else e.duration)
                cur[s] = float(e.pitch)
            fretted = [f for f in fr if f > 0.5]
            if fretted:
                pos = float(np.mean(fretted))
        return plan, errs

    def problems(self, notes) -> list[str]:
        """Everything a player could not do: range, articulation, velocity, a chord with more notes than strings
        or with two notes that need the same string. (Notes that merely follow each other on one string are not
        a problem: the later one stops the earlier one, as on the instrument.)"""
        out = self.assign(list(notes))[1]
        for e in notes:
            ms = e.params.get("strum_ms")
            if ms is not None and not (0.0 <= float(ms) <= 80.0):
                out.append(f"{self.id}: params.strum_ms {ms} outside 0..80 at t={e.start:.2f}")
        return out

    def fingering(self, notes) -> list[dict]:
        """For the composer: string (1 = the first string, the one a down strum reaches last), fret, the pluck
        time, and when and why each note stops ("off" = its written end, "choke" = the next pluck on its string,
        "mute" = a chuck; None = it rings out). Timing as rendered, without the seeded jitter."""
        notes = sorted(notes, key=lambda e: (e.start, e.pitch))
        plan, errs = self.assign(notes)
        if errs:
            raise ValueError("\n".join(errs[:20]))
        ns = len(self.tuning_of(notes)[1])
        self._timing(notes, plan, None)
        return [{"pitch": e.pitch, "start": round(pl.get("t", e.start), 6), "articulation": e.articulation,
                 **({} if pl.get("perc") else {"string": ns - pl["string"], "fret": pl["fret"],
                                              "stop": None if pl["stop"] is None else round(pl["stop"], 6),
                                              "stopped_by": pl["kind"]})}
                for e, pl in zip(notes, plan)]

    def _timing(self, notes, plan, rng) -> None:
        """Adds the real pluck time `t`, the pluck's share of the dynamic `vscale`, and `stop` / `kind`."""
        groups: dict = {}
        for i, pl in enumerate(plan):
            if pl is not None and not pl.get("perc"):
                groups.setdefault(pl["group"], []).append(i)
            elif pl is not None:
                pl["t"] = notes[i].start
        for g in sorted(groups):
            idx = groups[g]
            strum = plan[idx[0]]["strum"]
            for i in idx:
                plan[i]["t"], plan[i]["vscale"] = notes[i].start, 1.0
            if strum in ("down", "up") and len(idx) > 1:
                ms = next((notes[i].params["strum_ms"] for i in idx if notes[i].params.get("strum_ms") is not None), None)
                gap = self.STRUM_GAP if ms is None else float(ms) / 1000.0
                seq = sorted(idx, key=lambda i: plan[i]["string"], reverse=(strum == "up"))
                t = 0.0
                for n, i in enumerate(seq):
                    if n:
                        dist = abs(plan[i]["string"] - plan[seq[n - 1]]["string"])
                        jit = float(rng.uniform(-self.STRUM_JITTER, self.STRUM_JITTER)) if (rng is not None and self.humanize) else 0.0
                        t += gap * dist * (1.0 + jit)
                    plan[i]["t"] = notes[i].start + t
                    plan[i]["vscale"] = (self.UP_STROKE if strum == "up" else 1.0) * (1.0 - self.STRUM_TAPER * n)
            elif len(idx) > 1 and rng is not None and self.humanize:
                for i in idx:
                    plan[i]["t"] = notes[i].start + float(rng.uniform(0.0, self.PINCH))
        # stops: the written end, the next pluck on the string, a chuck
        per_string: dict = {}
        for i, pl in enumerate(plan):
            if pl is not None and not pl.get("perc"):
                e = notes[i]
                pl["stop"], pl["kind"] = (None, None) if e.params.get("let_ring") else (max(e.start + e.duration, pl["t"] + 0.010), "off")
                per_string.setdefault(pl["string"], []).append(i)
        for s, idx in per_string.items():
            idx.sort(key=lambda i: plan[i]["t"])
            for a, b in zip(idx, idx[1:]):
                tb = plan[b]["t"] - self.CHOKE_PRE
                if plan[a]["stop"] is None or tb < plan[a]["stop"]:
                    plan[a]["stop"], plan[a]["kind"] = max(tb, plan[a]["t"] + 0.004), "choke"
        chucks = sorted(notes[i].start for i, pl in enumerate(plan) if pl is not None and pl.get("perc") and notes[i].articulation == "chuck")
        for tc in chucks:
            for i, pl in enumerate(plan):
                if pl is None or pl.get("perc") or not (pl["t"] < tc - 1e-9):
                    continue
                if pl["stop"] is None or tc < pl["stop"]:
                    pl["stop"], pl["kind"] = max(tc, pl["t"] + 0.004), "mute"

    # ---------------------------------------------------------------------------------------- takes
    def pool(self, pitch: float) -> list[_Zone]:
        k = round(float(pitch), 3)
        got = self._pools.get(k)
        if got is None:
            d = sorted((abs(z.root - k), z.key, z) for z in self.zones)
            dmin = d[0][0]
            got = [z for dd, _, z in d if dd <= dmin + self.POOL_MARGIN]
            if len(got) < 2 and self.RR_NEIGHBOUR > 0:
                other = [z for dd, _, z in d if z.nominal != got[0].nominal and dd <= self.RR_NEIGHBOUR]
                if other:
                    got.append(other[0])
            self._pools[k] = got
        return got

    def take_audio(self, z: _Zone) -> np.ndarray:
        x = prepared(z.key, round(z.hz, 3), round(z.stiff, 6))
        if z.bands is None:
            z.bands = band_spectrum(x, 0, 0.4)
            z.seconds = len(x) / SR
        return x

    def played(self, z: _Zone, step: float) -> np.ndarray:
        """The whole take read at `step` (windowed sinc), float32 (n, 2), read-only; cached per (take, step)."""
        key = (z.key, round(step, 10))
        full = self._cache.get(key)
        if full is not None:
            self._cache.move_to_end(key)
            return full
        x = self.take_audio(z)
        full = resample(x, step, out_len=max(1, int((len(x) - 1) / step)), start=0.0)
        full.flags.writeable = False
        self._cache[key] = full
        self._cache_bytes += full.nbytes
        while self._cache_bytes > self.CACHE_BYTES and len(self._cache) > 1:
            self._cache_bytes -= self._cache.popitem(last=False)[1].nbytes
        return full

    # ---------------------------------------------------------------------------------------- levels
    def dyn_db(self, d: float) -> float:
        d = float(np.clip(d, 0.02, 1.0))
        return 20.0 * (self.P_LO if d <= D_REF else self.P_HI) * float(np.log10(d / D_REF))

    def tilt_slope(self, d: float) -> float:
        """dB per octave of the force filter at dynamic d (0 at velocity 96: the recorded stroke)."""
        d = float(np.clip(d, 0.02, 1.0))
        return float(np.clip(self.force["tau"] * 20.0 * self.P_LO * np.log10(d / D_REF), self.TILT_MIN, self.TILT_MAX))

    def trim_db(self, art: str, pitch: float) -> float:
        t = self.trims.get(art)
        if not t:
            return 0.0
        ks = sorted(t)
        return float(np.interp(pitch, ks, [t[k] for k in ks]))

    @staticmethod
    def _interp(table, p: float) -> float:
        return float(np.interp(p, [a for a, _ in table], [b for _, b in table]))

    @staticmethod
    def _expr0(e) -> float:
        if not e.expr:
            return 1.0
        pts = np.asarray(e.expr, dtype=float)
        return float(np.interp(0.0, pts[:, 0], pts[:, 1]))

    # ---------------------------------------------------------------------------------------- one pluck
    def _pluck(self, out: np.ndarray, e, pl: dict, rng, rr: dict) -> None:
        art = e.articulation
        p = float(e.pitch)
        f0 = midi_to_hz(p)
        d = float(np.clip(e.velocity / 127.0 * self._expr0(e) * pl["vscale"], 0.02, 1.0))
        dt, lvl_j, att, comb = d, 0.0, 0.0, None
        if self.humanize:
            dt = float(np.clip(d * np.exp(np.clip(rng.normal(0.0, self.FORCE_JIT), -2 * self.FORCE_JIT, 2 * self.FORCE_JIT)), 0.02, 1.0))
            lvl_j = float(np.clip(rng.normal(0.0, self.LEVEL_JIT), -2 * self.LEVEL_JIT, 2 * self.LEVEL_JIT))
            att = float(rng.uniform(-self.ATTACK_VAR, self.ATTACK_VAR))
            comb = (float(rng.uniform(*self.COMB_DELTA)), float(rng.uniform(*self.COMB_A)) * (1.0 if rng.random() < 0.5 else -1.0))
        pool = self.pool(p)
        if "_take" in e.params:                      # calibration and tests: force one take
            pool = [z for z in self.zones if z.key == e.params["_take"]]
        key = round(p, 2)
        c = rr.get(key)
        if c is None:
            c = int(rng.integers(0, 1 << 16)) if self.humanize else 0
        rr[key] = c + 1
        z = pool[c % len(pool)]
        pl["take"] = z.key
        cents = float(e.params.get("detune", 0.0)) - (z.stac_cents if art == "staccato" else 0.0)
        step = 2.0 ** ((p + cents / 100.0 - z.root) / 12.0)
        full = self.played(z, step)
        lead = LEAD / step
        t0 = pl["t"]
        stop, kind = pl["stop"], pl["kind"]
        need = len(full)
        t_low = self._interp(self.MUTE_T60, p)
        if art == "staccato":
            need = min(need, int(lead + (1.75 * t_low + 0.01) * SR))
        rel = 0.0
        if stop is not None:
            rel = {"off": self._interp(self.RELEASE, p), "choke": self.CHOKE_LEN, "mute": self.HAND_MUTE}[kind]
            need = min(need, int(np.ceil(lead + (stop - t0 + rel) * SR)) + 2)
        y = np.array(full[:max(need, 8)], dtype=np.float64)
        m = len(y)
        a0 = int(round(lead))

        level_db = self.global_db + z.gain_db + self.dyn_db(d) + lvl_j + self.trim_db(art, p)
        if comb is not None:
            # the finger never lands on the same point of the string: y + a y(t - delta T0), colour only
            dsh = int(round(comb[0] / f0 * SR))
            if 1 <= dsh < m:
                ys = np.zeros_like(y)
                ys[dsh:] = y[:-dsh]
                y += comb[1] * ys
                a = comb[1]
                level_db -= loudness_change_db(z.bands, step, lambda f: 10 * np.log10(1 + a * a + 2 * a * np.cos(2 * np.pi * f * dsh / SR)))
        if att != 0.0 and a0 < m:
            ka = int(self.ATTACK_T * SR)
            g = np.ones(m)
            g[:a0] = 1.0 + att
            k = min(ka, m - a0)
            g[a0:a0 + k] = 1.0 + att * rise(ka)[::-1][:k]
            y *= g[:, None]
        gs = self.tilt_slope(dt)
        if abs(gs) > 0.02:
            pivot, octs = self.force["pivot"], self.force["octaves"]
            sos = tilt_sos(f0, gs, pivot, octs)
            if len(sos):
                y = signal.sosfilt(sos, y, axis=0)
                level_db -= loudness_change_db(z.bands, step, lambda f: tilt_db(f, f0, gs, pivot, octs))
        y *= 10.0 ** (level_db / 20.0)

        if art == "staccato":
            # the palm lies on the strings at the bridge: everything decays from the pluck on, the top first
            fl = float(np.clip(self.MUTE_SPLIT * f0, 200.0, 6000.0))
            sos = signal.butter(2, fl, "low", fs=SR, output="sos")
            low = signal.sosfiltfilt(sos, y, axis=0) if m > 64 else y
            t = np.maximum(np.arange(m) - a0, 0) / SR
            y = low * np.exp(-LN1000 * t / t_low)[:, None] + (y - low) * np.exp(-LN1000 * t / self.MUTE_T60_HIGH)[:, None]
            fo = min(m, int(0.008 * SR))
            y[m - fo:] *= rise(fo)[::-1][:, None]
        if stop is not None:
            g0 = int(round(lead + (stop - t0) * SR))
            if g0 < m:
                env = np.ones(m)
                r = max(8, int(round(rel * SR)))
                k = min(r, m - g0)
                if kind == "off":
                    # the finger lifts: the upper partials go first (zero-phase low-pass faded in, so no pitch
                    # bend), then the rest
                    b0 = max(0, g0 - int(0.02 * SR))
                    if m - b0 > 64:
                        sos_d = signal.butter(2, float(np.clip(3.0 * f0, 250.0, 6000.0)), "low", fs=SR, output="sos")
                        lp = signal.sosfiltfilt(sos_d, y[b0:], axis=0)
                        w = np.zeros(m - b0)
                        kd = min(int(self.DARK_T * SR), m - g0)
                        w[g0 - b0: g0 - b0 + kd] = rise(int(self.DARK_T * SR))[:kd]
                        w[g0 - b0 + kd:] = 1.0
                        y[b0:] = y[b0:] * (1.0 - w)[:, None] + lp * w[:, None]
                    env[g0:g0 + k] = release_curve(r, 4.0)[:k]
                else:
                    env[g0:g0 + k] = rise(r)[::-1][:k]
                env[g0 + k:] = 0.0
                y *= env[:, None]
        pk = float(np.abs(y).max()) if m else 0.0
        if self.limiter and pk > self._ceiling:       # one pluck never exceeds the ceiling: a 4 ms dip at its peak
            y, gr = safety_limiter(y, threshold_db=self.PLUCK_CEILING_DB, knee_db=0.5, lookahead=0.002, release=0.004)
            self.last_ceiling_db = max(self.last_ceiling_db, gr)
        start = int(round(t0 * SR - lead))
        if start < 0:                                 # a note at t = 0: drop the silent lead, soft edge
            y = y[-start:]
            f = min(len(y), int(0.0005 * SR))
            y[:f] *= rise(f)[:, None]
            start = 0
        avail = len(out) - start
        if len(y) > avail > 0:                         # still ringing where the buffer ends
            y = y[:avail] * end_fit(avail, avail, min(0.3, 0.5 * avail / SR))[:, None]
        mix_into(out, y, start)

    def _perc(self, out: np.ndarray, e, rng) -> None:
        key, gain = self.perc[e.articulation]
        x = prepared(key)
        d = float(np.clip(e.velocity / 127.0 * self._expr0(e), 0.02, 1.0))
        step, lvl_j = 1.0, 0.0
        if self.humanize:
            step = 2.0 ** (float(rng.uniform(-0.35, 0.35)) / 12.0)
            lvl_j = float(np.clip(rng.normal(0.0, 0.4), -0.8, 0.8))
        y = resample(x, step, out_len=max(1, int((len(x) - 1) / step)), start=0.0).astype(np.float64)
        gs = self.tilt_slope(d)
        if abs(gs) > 0.02:
            y = signal.sosfilt(tilt_sos(150.0, gs, self.force["pivot"], self.force["octaves"]), y, axis=0)
        y *= 10.0 ** ((gain + self.dyn_db(d) + lvl_j) / 20.0)
        start = int(round(e.start * SR - LEAD / step))
        if start < 0:
            y = y[-start:]
            start = 0
        mix_into(out, y, start)

    # ---------------------------------------------------------------------------------------- render
    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        plan, errs = self.assign(notes)
        self._timing(notes, plan, rng)
        self.last_plan = plan
        self.last_ceiling_db = 0.0
        rr: dict = {}
        done_perc = set()
        for e, pl in zip(notes, plan):
            if pl is None:                             # strict=False: an unplayable note is left out
                continue
            if pl.get("perc"):
                k = (e.articulation, pl["group"])      # several chucks written as one chord are one stroke
                if k not in done_perc:
                    done_perc.add(k)
                    self._perc(out, e, rng)
                continue
            self._pluck(out, e, pl, rng, rr)
        self.last_gr_db = 0.0
        if self.limiter:
            out, self.last_gr_db = safety_limiter(out, threshold_db=-1.5)
        return out

    def describe(self) -> dict:
        d = super().describe()
        d["tunings"] = {k: [midi_to_name(int(o)) for o in v] for k, v in self.TUNINGS.items()}
        d["default_tuning"] = self.DEFAULT_TUNING
        return d


class Ukulele(FrettedPlucked):
    id = "ukulele"
    name = "Tenor ukulele (FreePats, one recorded dynamic)"
    INST = "ukulele"
    TUNINGS = {"gcea": (67, 60, 64, 69)}       # re-entrant: G4 C4 E4 A4, as a down strum meets them
    DEFAULT_TUNING = "gcea"
    MAX_FRET = 17
    ranges = {"sustain": (60, 86), "staccato": (60, 86), "chuck": (60, 86), "tap": (60, 86)}
    max_polyphony = 4
    tail = 0.5
    FORCE = "finger"
    COMB_A = (0.10, 0.26)                       # one take per note: the pluck-point variation does all the work
    RING = 2.5


class Banjo(FrettedPlucked):
    id = "banjo"
    name = "Banjo (a six-string guitar-banjo: ganjo, one recorded dynamic)"
    INST = "banjo"
    TUNINGS = {"guitar": (40, 45, 50, 55, 59, 64),      # E2 A2 D3 G3 B3 E4: what the recorded instrument is
               "open_g": (67, 50, 55, 59, 62)}          # g4 D3 G3 B3 D4: a five-string's strings, same sound
    DEFAULT_TUNING = "guitar"
    MAX_FRET = 19
    ranges = {"sustain": (40, 74), "staccato": (40, 74)}
    max_polyphony = 6
    tail = 0.5
    FORCE = "pick"
    P_LO, P_HI = 1.5, 0.5
    POOL_MARGIN = 0.35
    RR_NEIGHBOUR = 1.6
    RELEASE = ((40, 0.12), (74, 0.07))
    MUTE_T60 = ((40, 0.28), (74, 0.16))
    MUTE_SPLIT = 4.5              # the low strings' fundamentals are 30..50 dB down: partials 2-4 carry the pitch
    STRUM_GAP = 0.008
    RING = 1.2
