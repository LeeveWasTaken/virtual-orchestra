"""Where on the neck each note is played: string and fret for every note of a part.

A guitar has six strings (standard tuning E2 A2 D3 G3 B3 E4; string 1 is the high E, as guitarists count) and
one note per string at a time. `finger(notes, max_fret)` walks the part in time order:

  * notes that start together are a chord: every assignment of its notes to different strings is tried (depth
    first, cheapest first) and the cheapest one inside a stretch of MAX_SPAN frets is taken;
  * a string that still holds a WRITTEN note (its end is more than OVERLAP_TOL away) cannot take another: if
    the new note has no other string, the note that blocks it is moved to another free string where that is
    possible, else the new note is reported as unplayable;
  * a string that only rings on (`params.ring`, or a note already past its written end) may be taken: the new
    pluck ends the old note, as on the instrument. Taking a free string is cheaper;
  * a legato note (hammer-on or pull-off) goes on the string of the note it is slurred from: the most recent
    note that is still sounding or ended within LEGATO_GAP of its start, if the new pitch lies on that string
    within SLUR_REACH frets (or one of the two is the open string). Otherwise it is an ordinary pluck;
  * `params.string` (1..6) fixes the string.

Cost of a place: how high up the neck it is (open strings and the first position are home, every fret above
the fourth costs more), a string that is ringing (12: let it ring if another string will do), and a little for
the distance from the hand (a window of four frets that follows the playing; less for chords of three or more
notes and after a rest of SHIFT_REST, when the hand has time to move). So chords fall into the open positions
and a line climbs the neck only as far as its notes ask. Nothing here is random: the same part is always
fingered the same way.
"""
from __future__ import annotations

from dataclasses import dataclass, field

OPEN = {6: 40, 5: 45, 4: 50, 3: 55, 2: 59, 1: 64}
MAX_SPAN = 5            # frets between the lowest and the highest stopped note of a chord
OVERLAP_TOL = 0.06      # s: a string is free if its written note ends within this time
LEGATO_GAP = 0.04       # s (CONTRACT 4)
SLUR_REACH = 5          # frets a hammer-on or pull-off can span on one string
SHIFT_REST = 0.35       # s without a new note: time enough to move the hand
HELD = 1000.0           # cost of a string that holds a written note (never chosen if anything else works)


@dataclass
class Place:
    string: int = 0
    fret: int = 0
    slur_from: int = -1          # index of the note this one is slurred from (legato), else -1
    problem: str = ""


@dataclass
class _State:
    on: dict = field(default_factory=lambda: {s: [] for s in OPEN})   # string -> [note index, ...] in time order
    hand: float = 1.0
    free: bool = True            # the hand may move: a chord, or the first note after a rest
    last: float = -1e9           # start of the previous note


def places(pitch: float, max_fret: int) -> list[tuple[int, int]]:
    p = int(round(pitch))
    return [(s, p - o) for s, o in OPEN.items() if 0 <= p - o <= max_fret]


def _is_legato(e) -> bool:
    return e.articulation == "legato" or bool(e.params.get("legato"))


def _ring(e) -> bool:
    return bool(e.params.get("ring"))


def finger(notes: list, max_fret: int) -> list[Place]:
    """One Place per note (notes sorted by start, then pitch). Place.problem is set where a real player fails."""
    out = [Place() for _ in notes]
    st = _State()

    def held_by(s: int, t: float, skip: int = -1) -> int:
        """Index of the written note that still occupies string s at time t, or -1."""
        for i in reversed(st.on[s][-4:]):
            if i == skip:
                continue
            e = notes[i]
            if e.start <= t + 1e-9 and not _ring(e) and e.end - OVERLAP_TOL > t:
                return i
        return -1

    def sounding(s: int, f: int, t: float) -> bool:
        """Is string s ringing with ANOTHER note? (Plucking the same fret again costs nothing.)"""
        return any(_ring(notes[i]) and notes[i].start < t and out[i].fret != f for i in st.on[s][-1:])

    def cost(s: int, f: int, t: float) -> float:
        c = 0.0
        if held_by(s, t) >= 0:
            c += HELD
        elif sounding(s, f, t):
            c += 12.0
        if f == 0:
            return c + 0.4
        c += 0.15 * f + 0.6 * max(0, f - 4)                 # the first position is home; higher up costs more
        return c + (0.1 if st.free else 0.3) * max(0.0, st.hand - f, f - (st.hand + 3.0))

    def free_for(i: int, s: int) -> bool:
        """Can note i (already placed elsewhere) live on string s for its whole written length?"""
        e = notes[i]
        for j in st.on[s]:
            o = notes[j]
            if o.start < e.end - OVERLAP_TOL and e.start < (1e18 if _ring(o) else o.end - OVERLAP_TOL):
                return False
        return True

    def move(i: int, t: float) -> bool:
        """Move the placed note i to another string that is free for it. True if it worked."""
        if out[i].slur_from >= 0 or "string" in notes[i].params or any(out[j].slur_from == i for j in range(len(notes))):
            return False
        for s, f in sorted(places(notes[i].pitch, max_fret), key=lambda sf: cost(sf[0], sf[1], notes[i].start)):
            if s != out[i].string and free_for(i, s):
                st.on[out[i].string].remove(i)
                st.on[s].append(i)
                st.on[s].sort(key=lambda j: notes[j].start)
                out[i].string, out[i].fret = s, f
                return True
        return False

    def slur_source(i: int) -> int:
        e = notes[i]
        best = -1
        for s in OPEN:
            for j in reversed(st.on[s]):
                o = notes[j]
                if o.start < e.start - 1e-6 and (o.end >= e.start - LEGATO_GAP or _ring(o)):
                    if best < 0 or (o.start, -abs(o.pitch - e.pitch)) > (notes[best].start, -abs(notes[best].pitch - e.pitch)):
                        best = j
                break
        return best

    def options(i: int) -> list[tuple[int, int, int]]:
        """(string, fret, slur_from) choices of note i, legato and params.string applied."""
        e = notes[i]
        cands = places(e.pitch, max_fret)
        if "string" in e.params:
            cands = [c for c in cands if c[0] == int(e.params["string"])]
        if _is_legato(e):
            j = slur_source(i)
            if j >= 0 and int(round(notes[j].pitch)) != int(round(e.pitch)):
                s0, f0 = out[j].string, out[j].fret
                for s, f in cands:
                    if s == s0 and (abs(f - f0) <= SLUR_REACH or f == 0 or f0 == 0):
                        return [(s, f, j)]
        return [(s, f, -1) for s, f in cands]

    i = 0
    n = len(notes)
    while i < n:
        k = i + 1
        while k < n and abs(notes[k].start - notes[i].start) <= 0.002:
            k += 1
        group = list(range(i, k))
        t = notes[i].start
        st.free = len(group) >= 3 or t - st.last >= SHIFT_REST
        st.last = t
        opts = {g: options(g) for g in group}
        for attempt in range(3):
            best: list = [None, float("inf")]
            order = sorted(group, key=lambda g: len(opts[g]))

            def dfs(pos: int, used: dict, c: float):
                if c >= best[1]:
                    return
                if pos == len(order):
                    fr = [f for (_s, f, _j) in used.values() if f > 0]
                    span = (max(fr) - min(fr)) if fr else 0
                    c2 = c + (300.0 * (span - MAX_SPAN) if span > MAX_SPAN else 0.25 * span)
                    # a higher note on a lower string than a lower note: possible, unusual
                    ch = sorted(used.items(), key=lambda kv: notes[kv[0]].pitch)
                    c2 += 4.0 * sum(1 for a, b in zip(ch[:-1], ch[1:]) if b[1][0] > a[1][0])
                    if c2 < best[1]:
                        best[0], best[1] = dict(used), c2
                    return
                g = order[pos]
                taken = {v[0] for v in used.values()}
                for s, f, j in sorted(opts[g], key=lambda o: cost(o[0], o[1], t)):
                    if s in taken:
                        continue
                    slur = 0.0 if j < 0 else -HELD * (1 if held_by(s, t) == j else 0)   # the slurred-from note frees its string
                    used[g] = (s, f, j)
                    dfs(pos + 1, used, c + cost(s, f, t) + slur)
                    del used[g]

            dfs(0, {}, 0.0)
            if best[0] is None:
                break
            blockers = {held_by(s, t) for g, (s, f, j) in best[0].items() if held_by(s, t) >= 0 and held_by(s, t) != j}
            if not blockers or attempt == 2 or not any(move(b, t) for b in sorted(blockers)):
                break
        if best[0] is None:
            names = ", ".join(str(int(round(notes[g].pitch))) for g in group)
            for g in group:
                c = opts[g] or places(notes[g].pitch, max_fret) or [(1, 0)]
                out[g].string, out[g].fret = c[0][0], c[0][1]
                out[g].problem = (f"pitch {notes[g].pitch} is not on string {notes[g].params.get('string')}" if not opts[g]
                                  else f"chord ({names}) needs one string twice")
                st.on[out[g].string].append(g)
        else:
            fr = [f for (_s, f, _j) in best[0].values() if f > 0]
            span = (max(fr) - min(fr)) if fr else 0
            for g, (s, f, j) in best[0].items():
                out[g].string, out[g].fret, out[g].slur_from = s, f, j
                b = held_by(s, t)
                if b >= 0 and b != j:
                    out[g].problem = (f"needs string {s}, which still holds pitch {int(round(notes[b].pitch))} "
                                      f"until t={notes[b].end:.2f}")
                elif span > MAX_SPAN:
                    out[g].problem = f"chord needs a stretch of {span} frets (max {MAX_SPAN})"
                st.on[s].append(g)
            if fr:
                st.hand = 0.5 * st.hand + 0.5 * max(1.0, min(fr))
        i = k
    return out
