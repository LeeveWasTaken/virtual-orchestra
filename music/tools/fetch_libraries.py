"""Get the sample libraries the orchestra uses (music/libraries.json): each one from its author, pinned.

    python music/tools/fetch_libraries.py                     # get what is missing into music/vendor/
    python music/tools/fetch_libraries.py --check             # only report what is found where
    python music/tools/fetch_libraries.py --only meatbass weresax
    python music/tools/fetch_libraries.py --dest D:/samples   # put them there and note the paths in
                                                              # music/libraries.local.json (git-ignored)
    python music/tools/fetch_libraries.py --pin               # write the size and sha256 of what was downloaded
                                                              # into the manifest (the first fetch of an entry)
    python music/tools/fetch_libraries.py --check --piece lemon-street   # only what one piece's instruments need
    python music/tools/fetch_libraries.py --for piano_concert cello_solo # ... or some instruments (and get it)

What an instrument needs is read from its folder: every library whose name its code or data names (so at most
what the whole folder uses; `--map` prints it). `--piece` reads the instruments from the piece's events files
(run its score step first). With `--piece` or `--for`, `--check` exits 1 when any library they need is missing,
and the summary gives the size of what is missing, so a download can be agreed before it starts.

Two kinds of entry:
  repo + commit   a git repository, fetched at the pinned commit only (shallow; a full clone if the server refuses);
  url             one archive (.zip, .7z, .tar.gz), downloaded with curl (it resumes a broken download), checked
                  against the manifest's `bytes` and `sha256` when they are set, and unpacked into a folder of its
                  own. The archive is deleted once it is unpacked. Nothing in an archive is ever executed, and a
                  member that would land outside its folder stops the unpacking.
`--check` exits 1 only when a library marked `required` is missing: the others are needed only by the instruments
built from them, which say so themselves when it is not there.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from urllib.parse import unquote, urlparse

MUSIC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(MUSIC))
MANIFEST = MUSIC / "libraries.json"
LOCAL = MUSIC / "libraries.local.json"


def say(*a) -> None:
    print(*a, flush=True)


def manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def library_names(man: dict | None = None) -> list[str]:
    return [k for k in (man or manifest()) if not k.startswith("_")]


def size_gb(info: dict) -> float:
    """What a library costs to download, in GB (the manifest's `bytes`, or its `size_gb` for a git repository)."""
    return round(info["bytes"] / 1e9, 2) if info.get("bytes") else float(info.get("size_gb", 0.0))


def folder_libraries(folder: str, names: list[str] | None = None) -> list[str]:
    """The libraries an instrument folder names in its code or data (its tests and auditions left out)."""
    names = names or library_names()
    pats = {n: re.compile(r"[\"']%s[\"']" % re.escape(n)) for n in names}
    found = set()
    for p in sorted((MUSIC / "instruments" / folder).rglob("*")):
        if (not p.is_file() or p.suffix not in (".py", ".json") or "audition" in p.parts
                or p.name.startswith("test_") or p.name == "test_results.json"):
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        found |= {n for n, pat in pats.items() if n not in found and pat.search(text)}
    return sorted(found)


def library_map() -> dict[str, dict]:
    """instrument id -> {"folder", "libraries"} for every instrument."""
    from core.registry import available
    names = library_names()
    per_folder: dict[str, list[str]] = {}
    out = {}
    for iid, folder in sorted(available().items()):
        if folder not in per_folder:
            per_folder[folder] = folder_libraries(folder, names)
        out[iid] = {"folder": folder, "libraries": per_folder[folder]}
    return out


def libraries_for(instruments) -> list[str]:
    """The libraries some instruments need (raises KeyError on an unknown instrument id)."""
    m = library_map()
    unknown = sorted(set(instruments) - set(m))
    if unknown:
        raise KeyError(f"no such instrument: {', '.join(unknown)} (python music/vo.py instruments lists them)")
    return sorted({lib for i in instruments for lib in m[i]["libraries"]})


def piece_instruments(piece_id: str) -> list[str]:
    """Every instrument a piece's events files name (its render steps' events; run the score step first)."""
    from core.events import load_events
    from vo import load_piece, render_jobs
    jobs = render_jobs(load_piece(piece_id))
    missing = [ev for ev, _, _, _ in jobs if not ev.exists()]
    if not jobs or missing:
        raise SystemExit(f"{piece_id}: no events yet ({', '.join(p.name for p in missing) or 'no render step'}): "
                         f"run `python music/vo.py score {piece_id}` first")
    return sorted({e.instrument for ev, _, _, _ in jobs for e in load_events(ev)[0]})


def fetch_repo(name: str, info: dict, target: Path) -> None:
    """Only the pinned commit (a shallow fetch: no history to download); a full clone if the server refuses."""
    say(f"{name}: fetching {info['repo']} at {info['commit'][:12]} -> {target} (about {size_gb(info)} GB)")
    target.mkdir(parents=True)
    git = ["git", "-C", str(target)]
    subprocess.run(git + ["init", "-q"], check=True)
    subprocess.run(git + ["remote", "add", "origin", info["repo"]], check=True)
    if subprocess.run(git + ["fetch", "--depth", "1", "origin", info["commit"]]).returncode == 0:
        subprocess.run(git + ["checkout", "-q", "FETCH_HEAD"], check=True)
        return
    say(f"{name}: the server refused a shallow fetch of the commit; cloning in full")
    shutil.rmtree(target)
    subprocess.run(["git", "clone", info["repo"], str(target)], check=True)
    subprocess.run(["git", "-C", str(target), "checkout", info["commit"]], check=True)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def inside(folder: Path, member: str) -> Path:
    target = (folder / member).resolve()
    if folder.resolve() not in (target, *target.parents):
        raise ValueError(f"archive member leaves its folder: {member!r}")
    return target


def unpack(archive: Path, folder: Path) -> int:
    """Unpack into `folder` (new and empty). Returns the number of files."""
    folder.mkdir(parents=True, exist_ok=False)
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                inside(folder, info.filename)
            z.extractall(folder)
    elif name.endswith((".tar.gz", ".tgz", ".tar.xz", ".tar.bz2")):
        with tarfile.open(archive) as t:
            t.extractall(folder, filter="data")           # refuses links and paths that leave the folder
    elif name.endswith(".7z"):
        # bsdtar (libarchive) reads 7z and refuses paths that leave the folder; Windows ships it as tar.exe
        tar = shutil.which("bsdtar") or r"C:\Windows\System32\tar.exe"
        listing = subprocess.run([tar, "-tf", str(archive)], capture_output=True, text=True, check=True).stdout
        for member in listing.splitlines():
            inside(folder, member)
        subprocess.run([tar, "-xf", str(archive), "-C", str(folder)], check=True)
    else:
        raise ValueError(f"do not know how to unpack {archive.name}")
    return sum(1 for p in folder.rglob("*") if p.is_file())


def fetch_archive(name: str, info: dict, dest: Path) -> dict:
    url = info["url"]
    file_name = unquote(Path(urlparse(url).path).name)
    work = dest / "_archives" / name
    work.mkdir(parents=True, exist_ok=True)
    archive = work / file_name
    say(f"{name}: downloading {url}")
    subprocess.run(["curl", "-L", "--fail", "--retry", "5", "--retry-delay", "5", "-C", "-", "-sS", "-o", str(archive), url],
                   check=True)
    size, digest = archive.stat().st_size, sha256_of(archive)
    if info.get("bytes") and size != info["bytes"]:
        raise SystemExit(f"{name}: {size} bytes, the manifest says {info['bytes']}")
    if info.get("sha256") and digest != info["sha256"]:
        raise SystemExit(f"{name}: sha256 {digest}, the manifest says {info['sha256']}")
    target = dest / name
    if target.exists():
        raise SystemExit(f"{name}: {target} is already there and is not registered: look at it before removing it")
    files = unpack(archive, target)
    archive.unlink()
    try:
        work.rmdir()
        work.parent.rmdir()
    except OSError:
        pass
    say(f"{name}: {size / 2 ** 20:.1f} MiB, sha256 {digest[:16]}..., {files} files in {target}")
    return {"bytes": size, "sha256": digest, "files": files, "path": target}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only report what is found where (and what is missing)")
    ap.add_argument("--only", nargs="*", metavar="LIBRARY", help="these libraries (names in music/libraries.json)")
    ap.add_argument("--for", dest="for_ids", nargs="*", metavar="INSTRUMENT", help="what these instruments need")
    ap.add_argument("--piece", help="what a piece's instruments need (from its events: run its score step first)")
    ap.add_argument("--map", action="store_true", help="print every instrument with the libraries it needs")
    ap.add_argument("--dest", help="folder for what is downloaded (default music/vendor)")
    ap.add_argument("--pin", action="store_true", help="write bytes and sha256 of new downloads into the manifest")
    ap.add_argument("--json", action="store_true", help="print a machine-readable summary on stdout")
    a = ap.parse_args(argv)
    global say
    if a.json:                                       # the summary owns stdout; everything else goes to stderr
        def say(*x) -> None:
            print(*x, file=sys.stderr, flush=True)
    man = manifest()
    if a.map:
        m = library_map()
        for iid, row in m.items():
            gb = sum(size_gb(man[n]) for n in row["libraries"])
            say(f"{iid:<20} {row['folder']:<17} {gb:6.2f} GB  {', '.join(row['libraries']) or '(our own synthesis)'}")
        if a.json:
            print(json.dumps({"ok": True, "instruments": m}, indent=1))
        return 0
    from core.paths import library
    want: list[str] | None = None                    # None: every library, `required` ones must be there
    if a.piece or a.for_ids is not None:
        ids = list(a.for_ids or []) + (piece_instruments(a.piece) if a.piece else [])
        try:
            want = libraries_for(ids)
        except KeyError as e:
            say(str(e.args[0]))
            return 2
        say(f"{len(set(ids))} instrument(s) need {len(want)} librar{'y' if len(want) == 1 else 'ies'}: "
            f"{', '.join(want) or 'none (our own synthesis)'}")
    if a.only:
        want = [n for n in (want if want is not None else library_names(man)) if n in a.only]
    dest = Path(a.dest) if a.dest else MUSIC / "vendor"
    local = json.loads(LOCAL.read_text(encoding="utf-8")) if LOCAL.exists() else {}
    found, missing, got = {}, [], []
    for name, info in man.items():
        if name.startswith("_") or (want is not None and name not in want):
            continue
        try:
            p = library(name)
            if "commit" in info:
                head = subprocess.run(["git", "-C", str(p), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
                pin = "pinned commit" if head == info["commit"] else f"WARNING: at {head or '?'} (pinned {info['commit']})"
            else:
                pin = "archive " + (info["sha256"][:12] + "..." if info.get("sha256") else "not pinned yet")
            say(f"{name}: {p} ({pin})")
            found[name] = str(p)
            continue
        except FileNotFoundError:
            pass
        needed = want is not None or bool(info.get("required"))
        missing.append({"name": name, "gb": size_gb(info), "licence": info.get("license"), "needed": needed})
    if a.check or not missing:
        for m in missing:
            say(f"{m['name']}: MISSING ({m['gb']} GB, {m['licence']})"
                + ("" if m["needed"] else " (optional: only its instruments need it)"))
    else:
        total = sum(m["gb"] for m in missing)
        say(f"getting {len(missing)} librar{'y' if len(missing) == 1 else 'ies'}, about {total:.1f} GB: "
            + ", ".join(m["name"] for m in missing))
        dest.mkdir(parents=True, exist_ok=True)
        for m in missing:
            name, info = m["name"], man[m["name"]]
            if "repo" in info:
                target = dest / name
                fetch_repo(name, info, target)
            else:
                res = fetch_archive(name, info, dest)
                target = res["path"]
                if a.pin and not (info.get("bytes") and info.get("sha256")):
                    info["bytes"], info["sha256"] = res["bytes"], res["sha256"]
                    MANIFEST.write_text(json.dumps(man, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                        newline="\n")
            if a.dest:                               # not the default place: tell this checkout where it is
                local[name] = target.resolve().as_posix()
                LOCAL.write_text(json.dumps(local, indent=1) + "\n", encoding="utf-8", newline="\n")
                library.cache_clear()
            got.append(name)
            found[name] = str(target)
        missing = []
    bad = [m for m in missing if m["needed"]]
    if missing:
        how = (f"python music/vo.py libraries {a.piece} --fetch" if a.piece else
               f"python music/vo.py libraries --for {' '.join(a.for_ids)} --fetch" if a.for_ids else
               "python music/tools/fetch_libraries.py")
        say(f"missing: {', '.join(m['name'] for m in missing)} (about {sum(m['gb'] for m in missing):.1f} GB); "
            f"get {'them' if len(missing) > 1 else 'it'} with `{how}`")
    if a.json:
        print(json.dumps({"ok": not bad, "needed": want, "found": found, "missing": missing, "fetched": got,
                          "missing_gb": round(sum(m["gb"] for m in missing), 2)}, indent=1))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
