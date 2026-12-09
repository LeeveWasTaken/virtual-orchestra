"""vo: the orchestra's one command line. It is how Claude (and later the desktop app's engine sidecar) drives
everything: every command prints a short human summary, and with --json a machine-readable result on stdout
(the steps' own output then goes to stderr).

    python music/vo.py pieces                         # the library: id, title, kind, what is built
    python music/vo.py new my-piece --ensemble string-quartet [--title T] [--key "D minor"] [--bpm 72] [--metre 3/4]
    python music/vo.py new my-piece --parts cello=cello_solo piano=piano_concert      # any instruments
    python music/vo.py new --list                     # the ensembles, from one player to the orchestra and choir
    python music/vo.py libraries my-piece [--fetch]   # the sample libraries a piece needs, found or missing (GB)
    python music/vo.py libraries --for piano_concert  # ... or some instruments
    python music/vo.py build lemon-street [--tests] [--force] [--app] [--game] [--jobs 6]
                                                      # score -> libraries -> check -> render -> mix (-> exports)
    python music/vo.py score lemon-street             # write the events from the score code
    python music/vo.py check lemon-street             # validate the score (playability, the form, the piece's rules)
    python music/vo.py render lemon-street [--only sax bass] [--force]
    python music/vo.py mix lemon-street
    python music/vo.py export lemon-street [--app] [--game]   # --app: the visualizer's data; --game: the piece's
                                                              # own game export step, if it has one
    python music/vo.py instruments                    # every instrument id: family, ranges per articulation, polyphony
    python music/vo.py instruments drumkit rhodes     # those in full: key map, params (the same with --json)
    python music/vo.py test [cellos horns ...]        # instrument test suites (all when none is named)
    python music/vo.py test engine                    # engine tests: time maps, composition kit, formats, exporter,
                                                      # the performance engine (alone: test perform)
    python music/vo.py measure FILE.wav [...]         # loudness, true peak, sample peak, centroid, length
    python music/vo.py serve                          # JSON-RPC over stdio for the desktop app (see cmd_serve)

A piece is a folder music/pieces/<id>/ with a piece.toml (title, kind, loop, steps); its renders and mixes go to
music/out/<id>/ (git-ignored). Needs the CC0 sample libraries (music/libraries.json) for render and test.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import tomllib
from pathlib import Path

MUSIC = Path(__file__).resolve().parent
ROOT = MUSIC.parent
sys.path.insert(0, str(MUSIC))

from core.paths import OUT, PIECES, piece_paths  # noqa: E402

JSON_MODE = False


def say(*a) -> None:
    print(*a, file=sys.stderr if JSON_MODE else sys.stdout, flush=True)


def rel(p: Path) -> str:
    try:
        return Path(p).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)


def run(args: list[str], label: str) -> dict:
    """Run one step (a Python script) from the repository root; its output streams through."""
    t0 = time.time()
    say(f"\n>>> {label}: {' '.join(args)}")
    r = subprocess.run([sys.executable, *args], cwd=ROOT, stdout=sys.stderr if JSON_MODE else None)
    secs = round(time.time() - t0, 1)
    say(f"<<< {label}: {'ok' if r.returncode == 0 else f'FAILED ({r.returncode})'} in {secs} s")
    return {"step": label, "ok": r.returncode == 0, "code": r.returncode, "seconds": secs}


# ---------------------------------------------------------------------------------------------- pieces
def load_piece(pid: str) -> dict:
    f = PIECES / pid / "piece.toml"
    if not f.exists():
        known = ", ".join(sorted(p.parent.name for p in PIECES.glob("*/piece.toml"))) or "none"
        raise SystemExit(f"no piece '{pid}' (music/pieces/{pid}/piece.toml); pieces: {known}")
    d = tomllib.loads(f.read_text(encoding="utf-8"))
    d["_dir"] = f.parent
    return d


def all_pieces() -> list[dict]:
    return [load_piece(p.parent.name) for p in sorted(PIECES.glob("*/piece.toml"))]


def render_jobs(piece: dict) -> list[tuple[Path, Path, float, str]]:
    """(events file, output folder, tail seconds, label) for every render step; {name} expands over the files."""
    src, out = piece["_dir"], OUT / piece["id"]
    jobs = []
    for step in piece.get("steps", {}).get("render", []):
        pat = step["events"]
        if "{name}" in pat:
            pre, post = pat.split("{name}")
            for ev in sorted(src.glob(pat.replace("{name}", "*"))):
                rel_ev = ev.relative_to(src).as_posix()
                name = rel_ev[len(pre):len(rel_ev) - len(post)]
                jobs.append((ev, out / step["out"].replace("{name}", name), float(step.get("tail", 16.0)), name))
        else:
            jobs.append((src / pat, out / step["out"], float(step.get("tail", 16.0)), Path(pat).stem))
    return jobs


def built(piece: dict) -> dict:
    """What of a piece exists on this machine: its events, its dry tracks, its master(s) and its data for the app."""
    P = piece_paths(piece["id"])
    if piece.get("mixer") != "stream":      # a looping piece: one events file, the loop mixer's master, formats 1, 2
        return {"events": P["events"].exists(), "tracks": (P["tracks"] / "tracks.json").exists(),
                "master": (P["mix"] / "music_theme.wav").exists(), "app": (P["app_data"] / "piece.json").exists()}
    jobs = render_jobs(piece)               # one render step per unit; the streaming mixer writes mix/<unit>/
    units = len(piece.get("units") or jobs)
    return {"events": bool(jobs) and all(ev.exists() for ev, _, _, _ in jobs),
            "tracks": bool(jobs) and all((out / "tracks.json").exists() for _, out, _, _ in jobs),
            "master": units > 0 and len(list(P["mix"].glob("*/master.flac"))) >= units,
            "app": (P["app_data"] / "piece.v2.json").exists()}


def cmd_pieces(a) -> dict:
    rows = []
    for p in all_pieces():
        rows.append({"id": p["id"], "title": p.get("title"), "kind": p.get("kind"), "loop": p.get("loop", False),
                     "length_seconds": p.get("length_seconds"), "mixer": p.get("mixer"), "built": built(p)})
    for r in rows:
        b = r["built"]
        say(f"{r['id']:<20} {r['title'] or '':<28} {r['kind'] or '':<9} {'loop' if r['loop'] else '':<5} "
            f"events {'y' if b['events'] else '-'}  tracks {'y' if b['tracks'] else '-'}  "
            f"master {'y' if b['master'] else '-'}  app {'y' if b['app'] else '-'}")
    return {"ok": True, "pieces": rows}


def step_score(piece: dict) -> list[dict]:
    return [run([rel(piece["_dir"] / s)], f"score {s}") for s in piece.get("steps", {}).get("score", [])]


def step_check(piece: dict) -> list[dict]:
    c = piece.get("steps", {}).get("check")
    return [run([rel(piece["_dir"] / c)], "check")] if c else []


def step_render(piece: dict, a) -> list[dict]:
    res = []
    for ev, out, tail, label in render_jobs(piece):
        args = [rel(MUSIC / "render.py"), rel(ev), "--out", rel(out), "--jobs", str(a.jobs), "--tail", f"{tail:g}"]
        if a.force:
            args.append("--force")
        if getattr(a, "only", None):
            args += ["--only", *a.only]
        res.append(run(args, f"render {label}"))
    return res


def step_mix(piece: dict) -> list[dict]:
    mixer = piece.get("mixer")
    if mixer == "stream":       # pieces that do not loop, any length: units, mastering profile, FLAC master/stems/shares
        return [run([rel(MUSIC / "mix" / "stream_mix.py"), "--piece", piece["id"]], "mix")]
    if mixer != "loop":
        raise SystemExit(f"{piece['id']}: unknown mixer '{mixer}' (loop | stream)")
    cfg = piece["_dir"] / piece["steps"]["mix_config"]
    return [run([rel(MUSIC / "mix" / "mix.py"), "--config", rel(cfg)], "mix")]


def step_export(piece: dict, app: bool, game: bool, force: bool = False) -> list[dict]:
    res = []
    if app:
        if piece.get("mixer") == "stream":      # format 2 only, from the streaming mixer's outputs
            args = [rel(MUSIC / "export" / "stream_export.py"), "--piece", piece["id"]]
        else:                                   # a looping piece: the loop mixer's per-track dump, formats 1 and 2
            args = [rel(MUSIC / "export" / "app_export.py"), "--piece", piece["id"]] + (["--force"] if force else [])
        res.append(run(args, "export app"))
    if game:
        g = piece.get("steps", {}).get("game_export")
        if not g:
            raise SystemExit(f"{piece['id']} has no game export")
        res.append(run([rel(piece["_dir"] / g)], "export game"))
    return res


def finish(results: list[dict], extra: dict | None = None) -> dict:
    ok = all(r["ok"] for r in results)
    out = {"ok": ok, "steps": results, **(extra or {})}
    bad = [r["step"] for r in results if not r["ok"]]
    say(f"\n{'done' if ok else 'FAILED: ' + ', '.join(bad)} ({sum(r['seconds'] for r in results):.0f} s)")
    return out


def step_libraries(piece: dict) -> list[dict]:
    """The libraries this piece's instruments need (read from its events: after the score step)."""
    return [run([rel(MUSIC / "tools" / "fetch_libraries.py"), "--check", "--piece", piece["id"]], "libraries")]


def cmd_build(a) -> dict:
    piece = load_piece(a.piece)
    res = []
    if a.tests:
        res += [run([rel(MUSIC / "tools" / "fetch_libraries.py"), "--check"], "libraries")]
        res += [run_test(f) for f in instrument_folders([])] if res[0]["ok"] else []
        if not all(r["ok"] for r in res):
            return finish(res)
    for step in (lambda: step_score(piece), lambda: step_libraries(piece), lambda: step_check(piece),
                 lambda: step_render(piece, a), lambda: step_mix(piece),
                 lambda: step_export(piece, a.app, a.game, a.force)):
        res += step()
        if not all(r["ok"] for r in res):
            break
    return finish(res, {"piece": piece["id"]})


# ---------------------------------------------------------------------------------------------- new pieces
def cmd_new(a) -> dict:
    """A new piece folder that builds as it stands (music/compose/scaffold.py)."""
    from compose import scaffold
    if a.list or not a.piece:
        rows = scaffold.list_ensembles()
        for r in rows:
            say(f"{r['name']:<20} {r['style']:<9} {r['about']}")
            say(f"{'':<30} {' '.join(r['parts'])}")
        if not a.piece:
            say("\nmake one: python music/vo.py new <id> --ensemble <name> (or --parts track=instrument ...)")
        return {"ok": True, "ensembles": rows}
    try:
        res = scaffold.make(a.piece, title=a.title, ensemble=a.ensemble, parts=a.parts, key=a.key, bpm=a.bpm,
                            metre=a.metre, about=a.about)
    except scaffold.ScaffoldError as e:
        say(f"vo new: {e}")
        return {"ok": False, "error": str(e)}
    say(f"wrote {rel(res['folder'])}/: {', '.join(res['files'])}")
    say(f"{res['title']}: {len(res['parts'])} part(s), {res['key']}, {res['metre']} at {res['bpm']:g}, "
        f"a sound check of {res['notes']} notes ({res['length_seconds']:.1f} s), the {res['style']} profile")
    say(f"next: python music/vo.py libraries {a.piece}    (what to download, if anything)")
    say(f"      python music/vo.py build {a.piece}        (check, render, mix the sound check)")
    say(f"      then write the music in {rel(res['folder'])}/score.py and its rules in check.py")
    return res


def cmd_libraries(a) -> dict:
    """The sample libraries a piece (or some instruments) need: found, or missing with their size."""
    args = [rel(MUSIC / "tools" / "fetch_libraries.py"), "--json"]
    if not a.fetch:
        args.append("--check")
    if a.piece:
        args += ["--piece", a.piece]
    if a.for_ids:
        args += ["--for", *a.for_ids]
    if not a.piece and not a.for_ids:
        args.append("--map" if a.map else "--check")
    r = subprocess.run([sys.executable, *args], cwd=ROOT, stdout=subprocess.PIPE, stderr=sys.stderr, text=True)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"ok": False, "output": r.stdout[-2000:]}


# ---------------------------------------------------------------------------------------------- instruments
def instrument_folders(names: list[str]) -> list[Path]:
    folders = sorted(p.parent for p in (MUSIC / "instruments").glob("*/test_*.py"))
    if names:
        want = set(names)
        folders = [f for f in folders if f.name in want]
        missing = want - {f.name for f in folders}
        if missing:
            raise SystemExit(f"no instrument folder: {sorted(missing)}")
    return folders


def run_test(folder: Path) -> dict:
    test = next(folder.glob("test_*.py"))
    r = run([rel(test)], f"test {folder.name}")
    tr = folder / "test_results.json"
    if tr.exists():
        try:
            r["failures"] = json.loads(tr.read_text(encoding="utf-8")).get("failures")
        except (ValueError, OSError):
            pass
    return r


PERFORM_TEST = "perform/test_perform.py"
ENGINE_TESTS = ["tests/test_timemap.py", "tests/test_compose.py", "tests/test_orchestra.py", "export/test_app_export.py",
                "mix/test_stream_mix.py",
                "export/test_stream_export.py", PERFORM_TEST]


def cmd_test(a) -> dict:
    names = list(a.names)
    res = []
    if "perform" in names:                      # the performance engine alone (it is also part of `engine`)
        names.remove("perform")
        if "engine" not in names:
            res.append(run([rel(MUSIC / PERFORM_TEST)], f"test {Path(PERFORM_TEST).stem}"))
        if not names:
            return finish(res)
    if "engine" in names:
        names.remove("engine")
        res += [run([rel(MUSIC / t)], f"test {Path(t).stem}") for t in ENGINE_TESTS]
        if not names:
            return finish(res)
    return finish(res + [run_test(f) for f in instrument_folders(names)])


def cmd_instruments(a) -> dict:
    """Every instrument in one line each; with ids, those instruments in full: the key map of a drum kit, the
    params, sounds, tunings or registrations an instrument documents in its describe()."""
    from core.registry import available, create
    rows = []
    unknown = [i for i in a.ids if i not in available()]
    if unknown:
        say(f"no such instrument: {', '.join(unknown)} (python music/vo.py instruments lists them)")
        return {"ok": False, "instruments": [], "unknown": unknown}
    for iid, folder in sorted(available().items()):
        if a.ids and iid not in a.ids:
            continue
        try:
            d = create(iid).describe()
            d["folder"] = folder
            rows.append(d)
        except Exception as e:  # noqa: BLE001  (a broken instrument must not hide the others)
            rows.append({"id": iid, "folder": folder, "error": f"{type(e).__name__}: {e}"})
    for d in rows:
        if "error" in d:
            say(f"{d['id']:<16} {d['folder']:<12} ERROR {d['error']}")
            continue
        arts = ", ".join(f"{k} {v[0]}-{v[1]}" for k, v in d["ranges"].items())
        say(f"{d['id']:<16} {d['family']:<11} poly {d['max_polyphony']:<3} {arts}")
        if not a.ids:
            continue
        say(f"  {d['name']} (music/instruments/{d['folder']}/README.md); tail {d['tail']} s")
        for key, row in d.get("keymap", {}).items():
            row = row if isinstance(row, dict) else {"name": row}
            say(f"  key {key:>3}  {row.get('name', '')}" + (f"  [{', '.join(row['articulations'])}]"
                                                          if row.get("articulations") else ""))
        for k, v in d.items():
            if k not in ("id", "name", "family", "ranges", "max_polyphony", "tail", "unpitched", "folder", "keymap"):
                say(f"  {k}: {json.dumps(v, ensure_ascii=False)}")
    return {"ok": all("error" not in d for d in rows), "instruments": rows}


def cmd_measure(a) -> dict:
    import numpy as np
    import soundfile as sf
    from core.analysis import lufs_integrated, spectral_centroid, true_peak_db
    rows = []
    for f in a.files:
        x, sr = sf.read(f, dtype="float64", always_2d=True)
        if x.shape[1] == 1:
            x = np.repeat(x, 2, axis=1)
        pk = float(np.max(np.abs(x))) if len(x) else 0.0
        rows.append({"file": f, "seconds": round(len(x) / sr, 3), "sr": sr,
                     "lufs_integrated": round(float(lufs_integrated(x)), 2),
                     "true_peak_dbtp": round(float(true_peak_db(x)), 2),
                     "sample_peak_dbfs": round(20 * np.log10(max(pk, 1e-12)), 2),
                     "centroid_hz": round(float(spectral_centroid(x)), 1)})
    for r in rows:
        say(f"{r['file']}: {r['seconds']} s, {r['lufs_integrated']} LUFS, TP {r['true_peak_dbtp']} dBTP, "
            f"peak {r['sample_peak_dbfs']} dBFS, centroid {r['centroid_hz']} Hz")
    return {"ok": True, "files": rows}


# ---------------------------------------------------------------------------------------------- serve
def cmd_serve() -> int:
    """JSON-RPC 2.0 over stdio, one JSON object per line: the desktop app's engine sidecar.

    -> {"jsonrpc": "2.0", "id": 1, "method": "run", "params": {"args": ["build", "lemon-street", "--app"]}}
    <- {"jsonrpc": "2.0", "method": "progress", "params": {"id": 1, "line": ">>> render events: ..."}}   (many)
    <- {"jsonrpc": "2.0", "id": 1, "result": {...}}       the command's --json result (its "ok" says if it worked)
    -> {"jsonrpc": "2.0", "id": 2, "method": "cancel", "params": {"id": 1}}   kills that job's process tree
    <- {"jsonrpc": "2.0", "id": 1, "error": {"code": -32800, "message": "cancelled"}}
    -> {"jsonrpc": "2.0", "id": 3, "method": "ping"}      <- {"jsonrpc": "2.0", "id": 3, "result": "pong"}
    Every job runs `vo --json <args>` in its own process, so jobs run in parallel and a crash or a cancel never
    takes the server down. EOF on stdin ends the server (and cancels running jobs)."""
    import threading
    lock = threading.Lock()
    jobs: dict = {}

    def send(obj: dict) -> None:
        with lock:
            sys.stdout.write(json.dumps(obj) + "\n")
            sys.stdout.flush()

    def kill_tree(pid: int) -> None:
        try:
            import psutil
            parent = psutil.Process(pid)
            for c in parent.children(recursive=True):
                c.kill()
            parent.kill()
        except Exception:  # noqa: BLE001  (already gone)
            pass

    def run_job(rid, args: list[str]) -> None:
        # stdin=DEVNULL matters on Windows: creating a process duplicates the parent's standard handles, which blocks
        # while the main thread sits in a read on our stdin pipe (the request loop): the job would never start.
        # PYTHONUNBUFFERED: every step's output streams as progress at once (a pipe is block-buffered otherwise, and
        # a 40 s test would report everything at its end); the steps' own child processes inherit it.
        import os
        proc = subprocess.Popen([sys.executable, str(MUSIC / "vo.py"), "--json", *args], cwd=ROOT,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace", bufsize=1,
                                env={**os.environ, "PYTHONUNBUFFERED": "1"})
        jobs[rid] = {"proc": proc, "cancelled": False}

        def pump():
            for line in proc.stderr:
                send({"jsonrpc": "2.0", "method": "progress", "params": {"id": rid, "line": line.rstrip("\n")}})
        t = threading.Thread(target=pump, daemon=True)
        t.start()
        out = proc.stdout.read()
        proc.wait()
        t.join(timeout=2)
        job = jobs.pop(rid, {})
        if job.get("cancelled"):
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32800, "message": "cancelled"}})
            return
        try:
            send({"jsonrpc": "2.0", "id": rid, "result": json.loads(out)})
        except ValueError:
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": f"exit {proc.returncode}",
                                                         "data": out[-2000:]}})

    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        rid, method, params = req.get("id"), req.get("method"), req.get("params") or {}
        if method == "ping":
            send({"jsonrpc": "2.0", "id": rid, "result": "pong"})
        elif method == "run":
            args = params.get("args")
            if not isinstance(args, list) or not args or args[0] == "serve":
                send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "params.args: a vo command"}})
                continue
            threading.Thread(target=run_job, args=(rid, [str(x) for x in args]), daemon=True).start()
        elif method == "cancel":
            job = jobs.get(params.get("id"))
            if job:
                job["cancelled"] = True
                kill_tree(job["proc"].pid)
            send({"jsonrpc": "2.0", "id": rid, "result": {"cancelled": bool(job)}})
        else:
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"unknown method {method}"}})
    for job in list(jobs.values()):
        job["cancelled"] = True
        kill_tree(job["proc"].pid)
    return 0


# ---------------------------------------------------------------------------------------------- main
def main(argv=None) -> int:
    global JSON_MODE
    ap = argparse.ArgumentParser(prog="vo", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true", help="print a machine-readable result on stdout")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("pieces", help="list the pieces")
    n = sub.add_parser("new", help="a new piece folder that builds as it stands (an ensemble, or any parts)")
    n.add_argument("piece", nargs="?", help="the new piece's id (its folder name): lower-case, digits, hyphens")
    n.add_argument("--list", action="store_true", help="list the ensembles")
    n.add_argument("--ensemble", help="a preset: piano, string-quartet, jazz-trio, orchestra ... (--list)")
    n.add_argument("--parts", nargs="*", metavar="TRACK=INSTRUMENT", help="parts of your own (added to the ensemble)")
    n.add_argument("--title")
    n.add_argument("--about", help="one line: what the piece is for (README, score.py)")
    n.add_argument("--key", default="D minor", help="'D minor', 'Eb major' ... (default D minor)")
    n.add_argument("--bpm", type=float, help="quarter notes a minute (default 72; a band 104)")
    n.add_argument("--metre", default="4/4", help="4/4, 3/4, 6/8 ... (default 4/4)")
    lb = sub.add_parser("libraries", help="the sample libraries a piece or some instruments need")
    lb.add_argument("piece", nargs="?")
    lb.add_argument("--for", dest="for_ids", nargs="*", metavar="INSTRUMENT")
    lb.add_argument("--fetch", action="store_true", help="download what is missing (sizes: run without it first)")
    lb.add_argument("--map", action="store_true", help="every instrument with the libraries it needs")
    b = sub.add_parser("build", help="score -> check -> render -> mix (-> exports)")
    b.add_argument("piece")
    b.add_argument("--tests", action="store_true", help="run every instrument's test suite first")
    b.add_argument("--force", action="store_true", help="re-render every track, re-run the app mix")
    b.add_argument("--app", action="store_true", help="also export the visualizer's data")
    b.add_argument("--game", action="store_true", help="also export the game files")
    b.add_argument("--jobs", type=int, default=6)
    for name in ("score", "check", "mix"):
        sub.add_parser(name).add_argument("piece")
    r = sub.add_parser("render")
    r.add_argument("piece")
    r.add_argument("--only", nargs="*")
    r.add_argument("--force", action="store_true")
    r.add_argument("--jobs", type=int, default=6)
    e = sub.add_parser("export")
    e.add_argument("piece")
    e.add_argument("--app", action="store_true")
    e.add_argument("--game", action="store_true")
    e.add_argument("--force", action="store_true")
    i = sub.add_parser("instruments", help="describe every instrument, or some in full (key maps, params)")
    i.add_argument("ids", nargs="*")
    t = sub.add_parser("test", help="instrument test suites")
    t.add_argument("names", nargs="*")
    m = sub.add_parser("measure", help="loudness and peaks of audio files")
    m.add_argument("files", nargs="+")
    sub.add_parser("serve", help="JSON-RPC over stdio (the desktop app's engine sidecar)")

    a = ap.parse_args(argv)
    JSON_MODE = a.json
    if a.cmd == "serve":
        return cmd_serve()
    if a.cmd == "pieces":
        res = cmd_pieces(a)
    elif a.cmd == "new":
        res = cmd_new(a)
    elif a.cmd == "libraries":
        res = cmd_libraries(a)
    elif a.cmd == "build":
        res = cmd_build(a)
    elif a.cmd == "score":
        res = finish(step_score(load_piece(a.piece)))
    elif a.cmd == "check":
        res = finish(step_check(load_piece(a.piece)))
    elif a.cmd == "render":
        res = finish(step_render(load_piece(a.piece), a))
    elif a.cmd == "mix":
        res = finish(step_mix(load_piece(a.piece)))
    elif a.cmd == "export":
        if not (a.app or a.game):
            a.app = True
        res = finish(step_export(load_piece(a.piece), a.app, a.game, a.force))
    elif a.cmd == "instruments":
        res = cmd_instruments(a)
    elif a.cmd == "test":
        res = cmd_test(a)
    else:
        res = cmd_measure(a)
    if JSON_MODE:
        print(json.dumps(res, indent=1, default=str))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
