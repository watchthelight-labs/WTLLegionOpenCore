# <wtl> project: legion-5-15iax10-opencore | file: tests/test_x2apic_to_lapic.py | author: watchthelight </wtl>
"""scripts/x2apic_to_lapic.py: good tables convert, bad or odd ones stop with a clear message."""
import multiprocessing
import os
import plistlib
import struct
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import x2apic_to_lapic as x  # noqa: E402


def x2apic(uid, apic, enabled=True):
    return struct.pack("<BBHIII", 9, 16, 0, apic, 1 if enabled else 0, uid)


def ioapic():
    return struct.pack("<BBBBII", 1, 12, 1, 0, 0xFEC00000, 0)


def iso(source, gsi):
    return struct.pack("<BBBBIH", 2, 10, 0, source, gsi, 0)


def x2nmi(uid=0xFFFFFFFF, lint=1):
    return struct.pack("<BBHIBBBB", 10, 12, 5, uid, lint, 0, 0, 0)


def madt(entries, length=None, truncate=0):
    body = b"".join(entries)
    hdr = bytearray(b"APIC" + struct.pack("<I", 44 + len(body)) + bytes([5, 0]) + b"LENOVO" + b"CB-01   " +
                    struct.pack("<I", 1) + b"INTL" + struct.pack("<I", 0x20200717) +
                    struct.pack("<II", 0xFEE00000, 1))
    assert len(hdr) == 44
    t = bytearray(hdr + body)
    if length is not None:
        struct.pack_into("<I", t, 4, length)
    t[9] = (-sum(t)) & 0xFF
    return bytes(t[:len(t) - truncate]) if truncate else bytes(t)


OEM = b"CB-01   "
GOOD = [x2apic(0, 0), x2apic(1, 8), x2apic(2, 0x10, enabled=False), ioapic(), x2nmi()]


def run_convert(table, q):
    try:
        q.put(("ok", x.convert(table)))
    except SystemExit as e:
        q.put(("exit", str(e)))


def convert_with_timeout(table, seconds=60):
    """convert() in a child process, so a loop that never ends fails the test instead of hanging it."""
    q = multiprocessing.Queue()
    p = multiprocessing.Process(target=run_convert, args=(table, q))
    p.start()
    p.join(seconds)
    if p.is_alive():
        p.terminate()
        p.join()
        return ("hang", None)
    return q.get(timeout=1) if not q.empty() else ("crash", None)


class Good(unittest.TestCase):
    def test_converts_enabled_entries_only(self):
        out, notes = x.convert(madt(GOOD))
        self.assertEqual(sum(out) & 0xFF, 0)
        self.assertEqual(struct.unpack_from("<I", out, 4)[0], len(out))
        # two type-0 entries, one IOAPIC, one type-4 NMI
        self.assertEqual(out[44:60], struct.pack("<BBBBI", 0, 8, 0, 0, 1) + struct.pack("<BBBBI", 0, 8, 1, 8, 1))
        self.assertEqual(len(out), 44 + 16 + 12 + 6)
        self.assertEqual(out[72:78], struct.pack("<BBBHB", 4, 6, 0xFF, 5, 1))
        self.assertTrue(any("1 disabled" in n for n in notes), notes)

    def test_largest_valid_ids(self):
        out, _ = x.convert(madt([x2apic(0xFE, 0xFE)]))
        self.assertEqual(out[44:48], bytes([0, 8, 0xFE, 0xFE]))

    def test_disabled_placeholders_with_id_ffffffff(self):
        # Shape of a Lenovo HX table: 20 real CPUs, then 28 disabled entries with ID 0xFFFFFFFF
        # (UID 20 to 47). They must be left out, and must not stop the conversion.
        entries = [x2apic(u, u * 2) for u in range(20)] + [x2apic(u, 0xFFFFFFFF, enabled=False) for u in range(20, 48)]
        out, notes = x.convert(madt(entries + [ioapic()]))
        self.assertEqual(sum(out) & 0xFF, 0)
        self.assertEqual(len(out), 44 + 20 * 8 + 12)
        self.assertEqual(out[44 + 19 * 8:44 + 20 * 8], struct.pack("<BBBBI", 0, 8, 19, 38, 1))
        self.assertEqual(out[44 + 20 * 8:44 + 20 * 8 + 2], bytes([1, 12]))
        self.assertTrue(any("28 disabled" in n for n in notes), notes)
        self.assertTrue(any("20 enabled" in n for n in notes), notes)

    def test_disabled_placeholder_with_uid_ffffffff(self):
        out, _ = x.convert(madt([x2apic(0, 0), x2apic(0xFFFFFFFF, 0xFFFFFFFF, enabled=False)]))
        self.assertEqual(len(out), 44 + 8)

    def test_shape_of_the_856_byte_table(self):
        # 48 x2APIC entries (24 enabled), IOAPIC, two overrides and the NMI: 856 bytes, the length of the
        # firmware table the shipped ACPI > Delete rule names. Built here, not taken from the firmware.
        entries = ([x2apic(u, u * 4) for u in range(24)] +
                   [x2apic(u, 0xFFFFFFFF, enabled=False) for u in range(24, 48)] +
                   [ioapic(), iso(0, 2), iso(9, 9), x2nmi()])
        t = madt(entries)
        self.assertEqual(len(t), 856)
        out, notes = x.convert(t)
        self.assertEqual(len(out), 44 + 24 * 8 + 12 + 20 + 6)
        self.assertTrue(any("TableLength 856" in n for n in notes), notes)

    def test_reports_delete_rule(self):
        t = madt(GOOD)
        _, notes = x.convert(t)
        self.assertTrue(any(f"TableLength {len(t)}" in n for n in notes), notes)

    def test_delete_rule_in_config(self):
        t = madt(GOOD)
        rule = {"TableSignature": b"APIC", "OemTableId": b"CB-01   ", "TableLength": len(t), "Enabled": True}
        self.assertEqual(x.check_delete_rule({"ACPI": {"Delete": [rule]}}, len(t), OEM), [])
        rule0 = dict(rule, TableLength=0)
        self.assertEqual(x.check_delete_rule({"ACPI": {"Delete": [rule0]}}, len(t), OEM), [])

    def test_delete_rule_oem_wildcard(self):
        t = madt(GOOD)
        for oem in (b"", b"\0" * 8):
            rule = {"TableSignature": b"APIC", "OemTableId": oem, "TableLength": len(t), "Enabled": True}
            self.assertEqual(x.check_delete_rule({"ACPI": {"Delete": [rule]}}, len(t), OEM), [], oem)

    def test_published_config_matches_nothing_to_warn(self):
        with open(os.path.join(ROOT, "EFI", "OC", "config.plist"), "rb") as f:
            c = plistlib.load(f)
        self.assertEqual(x.check_delete_rule(c, 856, OEM), [])


class Bad(unittest.TestCase):
    def test_uid_ff_is_refused(self):
        self.assertEqual(convert_with_timeout(madt([x2apic(0xFF, 0x10)]))[0], "exit")

    def test_apic_id_ff_is_refused(self):
        self.assertEqual(convert_with_timeout(madt([x2apic(1, 0xFF)]))[0], "exit")

    def test_enabled_entry_with_id_ffffffff_is_refused(self):
        self.assertEqual(convert_with_timeout(madt([x2apic(0, 0), x2apic(1, 0xFFFFFFFF)]))[0], "exit")

    def test_zero_length_entry_stops(self):
        bad = bytes([1, 0]) + b"\0" * 10
        self.assertEqual(convert_with_timeout(madt([x2apic(0, 0), bad]))[0], "exit")

    def test_zero_length_type9_stops(self):
        self.assertEqual(convert_with_timeout(madt([bytes([9, 0]) + b"\0" * 14]))[0], "exit")

    def test_short_type9_stops(self):
        self.assertEqual(convert_with_timeout(madt([bytes([9, 8]) + b"\0" * 6]))[0], "exit")

    def test_entry_past_end_stops(self):
        self.assertEqual(convert_with_timeout(madt([x2apic(0, 0), bytes([1, 40, 0, 0])]))[0], "exit")

    def test_truncated_file_stops(self):
        self.assertEqual(convert_with_timeout(madt(GOOD, truncate=5))[0], "exit")

    def test_header_length_larger_than_file(self):
        self.assertEqual(convert_with_timeout(madt(GOOD, length=4000))[0], "exit")

    def test_header_length_smaller_than_file(self):
        self.assertEqual(convert_with_timeout(madt(GOOD, length=60))[0], "exit")

    def test_short_input(self):
        self.assertEqual(convert_with_timeout(b"APIC\x10\0\0\0")[0], "exit")

    def test_not_an_apic_table(self):
        self.assertEqual(convert_with_timeout(b"DSDT" + b"\0" * 60)[0], "exit")

    def test_table_that_is_already_lapic(self):
        with open(os.path.join(ROOT, "EFI", "OC", "ACPI", "APIC-legacy.aml"), "rb") as f:
            kind, msg = convert_with_timeout(f.read())
        self.assertEqual(kind, "exit")
        self.assertIn("type-0", msg)

    def test_delete_rule_with_wrong_length_warns(self):
        rule = {"TableSignature": b"APIC", "OemTableId": b"CB-01   ", "TableLength": 856, "Enabled": True}
        w = x.check_delete_rule({"ACPI": {"Delete": [rule]}}, 900, OEM)
        self.assertEqual(len(w), 1)
        self.assertIn("856", w[0])
        self.assertIn("900", w[0])

    def test_delete_rule_with_wrong_oem_id_warns(self):
        rule = {"TableSignature": b"APIC", "OemTableId": b"XX-99   ", "TableLength": 856, "Enabled": True}
        w = x.check_delete_rule({"ACPI": {"Delete": [rule]}}, 856, OEM)
        self.assertEqual(len(w), 1)
        self.assertIn("OemTableId", w[0])
        self.assertIn("CB-01", w[0])

    def test_no_delete_rule_warns(self):
        self.assertEqual(len(x.check_delete_rule({"ACPI": {"Delete": []}}, 900, OEM)), 1)


if __name__ == "__main__":
    unittest.main()
