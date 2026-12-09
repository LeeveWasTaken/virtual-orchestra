"""Ogg Opus -> a raw packet stream + a binary index, for the app's streaming decoder (WebCodecs, plan phase P1).

    info = demux(Path("cellos.ogg"))          # packets, OpusHead, pre-skip, final granule (every page CRC checked)
    write_stream(info, "cellos.packets", "cellos.idx")

The packet file holds the Opus audio packets back to back (no Ogg framing, no header packets); the index holds one
little-endian u16 size per packet (an Opus packet is at most 1275 bytes), so offsets are a prefix sum. Every packet
must be 960 samples (20 ms frames, as the exporter encodes), so packet i starts at stream sample 960 * i and the
index needs no granules. The decoder is configured with the OpusHead whose pre-skip field is zeroed; the app drops
the pre-skip itself and trims the end at the final granule, and pre-rolls 50 packets (1 s) before a seek target.
Design and measurements: spike S1 (a WebCodecs prototype, measured in Chrome and WebView2), whose demuxer
this follows.
"""
from __future__ import annotations

import struct
from pathlib import Path

PACKET_SAMPLES = 960


def _crc_table() -> list[int]:
    t = []
    for i in range(256):
        r = i << 24
        for _ in range(8):
            r = ((r << 1) ^ 0x04C11DB7) if r & 0x80000000 else (r << 1)
        t.append(r & 0xFFFFFFFF)
    return t


_CRC = _crc_table()


def ogg_crc(page: bytes) -> int:
    c = 0
    for b in page:
        c = ((c << 8) & 0xFFFFFFFF) ^ _CRC[((c >> 24) & 0xFF) ^ b]
    return c


def read_pages(data: bytes):
    """(granule, [(segment bytes, packet ends here)]) per Ogg page, CRC-checked."""
    pos = 0
    while pos < len(data):
        if data[pos:pos + 4] != b"OggS":
            raise ValueError(f"no Ogg capture pattern at byte {pos}")
        version, _htype, granule, _serial, seq, crc, nseg = struct.unpack_from("<BBqIIIB", data, pos + 4)
        if version != 0:
            raise ValueError(f"Ogg version {version} at byte {pos}")
        lacing = data[pos + 27:pos + 27 + nseg]
        body = pos + 27 + nseg
        size = sum(lacing)
        page = bytearray(data[pos:body + size])
        page[22:26] = b"\0\0\0\0"
        if ogg_crc(bytes(page)) != crc:
            raise ValueError(f"CRC mismatch on page {seq} at byte {pos}")
        segs, p, acc = [], body, 0
        for lv in lacing:
            acc += lv
            if lv < 255:
                segs.append((data[p:p + acc], True))
                p += acc
                acc = 0
        if acc:                                   # the packet continues on the next page
            segs.append((data[p:p + acc], False))
        yield granule, segs
        pos = body + size


def toc_samples(pkt: bytes) -> int:
    """Samples at 48 kHz in one Opus packet, from its TOC byte (RFC 6716 section 3.1)."""
    toc = pkt[0]
    config = toc >> 3
    if config < 12:
        frame = (480, 960, 1920, 2880)[config % 4]
    elif config < 16:
        frame = (480, 960)[config % 2]
    else:
        frame = (120, 240, 480, 960)[config % 4]
    code = toc & 3
    n = 1 if code == 0 else 2 if code in (1, 2) else pkt[1] & 0x3F
    return frame * n


def demux(path: Path) -> dict:
    data = Path(path).read_bytes()
    packets: list[bytes] = []
    pages: list[tuple[int, int]] = []             # (packets completed so far, page granule)
    partial = b""
    for granule, segs in read_pages(data):
        for seg, ends in segs:
            partial += seg
            if ends:
                packets.append(partial)
                partial = b""
        if granule != -1:
            pages.append((len(packets), granule))
    if partial:
        raise ValueError("the stream ends inside a packet")
    head, tags, audio = packets[0], packets[1], packets[2:]
    if head[:8] != b"OpusHead" or tags[:8] != b"OpusTags":
        raise ValueError("not an Ogg Opus stream")
    _version, channels, pre_skip, _rate, gain, _family = struct.unpack_from("<BBHIhB", head, 8)
    sizes = [len(p) for p in audio]
    samples = {toc_samples(p) for p in audio}
    final = pages[-1][1]
    ends = []
    g = 0
    for p in audio:
        g += toc_samples(p)
        ends.append(g)
    for done, gr in pages[:-1]:                   # every page granule = the end of its last completed packet
        k = done - 2
        if k > 0 and ends[k - 1] != gr:
            raise ValueError(f"page granule {gr} != TOC-derived {ends[k - 1]} after {k} packets")
    if not (ends[-1] - toc_samples(audio[-1]) < final <= ends[-1]):
        raise ValueError(f"final granule {final} outside the last packet")
    return {"head": head, "audio": audio, "channels": channels, "pre_skip": pre_skip, "output_gain": gain,
            "final": final, "sizes": sizes, "packet_samples": sorted(samples), "max_packet": max(sizes)}


def write_stream(info: dict, packets_path: Path, index_path: Path) -> None:
    if info["packet_samples"] != [PACKET_SAMPLES]:
        raise ValueError(f"packets of {info['packet_samples']} samples; the stream format needs {PACKET_SAMPLES} each")
    if info["max_packet"] > 0xFFFF:
        raise ValueError("a packet does not fit a u16 size")
    Path(packets_path).write_bytes(b"".join(info["audio"]))
    Path(index_path).write_bytes(struct.pack(f"<{len(info['sizes'])}H", *info["sizes"]))


def read_index(index_path: Path) -> list[int]:
    data = Path(index_path).read_bytes()
    return list(struct.unpack(f"<{len(data) // 2}H", data))
