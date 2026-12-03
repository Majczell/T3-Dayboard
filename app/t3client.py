"""The theme and the appearance chosen in the T3 Code desktop app, read from the app's own storage.

T3 Code keeps the choice of a built-in theme and of light, dark or system appearance in the browser storage of its
window (the keys `t3code:theme` and `t3code:theme-appearance-mode`), which no T3 tool reports. That storage is a
LevelDB folder; this reads those keys from it without any library, and
returns None whenever the folder or its format is not what it expects, so the dashboard then keeps its own setting.
Nothing here writes.
"""

from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

KEYS = {"theme": b"\x00\x01t3code:theme", "appearance": b"\x00\x01t3code:theme-appearance-mode"}
Version = Tuple[int, Optional[bytes]]  # (sequence, value or None when deleted)


def which(key: bytes) -> Optional[str]:
    return next((name for name, suffix in KEYS.items() if key.endswith(suffix)), None)


TABLE_MAGIC = b"\x57\xfb\x80\x8b\x24\x75\x47\xdb"


def storage_dirs() -> List[Path]:
    override = os.environ.get("T3_DAYBOARD_T3_STORAGE")
    if override:
        return [Path(override)]
    base = Path.home() / "Library/Application Support"
    found = [p / "Local Storage/leveldb" for p in base.glob("t3code*")]
    return sorted((p for p in found if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)


def varint(data: bytes, pos: int) -> Tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, pos
        shift += 7


def unsnappy(data: bytes) -> bytes:
    _, pos = varint(data, 0)
    out = bytearray()
    while pos < len(data):
        tag = data[pos]
        pos += 1
        kind = tag & 3
        if kind == 0:
            length = tag >> 2
            if length >= 60:
                extra = length - 59
                length = int.from_bytes(data[pos:pos + extra], "little")
                pos += extra
            length += 1
            out += data[pos:pos + length]
            pos += length
            continue
        if kind == 1:
            length = ((tag >> 2) & 7) + 4
            offset = ((tag >> 5) << 8) | data[pos]
            pos += 1
        elif kind == 2:
            length = (tag >> 2) + 1
            offset = int.from_bytes(data[pos:pos + 2], "little")
            pos += 2
        else:
            length = (tag >> 2) + 1
            offset = int.from_bytes(data[pos:pos + 4], "little")
            pos += 4
        if offset == 0 or offset > len(out):
            raise ValueError("bad snappy data")
        for _ in range(length):  # a copy may overlap what it writes
            out.append(out[-offset])
    return bytes(out)


def block(data: bytes, offset: int, size: int) -> bytes:
    raw, kind = data[offset:offset + size], data[offset + size]
    if kind == 0:
        return raw
    if kind == 1:
        return unsnappy(raw)
    raise ValueError("unknown block compression")


def entries(content: bytes) -> Iterator[Tuple[bytes, bytes]]:
    restarts = struct.unpack("<I", content[-4:])[0]
    end = len(content) - 4 - 4 * restarts
    pos, key = 0, b""
    while pos < end:
        shared, pos = varint(content, pos)
        fresh, pos = varint(content, pos)
        size, pos = varint(content, pos)
        key = key[:shared] + content[pos:pos + fresh]
        pos += fresh
        yield key, content[pos:pos + size]
        pos += size


def from_table(path: Path) -> Iterator[Tuple[str, Version]]:
    """Every version of the wanted keys in one table file."""
    data = path.read_bytes()
    if len(data) < 48 or data[-8:] != TABLE_MAGIC:
        return
    footer = data[-48:]
    _, pos = varint(footer, 0)
    _, pos = varint(footer, pos)
    index_offset, pos = varint(footer, pos)
    index_size, pos = varint(footer, pos)
    for _, handle in entries(block(data, index_offset, index_size)):
        offset, at = varint(handle, 0)
        size, _ = varint(handle, at)
        for key, value in entries(block(data, offset, size)):
            name = which(key[:-8]) if len(key) > 8 else None
            if name:
                tag = struct.unpack("<Q", key[-8:])[0]
                yield name, (tag >> 8, value if tag & 0xFF == 1 else None)


def from_log(path: Path) -> Iterator[Tuple[str, Version]]:
    """Every version of the wanted keys in one write-ahead log. The app may be appending to it, so a record cut
    short at the end is left for the next read."""
    data = path.read_bytes()
    pos, record, batches = 0, b"", []
    while pos + 7 <= len(data):
        left = 32768 - pos % 32768
        if left < 7:
            pos += left
            continue
        length, kind = struct.unpack("<HB", data[pos + 4:pos + 7])
        if pos + 7 + length > len(data):
            break
        chunk = data[pos + 7:pos + 7 + length]
        pos += 7 + length
        if kind == 1:
            batches.append(chunk)
        elif kind == 2:
            record = chunk
        elif kind == 3:
            record += chunk
        elif kind == 4:
            batches.append(record + chunk)
        else:
            break
    for batch in batches:
        if len(batch) < 12:
            continue
        sequence, count = struct.unpack("<QI", batch[:12])
        at = 12
        for i in range(count):
            if at >= len(batch):
                break
            kind = batch[at]
            size, at = varint(batch, at + 1)
            key = batch[at:at + size]
            at += size
            value = None
            if kind == 1:
                size, at = varint(batch, at)
                value = batch[at:at + size]
                at += size
            if at > len(batch):
                break
            name = which(key)
            if name:
                yield name, (sequence + i, value)


# A table file never changes once written, so what it holds for the keys is read once.
_tables: Dict[Tuple[str, int], List[Tuple[str, Version]]] = {}


def versions(path: Path) -> List[Tuple[str, Version]]:
    if path.suffix == ".log":
        return list(from_log(path))
    if path.suffix != ".ldb":
        return []
    known = (str(path), path.stat().st_size)
    if known not in _tables:
        _tables[known] = list(from_table(path))
    return _tables[known]


def choices() -> Dict[str, str]:
    """What the T3 Code app stores: "theme" (a theme id) and "appearance" ("system", "light" or "dark"), each only
    when it is set and readable."""
    for folder in storage_dirs():
        newest: Dict[str, Version] = {}
        try:
            paths = list(folder.iterdir())
        except OSError:
            continue
        for path in paths:
            try:  # one unreadable file (removed meanwhile, or damaged) does not hide what the others hold
                found = versions(path)
            except (OSError, ValueError, IndexError, struct.error):
                continue
            for name, version in found:
                if version[0] > newest.get(name, (-1, None))[0]:
                    newest[name] = version
        out = {}
        for name, (_, value) in newest.items():
            if value:
                # Chromium marks the text's encoding in the first byte: 0 is UTF-16, 1 is Latin-1.
                text = value[1:].decode("utf-16-le" if value[0] == 0 else "latin-1", "replace").strip()
                if text:
                    out[name] = text
        return out
    return {}
