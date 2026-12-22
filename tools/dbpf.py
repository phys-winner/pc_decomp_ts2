"""Read and write The Sims 2 DBPF packages (version 1.1, index 7.1/7.2) and
their QFS (RefPack) compression, for overlaying UI resources without
touching the original game files.

    python tools/dbpf.py list PACKAGE [--type 0x00000000]
    python tools/dbpf.py grep PACKAGE TEXT          resources whose (decompressed) bytes contain TEXT
    python tools/dbpf.py get PACKAGE TYPE GROUP INSTANCE [RESOURCE] OUT

The game decides per resource whether a stored blob is QFS-compressed. The rule
was read from the executable (SimsPS.exe sub_75B790 / sub_75B8A0 / sub_762540 /
sub_75F0D0, resource entry {offset, stored size from the index, flag|size from the
compression directory}; sub_75D160 loads the directory, sub_7630B0 stores its sizes):

    compressed  <=>  the directory (type E86B1EEF) lists the key
                     AND its uncompressed size  >  the stored size of the index entry

Everything else is handed to the caller exactly as stored, even a valid QFS stream.
A compressed blob must also pass the QFS header check (0x10FB / 0x11FB, sub_DE495C)
and decode to the directory size (sub_75B580). `Package.read` models this rule;
the writers below never emit a compressed blob the rule would not decode.
"""
import struct
import sys
from pathlib import Path

DIR_TYPE = 0xE86B1EEF   # the compressed-resource directory


def qfs_decompress(data):
    """QFS/RefPack: 9-byte header (size:u32 le, 0x10FB, 24-bit be size) then
    the command stream."""
    if len(data) < 9 or data[4:6] != b"\x10\xfb":
        raise ValueError("not QFS")
    try:
        return _qfs_decode(data)
    except IndexError:
        raise ValueError("QFS stream is truncated or copies from before its start") from None


def _qfs_decode(data):
    size = (data[6] << 16) | (data[7] << 8) | data[8]
    out = bytearray()
    i = 9
    while i < len(data):
        c0 = data[i]
        if c0 < 0x80:
            c1 = data[i + 1]
            plain = c0 & 3
            count = ((c0 & 0x1C) >> 2) + 3
            offset = ((c0 & 0x60) << 3) + c1 + 1
            i += 2
        elif c0 < 0xC0:
            c1, c2 = data[i + 1], data[i + 2]
            plain = (c1 & 0xC0) >> 6
            count = (c0 & 0x3F) + 4
            offset = ((c1 & 0x3F) << 8) + c2 + 1
            i += 3
        elif c0 < 0xE0:
            c1, c2, c3 = data[i + 1], data[i + 2], data[i + 3]
            plain = c0 & 3
            count = ((c0 & 0x0C) << 6) + c3 + 5
            offset = ((c0 & 0x10) << 12) + (c1 << 8) + c2 + 1
            i += 4
        elif c0 < 0xFC:
            plain = ((c0 & 0x1F) << 2) + 4
            count = 0
            offset = 0
            i += 1
        else:
            plain = c0 & 3
            count = 0
            offset = 0
            i += 1
        out += data[i:i + plain]
        i += plain
        if count and offset > len(out):
            raise ValueError("QFS back-reference before the start of the output")
        for _ in range(count):
            out.append(out[-offset])
        if c0 >= 0xFC:
            break
    if len(out) != size:
        raise ValueError(f"QFS size {len(out)} != {size}")
    return bytes(out)


def qfs_compress(data, *, chain=48):
    """A real QFS/RefPack compressor (greedy longest match over hash chains).

    Output is the 9-byte header (stream size u32 le, 0x10FB, 24-bit be size) plus
    commands; it always decodes with qfs_decompress. The caller decides whether the
    result is worth storing (see `smaller_qfs`)."""
    n = len(data)
    if n >= 1 << 24:
        raise ValueError("QFS holds at most 16 MiB")
    out = bytearray(struct.pack("<I", 0) + b"\x10\xfb" + bytes([(n >> 16) & 0xFF, (n >> 8) & 0xFF, n & 0xFF]))
    table = {}
    literals_from = 0

    def literal_run(end):
        """Emit literals [literals_from, end) as 4..112-byte runs; return the tail (0..3) left for the next command."""
        nonlocal literals_from
        pending = end - literals_from
        while pending >= 4:
            take = min(112, pending & ~3)
            out.append(0xE0 + (take - 4) // 4)
            out.extend(data[literals_from:literals_from + take])
            literals_from += take
            pending -= take
        return pending

    def insert(at):
        if at + 3 <= n:
            table.setdefault(data[at:at + 3], []).append(at)

    i = 0
    while i < n:
        best_len, best_off = 0, 0
        if i + 3 <= n:
            candidates = table.get(data[i:i + 3], ())
            for cand in reversed(candidates[-chain:]):
                offset = i - cand
                if offset > 131072:
                    break
                limit = min(1028, n - i)
                length = 3
                while length < limit and data[cand + length] == data[i + length]:
                    length += 1
                if length > best_len:
                    best_len, best_off = length, offset
                    if length == limit:
                        break
        # a command must be encodable: 3..10 bytes within 1024, 4..67 within 16384, 5..1028 within 131072
        if best_len >= 3:
            if best_len <= 10 and best_off <= 1024:
                kind = 1
            elif best_len >= 4 and best_off <= 16384:
                kind = 2
                best_len = min(best_len, 67)
            elif best_len >= 5:
                kind = 3
            else:
                best_len = 0
        if best_len < 3:
            insert(i)
            i += 1
            continue
        plain = literal_run(i)
        raw = data[literals_from:i]
        assert len(raw) == plain <= 3
        off = best_off - 1
        if kind == 1:
            out.append(((off >> 3) & 0x60) | ((best_len - 3) << 2) | plain)
            out.append(off & 0xFF)
        elif kind == 2:
            out.append(0x80 | (best_len - 4))
            out.append((plain << 6) | (off >> 8))
            out.append(off & 0xFF)
        else:
            out.append(0xC0 | ((off >> 16) << 4) | (((best_len - 5) >> 8) << 2) | plain)
            out.append((off >> 8) & 0xFF)
            out.append(off & 0xFF)
            out.append((best_len - 5) & 0xFF)
        out.extend(raw)
        for at in range(i, i + best_len):
            insert(at)
        i += best_len
        literals_from = i
    plain = literal_run(n)
    out.append(0xFC + plain)
    out.extend(data[literals_from:n])
    struct.pack_into("<I", out, 0, len(out))
    return bytes(out)


def smaller_qfs(data):
    """The QFS blob for `data` if the game would treat it as compressed (strictly smaller
    than the plain bytes, round trip exact), else None."""
    blob = qfs_compress(data)
    if len(blob) < len(data) and qfs_decompress(blob) == data:
        return blob
    return None


def qfs_compress_stored(data):
    """A valid QFS stream without back-references (literal runs only). It is always LARGER
    than `data`, so the game's size rule (see the module docstring) never decompresses
    it: do not store it in a package. Kept for tests that need a syntactically valid stream."""
    out = bytearray(struct.pack("<I", 0) + b"\x10\xfb" + bytes([(len(data) >> 16) & 0xFF, (len(data) >> 8) & 0xFF,
                                                              len(data) & 0xFF]))
    i = 0
    while len(data) - i >= 4:
        n = min(112, (len(data) - i) & ~3)
        out.append(0xE0 + (n - 4) // 4)
        out += data[i:i + n]
        i += n
    rest = len(data) - i
    out.append(0xFC + rest)
    out += data[i:]
    struct.pack_into("<I", out, 0, len(out))
    return bytes(out)


class Package:
    def __init__(self, path, data=None):
        self.path = Path(path)
        self.data = self.path.read_bytes() if data is None else data
        d = self.data
        if d[:4] != b"DBPF":
            raise ValueError(f"{path}: not DBPF")
        self.major, self.minor = struct.unpack_from("<II", d, 4)
        self.index_major, self.index_count, self.index_offset, self.index_size = struct.unpack_from("<IIII", d, 32)
        self.index_minor = struct.unpack_from("<I", d, 60)[0] if self.minor >= 1 else 0
        entry_size = self.index_size // self.index_count if self.index_count else 20
        if self.index_count and self.index_size % self.index_count:
            raise ValueError(f"{path}: index size {self.index_size} is not a multiple of {self.index_count} entries")
        self.entries = []
        for k in range(self.index_count):
            at = self.index_offset + k * entry_size
            if entry_size >= 24:
                t, g, i, r, off, size = struct.unpack_from("<IIIIII", d, at)
            else:
                t, g, i, off, size = struct.unpack_from("<IIIII", d, at)
                r = 0
            self.entries.append({"type": t, "group": g, "instance": i, "resource": r, "offset": off, "size": size})
        self.compressed = {}
        for e in self.entries:
            if e["type"] == DIR_TYPE:
                raw = d[e["offset"]:e["offset"] + e["size"]]
                step = 20 if entry_size >= 24 else 16
                for at in range(0, len(raw) - step + 1, step):
                    if step == 20:
                        t, g, i, r, usize = struct.unpack_from("<IIIII", raw, at)
                    else:
                        t, g, i, usize = struct.unpack_from("<IIII", raw, at)
                        r = 0
                    self.compressed[(t, g, i, r)] = usize

    @classmethod
    def from_bytes(cls, data, name="<memory>"):
        return cls(name, data)

    def key(self, e):
        return (e["type"], e["group"], e["instance"], e["resource"])

    def raw(self, e):
        return self.data[e["offset"]:e["offset"] + e["size"]]

    def is_compressed(self, e):
        """The game's rule: the directory lists the key and its uncompressed size exceeds the stored size."""
        usize = self.compressed.get(self.key(e))
        return usize is not None and usize > e["size"]

    def read(self, e):
        """The bytes the game hands to the resource's consumer (see the module docstring).

        Raises ValueError where the game would fail to decode a stream it believes is compressed."""
        raw = self.raw(e)
        if not self.is_compressed(e):
            return raw
        usize = self.compressed[self.key(e)]
        if len(raw) < 7 or raw[4:6] != b"\x10\xfb":
            raise ValueError(f"{self.key(e)}: listed as compressed ({e['size']} -> {usize}) but not a QFS stream")
        data = qfs_decompress(raw)
        if len(data) != usize:
            raise ValueError(f"{self.key(e)}: QFS stream decodes to {len(data)} bytes, directory says {usize}")
        return data

    def read_all(self):
        return {self.key(e): self.read(e) for e in self.entries if e["type"] != DIR_TYPE}


class Stored:
    """An original resource blob copied verbatim: the stored bytes and, when the compression
    directory listed the key, its uncompressed size (None otherwise)."""

    def __init__(self, raw, usize=None):
        self.raw = bytes(raw)
        self.usize = usize


def write_package(path, resources, index_minor=2):
    """Write a DBPF 1.1 package. resources: [((type, group, instance, resource), data, how)].

    how:
      False    store `data` plain, no directory entry (the game then hands it out as is)
      True     store a QFS blob with a directory entry only when qfs_compress makes it strictly
               smaller and the game's rule decodes it back exactly; otherwise store it plain
      Stored   `data` is ignored; the original blob is copied byte for byte (with its directory
               size), the way an unchanged resource must be written

    Resources read back through Package.read (the game's rule) must equal `data` (or the original
    decoded bytes for Stored) or ValueError is raised and no file is left behind. index_minor 1
    writes 20-byte index/16-byte directory entries without the resource field, 2 the 24/20-byte form."""
    if index_minor not in (1, 2):
        raise ValueError("index_minor must be 1 or 2")
    wide = index_minor == 2
    header = bytearray(96)
    body = bytearray()
    index = []
    directory = []
    expected = {}
    for (t, g, i, r), data, how in resources:
        if not wide and r:
            raise ValueError("index 7.1 has no resource field")
        if isinstance(how, Stored):
            blob, usize = how.raw, how.usize
            if usize is not None and usize > len(blob):
                expected[(t, g, i, r)] = qfs_decompress(blob) if blob[4:6] == b"\x10\xfb" else None
                if expected[(t, g, i, r)] is None or len(expected[(t, g, i, r)]) != usize:
                    raise ValueError(f"{(t, g, i, r)}: original compressed blob does not decode to {usize} bytes")
            else:
                expected[(t, g, i, r)] = blob
        else:
            blob, usize = data, None
            expected[(t, g, i, r)] = data
            if how:
                packed = smaller_qfs(data)
                if packed is not None:
                    blob, usize = packed, len(data)
        if usize is not None:
            directory.append(struct.pack("<IIIII" if wide else "<IIII", *((t, g, i, r, usize) if wide else (t, g, i, usize))))
        index.append((t, g, i, r, 96 + len(body), len(blob)))
        body += blob
    if len(expected) != len(index):
        raise ValueError("duplicate resource keys")
    if directory:
        blob = b"".join(directory)
        index.append((DIR_TYPE, 0xE86B1EEF, 0x286B1F03, 0, 96 + len(body), len(blob)))
        body += blob
    table = b"".join(struct.pack("<IIIIII" if wide else "<IIIII", *(e if wide else e[:3] + e[4:])) for e in index)
    header[0:4] = b"DBPF"
    struct.pack_into("<II", header, 4, 1, 1)
    struct.pack_into("<IIII", header, 32, 7, len(index), 96 + len(body), len(table))
    struct.pack_into("<I", header, 60, index_minor)
    image = bytes(header) + bytes(body) + table
    check = Package.from_bytes(image, path)
    if check.read_all() != expected:
        raise ValueError(f"{path}: package does not read back to the requested bytes under the game's rule")
    Path(path).write_bytes(image)


def main():
    cmd, path = sys.argv[1], sys.argv[2]
    p = Package(path)
    if cmd == "list":
        want = int(sys.argv[4], 0) if len(sys.argv) > 4 and sys.argv[3] == "--type" else None
        for e in p.entries:
            if want is None or e["type"] == want:
                print(f"{e['type']:08X} {e['group']:08X} {e['instance']:08X} {e['resource']:08X} {e['size']:8d}"
                      f"{' z' if p.key(e) in p.compressed else ''}")
    elif cmd == "grep":
        needle = sys.argv[3].encode()
        for e in p.entries:
            if e["type"] == DIR_TYPE:
                continue
            try:
                data = p.read(e)
            except ValueError:
                continue
            if needle in data:
                print(f"{e['type']:08X} {e['group']:08X} {e['instance']:08X} {e['resource']:08X} {len(data)}")
    elif cmd == "get":
        t, g, i = (int(x, 0) for x in sys.argv[3:6])
        r = int(sys.argv[6], 0) if len(sys.argv) > 7 else 0
        out = sys.argv[-1]
        for e in p.entries:
            if (e["type"], e["group"], e["instance"]) == (t, g, i) and (len(sys.argv) <= 7 or e["resource"] == r):
                Path(out).write_bytes(p.read(e))
                print(f"wrote {out}")
                return
        raise SystemExit("not found")


if __name__ == "__main__":
    main()
