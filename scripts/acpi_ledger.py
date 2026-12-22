# <wtl> project: legion-5-15iax10-opencore | file: scripts/acpi_ledger.py | author: watchthelight </wtl>
"""Offline ledger of ACPI > Delete and ACPI > Patch: what each entry of config.plist does to a folder of dumped tables.

  python3 scripts/acpi_ledger.py EFI/OC/config.plist FOLDER [EFI/OC/ACPI]

FOLDER holds the firmware tables (DSDT, SSDTs, the MADT and so on, *.aml or *.dat, for example the folder that
acpidump or a Linux /sys/firmware/acpi/tables copy gives). The script does what OpenCore does, in its order
(OpenCoreAcpi.c: Delete, then Patch; Library/OcAcpiLib/OcAcpiLib.c AcpiDeleteTable and AcpiApplyPatch,
Library/OcMiscLib/DataPatcher.c ApplyPatch): the filters on signature, length and OEM table ID, Limit, Skip, Mask,
Count, matches that do not overlap, every patch seeing the result of the ones before it. It prints one line per
entry, the same count that OpenCore logs as "replaced N of M", and exits 1 if an entry would not do what its
Count says. For Count 1 that means: the find occurs once in all the tables together.

With the third argument it also looks at ACPI > Add: a firmware table with the signature of an added table (other than
SSDT) that Delete left behind is reported. OpenCore only appends the added table, and XNU takes the first table with
a signature in XSDT order, so the firmware MADT would win over APIC-legacy.aml and the kernel would see 0 CPUs again.

Not modelled: Base and BaseSkip (the script stops if an entry uses them), the order of the tables in the XSDT (the
folder order, by file name, stands in for it) and the tables that OpenCore adds. Nothing is written.
"""
import os
import struct
import sys

HEADER = 36


def load_tables(folder: str) -> dict[str, bytes]:
    """Every *.aml and *.dat file in the folder, by name; each must be a table whose header length is its size
    (the 36-byte RSDP, which a dump folder also holds, is skipped)."""
    tables = {}
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith((".aml", ".dat")):
            continue
        with open(os.path.join(folder, name), "rb") as f:
            data = f.read()
        if data[:8] == b"RSD PTR ":
            print(f"{name}: root pointer, not a table with a header; skipped", file=sys.stderr)
            continue
        if len(data) < HEADER:
            raise SystemExit(f"{name}: {len(data)} bytes, shorter than an ACPI table header")
        length = struct.unpack_from("<I", data, 4)[0]
        if length != len(data):
            raise SystemExit(f"{name}: the header says {length} bytes but the file has {len(data)}")
        tables[name] = data
    if not tables:
        raise SystemExit(f"no .aml or .dat tables in {folder}")
    return tables


def _sig(value) -> bytes:
    """A TableSignature or OemTableId field: bytes, zero-padded; all zero means 'any' (as in OpenCore)."""
    return bytes(value or b"").ljust(4, b"\0")[:4]


def _oem(value) -> bytes:
    return bytes(value or b"").ljust(8, b"\0")[:8]


def _find_all(data: bytes, find: bytes, mask: bytes, limit: int) -> list[int]:
    """Offsets of the non-overlapping matches in data[:limit] (DataPatcher.c: after a match it goes on behind it)."""
    out = []
    off = 0
    last = min(limit, len(data)) - len(find)
    while off <= last:
        for i, b in enumerate(find):
            if (data[off + i] & mask[i]) != b:
                break
        else:
            out.append(off)
            off += len(find)
            continue
        off += 1
    return out


def _apply(data: bytearray, p: dict) -> tuple[int, int]:
    """Apply one patch to one table as OpenCore does; return (matches found, matches replaced)."""
    find = bytes(p.get("Find", b""))
    repl = bytes(p.get("Replace", b""))
    if not find:
        return 0, 0
    mask = bytes(p.get("Mask") or b"") or b"\xFF" * len(find)
    rmask = bytes(p.get("ReplaceMask") or b"")
    if len(repl) != len(find) or len(mask) != len(find) or (rmask and len(rmask) != len(find)):
        raise SystemExit(f"{p.get('Comment', '')}: Find, Replace and the masks must have the same length")
    limit = len(data)
    if p.get("Limit", 0) > 0:
        limit = min(limit, p["Limit"])
    hits = _find_all(data, find, mask, limit)
    skip, count = p.get("Skip", 0), p.get("Count", 0)
    todo = hits[skip:]
    if count > 0:
        todo = todo[:count]
    for off in todo:
        for i in range(len(find)):
            if rmask:
                data[off + i] = (data[off + i] & ~rmask[i] & 0xFF) | (repl[i] & rmask[i])
            else:
                data[off + i] = repl[i]
    return len(hits), len(todo)


def _filters(sig: bytes, length: int, oem: bytes, data: bytes) -> bool:
    t_sig = data[:4]
    t_len = struct.unpack_from("<I", data, 4)[0]
    t_oem = data[16:24]
    return ((sig == bytes(4) or t_sig == sig) and (length == 0 or t_len == length) and
            (oem == bytes(8) or t_oem == oem))


def _hex(b: bytes, n=12) -> str:
    return b[:n].hex() + ("..." if len(b) > n else "")


def ledger(config: dict, tables: dict[str, bytes], acpi_dir=None) -> tuple[list[dict], list[str]]:
    """Run Delete and Patch of the config over the tables (copies); return (rows, problems)."""
    acpi = config.get("ACPI", {})
    dsdt_names = [n for n, t in tables.items() if t[:4] == b"DSDT"]
    if len(dsdt_names) > 1:
        raise SystemExit("more than one DSDT in the folder: " + ", ".join(dsdt_names))
    dsdt_name = dsdt_names[0] if dsdt_names else None
    work = {n: bytearray(t) for n, t in tables.items()}          # the XSDT tables and the DSDT
    xsdt = [n for n in work if n != dsdt_name]
    rows, problems = [], []

    for i, rule in enumerate(acpi.get("Delete", []), 1):
        if not rule.get("Enabled"):
            continue
        sig, length, oem = _sig(rule.get("TableSignature")), rule.get("TableLength", 0), _oem(rule.get("OemTableId"))
        dropped = []
        for name in list(xsdt):
            if _filters(sig, length, oem, bytes(work[name])):
                dropped.append(name)
                xsdt.remove(name)
                if not rule.get("All"):
                    break
        row = {"kind": "delete", "index": i, "comment": rule.get("Comment", ""), "sig": sig.rstrip(b"\0").decode("ascii", "replace"),
               "dropped": dropped, "tables": {}, "found": len(dropped), "replaced": len(dropped),
               "expected": None, "status": "ok" if dropped else "miss"}
        rows.append(row)
        if not dropped:
            want = f"signature {row['sig'] or 'any'}, OemTableId {bytes(rule.get('OemTableId') or b'')!r}, TableLength {length}"
            problems.append(f"ACPI > Delete #{i} ({row['comment']}) matches no table ({want}); "
                            f"OpenCore would only log 'Failed to drop ACPI' and the firmware table would stay. "
                            f"Tables with that signature here: " +
                            (", ".join(f"{n} ({len(work[n])} bytes)" for n in work if bytes(work[n][:4]) == sig) or "none"))

    for i, p in enumerate(acpi.get("Patch", []), 1):
        if not p.get("Enabled"):
            continue
        if p.get("Base"):
            raise SystemExit(f"ACPI > Patch #{i} ({p.get('Comment', '')}) uses Base, which this script does not model")
        sig, length, oem = _sig(p.get("TableSignature")), p.get("TableLength", 0), _oem(p.get("OemTableId"))
        per_table = {}
        targets = []
        if dsdt_name is not None and sig in (bytes(4), b"DSDT") and _filters(bytes(4), length, oem, bytes(work[dsdt_name])):
            targets.append(dsdt_name)
        targets += [n for n in xsdt if _filters(sig, length, oem, bytes(work[n]))]
        extra = 0
        for name in targets:
            found, replaced = _apply(work[name], p)
            if found:
                per_table[name] = (found, replaced)
                extra += max(0, found - p.get("Skip", 0) - replaced)
        found_total = sum(f for f, _ in per_table.values())
        replaced_total = sum(r for _, r in per_table.values())
        count = p.get("Count", 0)
        expected = count if count > 0 else None
        if replaced_total == 0 or (expected is not None and replaced_total < expected):
            status = "miss"
        elif expected is not None and (replaced_total > expected or extra):
            status = "many"
        else:
            status = "ok"
        row = {"kind": "patch", "index": i, "comment": p.get("Comment", ""), "sig": sig.rstrip(b"\0").decode("ascii", "replace"),
               "find": bytes(p.get("Find", b"")), "tables": per_table, "found": found_total, "replaced": replaced_total,
               "expected": expected, "status": status, "dropped": []}
        rows.append(row)
        if status != "ok":
            problems.append(f"ACPI > Patch #{i} ({row['comment']}): the find {_hex(row['find'])} matched {found_total} "
                            f"time(s), OpenCore would replace {replaced_total}, expected "
                            f"{expected if expected is not None else 'at least 1'}"
                            + (" (in " + ", ".join(per_table) + ")" if per_table else "")
                            + (". Not unique: the next occurrence stays unpatched" if status == "many" else ""))

    if acpi_dir:
        left = {bytes(work[n][:4]) for n in xsdt}
        for entry in acpi.get("Add", []):
            path = os.path.join(acpi_dir, entry.get("Path", ""))
            if not entry.get("Enabled") or not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                head = f.read(4)
            if head not in (b"SSDT", b"DSDT") and head in left:
                names = [n for n in xsdt if bytes(work[n][:4]) == head]
                problems.append(f"ACPI > Add {entry.get('Path')} is a {head.decode('ascii', 'replace')} table, and the firmware "
                                f"{head.decode('ascii', 'replace')} ({', '.join(names)}) is still there after Delete: a duplicate. "
                                f"XNU takes the first one in XSDT order, which is the firmware table")
    return rows, problems


def main(argv) -> int:
    import plistlib
    if len(argv) not in (2, 3):
        sys.exit("usage: acpi_ledger.py config.plist FOLDER-WITH-TABLES [ACPI-FOLDER-OF-THE-EFI]")
    with open(argv[0], "rb") as f:
        config = plistlib.load(f)
    tables = load_tables(argv[1])
    acpi_dir = argv[2] if len(argv) == 3 else os.path.join(os.path.dirname(os.path.abspath(argv[0])), "ACPI")
    if not os.path.isdir(acpi_dir):
        print(f"ACPI > Add not checked: no folder {acpi_dir}")
        acpi_dir = None
    rows, problems = ledger(config, tables, acpi_dir)
    print(f"{len(tables)} tables from {argv[1]}")
    print("status kind   #  table   entry / where it matched (found/replaced) / expected")
    for r in rows:
        if r["kind"] == "delete":
            where = "dropped " + (", ".join(r["dropped"]) or "nothing")
            exp = ""
        else:
            where = ", ".join(f"{n} {f}/{x}" for n, (f, x) in r["tables"].items()) or "no table"
            exp = f"  expected {r['expected'] if r['expected'] is not None else 'any'}"
        print(f"{r['status']:<6} {r['kind']:<6} {r['index']:<2} {r['sig'] or 'any':<7} {r['comment']}: {where}{exp}")
    for text in problems:
        print("PROBLEM: " + text)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
