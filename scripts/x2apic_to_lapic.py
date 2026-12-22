# <wtl> project: legion-5-15iax10-opencore | file: scripts/x2apic_to_lapic.py | author: watchthelight </wtl>
"""Rewrite an x2APIC-only MADT (APIC table) into classic Local APIC entries for macOS.

Why: XNU counts CPUs only from MADT type-0 (Processor Local APIC) entries
(xnu osfmk/i386/acpi.c acpi_count_enabled_logical_processors). This laptop's firmware emits
only type-9 (x2APIC) entries, so XNU counts 0 CPUs and cpu_data_startup_init() panics with
"percpu: max_cpus_from_firmware not yet initialized" before the console exists: a silent
hang right after EXITBS:START (I-025). OpenCore then deletes the firmware table and adds this one.

Output table: same header (OEM IDs, revision, Local APIC address, flags), one type-0 entry per
ENABLED type-9 entry in firmware order (ProcessorId = UID, APIC ID = x2APIC ID, which must be
< 0xFF), IOAPIC and interrupt source overrides copied byte for byte, and type-10 x2APIC NMI
entries converted to type-4 Local APIC NMI (UID 0xFFFFFFFF -> ProcessorId 0xFF = all CPUs).

  python scripts/x2apic_to_lapic.py APIC.aml EFI/OC/ACPI/APIC-legacy.aml [--config EFI/OC/config.plist]

It also prints the TableLength that the ACPI > Delete rule has to carry. With --config it warns when
the rule would not match (a BIOS update changes the length of the firmware table).
"""
import plistlib
import struct
import sys


MIN_LEN = {9: 16, 10: 12}           # shortest valid type-9 and type-10 entries


def convert(src: bytes) -> tuple[bytes, list[str]]:
    if len(src) < 44 or src[:4] != b"APIC":
        raise SystemExit("not an APIC/MADT table (too short or no APIC signature)")
    length = struct.unpack_from("<I", src, 4)[0]
    if length != len(src):
        raise SystemExit(f"the header says {length} bytes but the file has {len(src)}: truncated or padded dump")
    header = bytearray(src[:44])            # 36-byte SDT header + LAPIC address + flags
    out = bytearray()
    notes = []
    off = 44
    cpus = []
    disabled = 0
    while off < length:
        if length - off < 2:
            raise SystemExit(f"entry at {off:#x} is cut off by the end of the table")
        etype, elen = src[off], src[off + 1]
        if elen < max(2, MIN_LEN.get(etype, 2)) or off + elen > length:
            raise SystemExit(f"entry of type {etype} at {off:#x} has length {elen}, which is not valid here")
        e = src[off:off + elen]
        if etype == 9:                      # Processor Local x2APIC
            x2id, flags, uid = struct.unpack_from("<III", e, 4)
            if flags & 1:
                if x2id >= 0xFF or uid >= 0xFF:
                    raise SystemExit(f"x2APIC ID {x2id:#x} / UID {uid} does not fit a type-0 entry (0xFF is 'all CPUs')")
                cpus.append((uid, x2id, flags))
            else:
                disabled += 1
        elif etype == 0xA:                  # Local x2APIC NMI -> Local APIC NMI
            nflags, uid, lint = struct.unpack_from("<HIB", e, 2)
            pid = 0xFF if uid == 0xFFFFFFFF else uid
            out += struct.pack("<BBBHB", 4, 6, pid, nflags, lint)
            notes.append(f"NMI uid {uid:#x} -> type-4 ProcessorId {pid:#x} LINT{lint} flags {nflags:#x}")
        elif etype in (1, 2, 3, 4):         # IOAPIC, ISO, NMI source, LAPIC NMI: keep as is
            out += e
            notes.append(f"kept type {etype} ({elen} bytes)")
        elif etype == 0:
            raise SystemExit("table already has type-0 entries; nothing to convert")
        else:
            notes.append(f"dropped type {etype} ({elen} bytes)")
        off += elen
    procs = bytearray()
    for uid, x2id, flags in cpus:
        procs += struct.pack("<BBBBI", 0, 8, uid, x2id, 1)
    table = header + procs + out
    struct.pack_into("<I", table, 4, len(table))
    table[9] = 0
    table[9] = (-sum(table)) & 0xFF
    assert sum(table) & 0xFF == 0
    notes.insert(0, f"{len(cpus)} enabled CPUs -> type-0: " +
                 ", ".join(f"uid {u} apic {a:#x}" for u, a, _ in cpus))
    notes.insert(1, f"length {length} -> {len(table)}, checksum {table[9]:#04x}")
    notes.insert(2, f"{disabled} disabled type-9 entries left out")
    notes.insert(3, f"ACPI > Delete must match this firmware table: TableSignature APIC, OemTableId CB-01, TableLength {length} (0 matches any length)")
    return bytes(table), notes


def check_delete_rule(config: dict, length: int, oem: bytes) -> list[str]:
    """Warnings when no enabled ACPI > Delete rule drops the firmware MADT of this length and OEM table ID.
    Without a match OpenCore only logs 'Failed to drop ACPI', and the firmware table stays next to the new one.
    An empty or all-zero OemTableId and a TableLength of 0 match anything."""
    rules = [r for r in config.get("ACPI", {}).get("Delete", [])
             if r.get("Enabled") and r.get("TableSignature") == b"APIC"]
    for rule in rules:
        rule_oem = bytes(rule.get("OemTableId", b"")).ljust(8, b"\0")[:8]
        if rule.get("TableLength") in (0, length) and rule_oem in (bytes(8), oem):
            return []
    if not rules:
        return ["no enabled ACPI > Delete rule for signature APIC: the firmware table would stay"]
    rule = rules[0]
    if rule.get("TableLength") not in (0, length):
        return [f"ACPI > Delete has TableLength {rule.get('TableLength')} but this table is {length} bytes: "
                f"the firmware table would not be dropped; set TableLength to {length}"]
    return [f"ACPI > Delete has OemTableId {bytes(rule.get('OemTableId', b''))!r} but this table has {oem!r}: "
            f"the firmware table would not be dropped; set OemTableId to match"]


if __name__ == "__main__":
    args = sys.argv[1:]
    config = None
    if len(args) == 4 and args[2] == "--config":
        with open(args[3], "rb") as f:
            config = plistlib.load(f)
        args = args[:2]
    if len(args) != 2:
        sys.exit("usage: x2apic_to_lapic.py APIC.aml APIC-legacy.aml [--config config.plist]")
    with open(args[0], "rb") as f:
        src = f.read()
    table, notes = convert(src)
    with open(args[1], "wb") as f:
        f.write(table)
    print("\n".join(notes))
    if config is not None:
        for w in check_delete_rule(config, struct.unpack_from("<I", src, 4)[0], src[16:24]):
            print("WARNING: " + w)
