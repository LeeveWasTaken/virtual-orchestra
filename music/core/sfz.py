"""Minimal SFZ parser for the VSCO 2 CE instruments (and any simple SFZ).

Understands headers <control> <global> <master> <group> <region>, the opcodes these libraries use
(sample, default_path, lokey/hikey/key, pitch_keycenter, lovel/hivel, volume, tune, transpose, offset,
seq_length/seq_position, trigger, sw_* keyswitch ranges, ampeg_*), note names in key opcodes, `//` comments,
and values with spaces (sample paths). Unknown opcodes are kept in `Region.opcodes`.

    regions = parse_sfz(lib_file('vsco2ce', 'ViolinEnsSusVib.sfz'))
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .theory import name_to_midi


@dataclass
class Region:
    sample: Path
    lokey: int = 0
    hikey: int = 127
    root: int = 60                 # pitch_keycenter
    lovel: int = 0
    hivel: int = 127
    volume_db: float = 0.0
    tune_cents: float = 0.0
    transpose: int = 0
    offset: int = 0                # in samples of the ORIGINAL file rate
    seq_length: int = 1
    seq_position: int = 1
    trigger: str = "attack"
    sw_last: int | None = None     # keyswitch that selects this region (if any)
    opcodes: dict = field(default_factory=dict)

    @property
    def root_pitch(self) -> float:
        """The pitch (MIDI, fractional) this sample sounds when played back unshifted, per the SFZ."""
        return self.root - self.transpose - self.tune_cents / 100.0


def _key(v: str) -> int:
    v = v.strip()
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    return name_to_midi(v.replace("♯", "#"))


def parse_sfz(path: str | Path, base_dir: str | Path | None = None) -> list[Region]:
    path = Path(path)
    base = Path(base_dir) if base_dir else path.parent
    text = path.read_text(encoding="utf-8", errors="replace")
    text = re.sub(r"//[^\n]*", "", text)
    tokens = re.split(r"(<[a-z_]+>)", text)
    control: dict = {}
    glob: dict = {}
    master: dict = {}
    group: dict = {}
    regions: list[Region] = []
    current = None
    def parse_ops(s: str) -> dict:
        ops = {}
        # opcode=value where value runs until the next ' name=' or end of line
        for line in s.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = re.split(r"\s+(?=[A-Za-z0-9_]+=)", line)
            for p in parts:
                if "=" in p:
                    k, v = p.split("=", 1)
                    ops[k.strip()] = v.strip()
        return ops
    for tok in tokens:
        if tok.startswith("<") and tok.endswith(">"):
            current = tok[1:-1]
            if current == "group":
                group = {}
            elif current == "master":
                master = {}; group = {}
            elif current == "global":
                glob = {}; master = {}; group = {}
            continue
        if current is None:
            continue
        ops = parse_ops(tok)
        if current == "control":
            control.update(ops)
        elif current == "global":
            glob.update(ops)
        elif current == "master":
            master.update(ops)
        elif current == "group":
            group.update(ops)
        elif current == "region":
            merged = {**glob, **master, **group, **ops}
            if "sample" not in merged:
                continue
            dp = control.get("default_path", "").replace("\\", "/")
            sp = merged["sample"].replace("\\", "/")
            r = Region(sample=(base / dp / sp))
            if "key" in merged:
                k = _key(merged["key"]); r.lokey = r.hikey = r.root = k
            if "lokey" in merged: r.lokey = _key(merged["lokey"])
            if "hikey" in merged: r.hikey = _key(merged["hikey"])
            if "pitch_keycenter" in merged: r.root = _key(merged["pitch_keycenter"])
            elif "key" not in merged: r.root = r.lokey
            r.lovel = int(merged.get("lovel", 0)); r.hivel = int(merged.get("hivel", 127))
            r.volume_db = float(merged.get("volume", 0.0))
            r.tune_cents = float(merged.get("tune", 0.0))
            r.transpose = int(merged.get("transpose", 0))
            r.offset = int(float(merged.get("offset", 0)))
            r.seq_length = int(merged.get("seq_length", 1)); r.seq_position = int(merged.get("seq_position", 1))
            r.trigger = merged.get("trigger", "attack")
            if "sw_last" in merged:
                r.sw_last = _key(merged["sw_last"])
            r.opcodes = merged
            regions.append(r)
            # a region header resets nothing else; consecutive <region>s inherit the same group
    return regions


def check_regions(regions: list[Region]) -> list[str]:
    """Problems: missing files."""
    return [f"missing sample {r.sample}" for r in regions if not r.sample.exists()]
