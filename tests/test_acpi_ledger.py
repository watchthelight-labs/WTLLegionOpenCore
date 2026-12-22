# <wtl> project: legion-5-15iax10-opencore | file: tests/test_acpi_ledger.py | author: watchthelight </wtl>
"""scripts/acpi_ledger.py: every ACPI > Delete and ACPI > Patch entry is counted against a folder of tables.

The tables here are built by the tests (a DSDT and SSDTs that carry the finds of the published config, and a
MADT of the shape of the firmware one). Nothing here is a dump of real firmware.
"""
import contextlib
import io
import os
import plistlib
import struct
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import acpi_ledger as L  # noqa: E402

CONFIG = os.path.join(ROOT, "EFI", "OC", "config.plist")
with open(CONFIG, "rb") as _f:
    CFG = plistlib.load(_f)
PATCHES = CFG["ACPI"]["Patch"]
DSDT_FINDS = [p["Find"] for p in PATCHES if p["TableSignature"] == b"DSDT"]
SSDT_FINDS = [p["Find"] for p in PATCHES if p["TableSignature"] == b"SSDT"]


def table(sig, body=b"", oem=b"CB-01   "):
    t = bytearray(sig + struct.pack("<I", 36 + len(body)) + bytes([2, 0]) + b"LENOVO" + oem +
                  struct.pack("<I", 1) + b"INTL" + struct.pack("<I", 0x20200717) + body)
    t[9] = (-sum(t)) & 0xFF
    return bytes(t)


def with_finds(sig, finds, oem=b"CB-01   "):
    """A table that carries every find once, between padding that matches no find."""
    return table(sig, b"".join(b"\xEE" * 5 + f for f in finds) + b"\xEE" * 5, oem)


def x2apic(uid, apic, enabled=True):
    return struct.pack("<BBHIII", 9, 16, 0, apic, 1 if enabled else 0, uid)


def madt(extra=0):
    """48 x2APIC entries (24 enabled), IOAPIC, two overrides and the NMI: 856 bytes. `extra` adds bytes."""
    body = struct.pack("<II", 0xFEE00000, 1) + b"".join(x2apic(u, u * 4) for u in range(24)) + b"".join(x2apic(u, 0xFFFFFFFF, False) for u in range(24, 48))
    body += struct.pack("<BBBBII", 1, 12, 1, 0, 0xFEC00000, 0)
    body += struct.pack("<BBBBIH", 2, 10, 0, 0, 2, 0) + struct.pack("<BBBBIH", 2, 10, 0, 9, 9, 0)
    body += struct.pack("<BBHIBBBB", 10, 12, 5, 0xFFFFFFFF, 1, 0, 0, 0)
    body += b"\0" * extra
    return table(b"APIC", body)


def good_set():
    return {
        "FACP.aml": table(b"FACP", b"\0" * 20, b"CB-01   "),
        "DSDT.aml": with_finds(b"DSDT", DSDT_FINDS),
        "SSDT-1.aml": table(b"SSDT", b"\xEE" * 40, b"OTHER   "),
        "SSDT-22.aml": with_finds(b"SSDT", SSDT_FINDS),
        "APIC-1.aml": madt(),
    }


def ledger(tables, config=CFG, acpi_dir=None):
    return L.ledger(config, {k: v for k, v in tables.items() if v is not None}, acpi_dir)


def run_main(tables, config_path=CONFIG):
    with tempfile.TemporaryDirectory() as d:
        for name, data in tables.items():
            with open(os.path.join(d, name), "wb") as f:
                f.write(data)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                code = L.main([config_path, d])
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else str(e)
        return code, out.getvalue()


def small_config(patches=(), deletes=()):
    return {"ACPI": {"Patch": list(patches), "Delete": list(deletes), "Add": []}}


def patch(find, repl, sig=b"DSDT", **kw):
    p = {"Comment": "t", "Enabled": True, "Find": find, "Replace": repl, "Mask": b"", "ReplaceMask": b"",
         "Count": 1, "Skip": 0, "Limit": 0, "Base": "", "BaseSkip": 0, "OemTableId": b"", "TableLength": 0,
         "TableSignature": sig}
    p.update(kw)
    return p


class PublishedConfig(unittest.TestCase):
    def test_good_tables_have_no_problem(self):
        rows, problems = ledger(good_set())
        self.assertEqual(problems, [])
        self.assertEqual(len([r for r in rows if r["kind"] == "patch"]), 11)
        self.assertEqual(len([r for r in rows if r["kind"] == "delete"]), 1)
        for r in rows:
            self.assertEqual(r["status"], "ok", r)

    def test_each_patch_binds_once_where_it_should(self):
        rows, _ = ledger(good_set())
        by_table = {}
        for r in rows:
            if r["kind"] == "patch":
                self.assertEqual(r["replaced"], 1, r["comment"])
                self.assertEqual(r["expected"], 1, r["comment"])
                by_table.setdefault(list(r["tables"])[0], 0)
                by_table[list(r["tables"])[0]] += 1
        self.assertEqual(by_table, {"DSDT.aml": 7, "SSDT-22.aml": 4})

    def test_delete_rule_drops_the_madt(self):
        rows, _ = ledger(good_set())
        d = [r for r in rows if r["kind"] == "delete"][0]
        self.assertEqual(d["dropped"], ["APIC-1.aml"])

    def test_main_exit_zero_and_prints_a_line_per_entry(self):
        code, out = run_main(good_set())
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("\nok "), 12, out)

    def test_patch_order_is_the_order_of_the_config(self):
        # The _PTS rename is the last entry; it must not have matched anything earlier patches produced.
        rows, _ = ledger(good_set())
        self.assertIn("ZPTS", [r for r in rows if r["kind"] == "patch"][-1]["comment"])


class Drift(unittest.TestCase):
    """What a BIOS update could do to the tables. Each of these has to be reported."""

    def test_madt_with_another_length_leaves_the_firmware_table(self):
        t = good_set()
        t["APIC-1.aml"] = madt(extra=4)
        rows, problems = ledger(t, acpi_dir=os.path.join(ROOT, "EFI", "OC", "ACPI"))
        text = " ".join(problems)
        self.assertIn("ACPI > Delete", text)
        self.assertIn("860", text)
        self.assertIn("duplicate", text)          # the firmware MADT stays next to APIC-legacy.aml
        self.assertEqual([r for r in rows if r["kind"] == "delete"][0]["status"], "miss")

    def test_madt_with_another_oem_table_id(self):
        t = good_set()
        t["APIC-1.aml"] = table(b"APIC", madt()[36:], b"XX-99   ")
        self.assertEqual(len(t["APIC-1.aml"]), 856)
        _, problems = ledger(t)
        self.assertTrue(any("ACPI > Delete" in p for p in problems), problems)

    def test_no_madt_at_all(self):
        t = good_set()
        del t["APIC-1.aml"]
        _, problems = ledger(t)
        self.assertTrue(any("ACPI > Delete" in p for p in problems), problems)

    def test_two_madts_both_dropped_only_if_all(self):
        t = good_set()
        t["APIC-2.aml"] = madt()
        rows, problems = ledger(t, acpi_dir=os.path.join(ROOT, "EFI", "OC", "ACPI"))
        self.assertEqual([r for r in rows if r["kind"] == "delete"][0]["dropped"], ["APIC-1.aml"])
        self.assertTrue(any("duplicate" in p for p in problems), problems)

    def test_dsdt_find_missing(self):
        t = good_set()
        t["DSDT.aml"] = with_finds(b"DSDT", DSDT_FINDS[1:])
        rows, problems = ledger(t)
        bad = [r for r in rows if r["status"] != "ok"]
        self.assertEqual(len(bad), 1)
        self.assertEqual(bad[0]["status"], "miss")
        self.assertEqual(bad[0]["replaced"], 0)
        self.assertEqual(len(problems), 1)

    def test_dsdt_find_twice(self):
        t = good_set()
        t["DSDT.aml"] = with_finds(b"DSDT", DSDT_FINDS + DSDT_FINDS[:1])
        rows, problems = ledger(t)
        bad = [r for r in rows if r["status"] != "ok"]
        self.assertEqual([r["status"] for r in bad], ["many"])
        self.assertEqual(bad[0]["found"], 2)
        self.assertEqual(bad[0]["replaced"], 1)
        self.assertEqual(len(problems), 1)

    def test_ssdt_find_in_a_second_table(self):
        t = good_set()
        t["SSDT-9.aml"] = with_finds(b"SSDT", SSDT_FINDS[:1], b"OTHER   ")
        rows, problems = ledger(t)
        bad = [r for r in rows if r["status"] != "ok"]
        self.assertEqual([r["status"] for r in bad], ["many"])
        self.assertEqual(sorted(bad[0]["tables"]), ["SSDT-22.aml", "SSDT-9.aml"])
        self.assertEqual(len(problems), 1)

    def test_ssdt_find_missing_from_every_ssdt(self):
        t = good_set()
        t["SSDT-22.aml"] = with_finds(b"SSDT", SSDT_FINDS[:-1])
        rows, _ = ledger(t)
        self.assertEqual([r["status"] for r in rows if r["status"] != "ok"], ["miss"])

    def test_no_dsdt_in_the_folder(self):
        t = good_set()
        del t["DSDT.aml"]
        rows, problems = ledger(t)
        self.assertEqual(len([r for r in rows if r["status"] == "miss"]), 7)
        self.assertTrue(problems)

    def test_main_exit_one_on_drift(self):
        t = good_set()
        t["DSDT.aml"] = with_finds(b"DSDT", DSDT_FINDS[1:])
        code, out = run_main(t)
        self.assertEqual(code, 1)
        self.assertIn("miss", out)
        self.assertIn("PROBLEM", out)


class OpenCoreSemantics(unittest.TestCase):
    """The rules of OcAcpiLib.c and DataPatcher.c, on small configs."""

    A, B = bytes.fromhex("AABBCC"), bytes.fromhex("112233")

    def one(self, cfg, body, sig=b"DSDT", oem=b"CB-01   "):
        return ledger({sig.decode() + ".aml": table(sig, body, oem)}, cfg)

    def test_count_zero_replaces_all(self):
        rows, problems = self.one(small_config([patch(self.A, self.B, Count=0)]), self.A + b"\0" + self.A)
        self.assertEqual((rows[0]["found"], rows[0]["replaced"], rows[0]["status"]), (2, 2, "ok"))
        self.assertEqual(problems, [])

    def test_count_zero_with_no_match_is_a_miss(self):
        rows, problems = self.one(small_config([patch(self.A, self.B, Count=0)]), b"\0" * 8)
        self.assertEqual(rows[0]["status"], "miss")
        self.assertTrue(problems)

    def test_count_two_with_two_matches(self):
        rows, _ = self.one(small_config([patch(self.A, self.B, Count=2)]), self.A + b"\0" + self.A)
        self.assertEqual((rows[0]["replaced"], rows[0]["expected"], rows[0]["status"]), (2, 2, "ok"))

    def test_skip_leaves_the_first_match(self):
        rows, _ = self.one(small_config([patch(self.A, self.B, Count=1, Skip=1)]), self.A + b"\0" + self.A)
        self.assertEqual((rows[0]["found"], rows[0]["replaced"], rows[0]["status"]), (2, 1, "ok"))

    def test_matches_do_not_overlap(self):
        rows, _ = self.one(small_config([patch(b"\xAA\xAA", b"\xBB\xBB", Count=0)]), b"\xAA" * 3)
        self.assertEqual((rows[0]["found"], rows[0]["replaced"]), (1, 1))

    def test_limit_cuts_the_search_range(self):
        # Limit counts from the start of the table, header included (ReplaceLimit = MIN (Length, Limit)).
        body = b"\0" * 20 + self.A
        rows, _ = self.one(small_config([patch(self.A, self.B, Limit=36 + 10)]), body)
        self.assertEqual(rows[0]["status"], "miss")
        rows, _ = self.one(small_config([patch(self.A, self.B, Limit=36 + 40)]), body)
        self.assertEqual(rows[0]["status"], "ok")

    def test_mask(self):
        cfg = small_config([patch(b"\xA0\x00", b"\xB0\x00", Mask=b"\xF0\x00", ReplaceMask=b"\xF0\x00", Count=0)])
        rows, _ = self.one(cfg, b"\xA5\x77\xA9\x11\xB0\x00")
        self.assertEqual((rows[0]["found"], rows[0]["replaced"]), (2, 2))

    def test_signature_zero_patches_every_table_and_the_dsdt(self):
        cfg = small_config([patch(self.A, self.B, sig=b"", Count=0)])
        rows, _ = ledger({"DSDT.aml": table(b"DSDT", self.A), "SSDT-1.aml": table(b"SSDT", self.A)}, cfg)
        self.assertEqual(sorted(rows[0]["tables"]), ["DSDT.aml", "SSDT-1.aml"])

    def test_oem_table_id_and_length_filters(self):
        t = {"SSDT-1.aml": table(b"SSDT", self.A, b"CB-01   "), "SSDT-2.aml": table(b"SSDT", self.A, b"OTHER   ")}
        cfg = small_config([patch(self.A, self.B, sig=b"SSDT", OemTableId=b"CB-01   ")])
        rows, _ = ledger(t, cfg)
        self.assertEqual(list(rows[0]["tables"]), ["SSDT-1.aml"])
        cfg = small_config([patch(self.A, self.B, sig=b"SSDT", TableLength=36 + 3)])
        rows, _ = ledger(t, cfg)
        self.assertEqual(sorted(rows[0]["tables"]), ["SSDT-1.aml", "SSDT-2.aml"])
        cfg = small_config([patch(self.A, self.B, sig=b"SSDT", TableLength=99)])
        rows, _ = ledger(t, cfg)
        self.assertEqual(rows[0]["status"], "miss")

    def test_short_oem_table_id_is_zero_padded(self):
        # The field is eight bytes, set to 0 first. A five-byte value does not match 'CB-01   '.
        cfg = small_config([patch(self.A, self.B, sig=b"SSDT", OemTableId=b"CB-01")])
        rows, _ = ledger({"SSDT-1.aml": table(b"SSDT", self.A, b"CB-01   ")}, cfg)
        self.assertEqual(rows[0]["status"], "miss")

    def test_later_patch_sees_the_result_of_an_earlier_one(self):
        cfg = small_config([patch(self.A, self.B), patch(self.B, b"\x44\x55\x66")])
        rows, _ = self.one(cfg, self.A)
        self.assertEqual([r["replaced"] for r in rows], [1, 1])

    def test_disabled_entries_are_skipped(self):
        cfg = small_config([patch(self.A, self.B, Enabled=False)], [{"Enabled": False, "TableSignature": b"APIC"}])
        rows, problems = self.one(cfg, b"\0" * 8)
        self.assertEqual((rows, problems), ([], []))

    def test_delete_all_removes_every_match(self):
        rule = {"Enabled": True, "TableSignature": b"SSDT", "OemTableId": b"", "TableLength": 0, "All": True}
        t = {"SSDT-1.aml": table(b"SSDT"), "SSDT-2.aml": table(b"SSDT"), "FACP.aml": table(b"FACP")}
        rows, problems = ledger(t, small_config(deletes=[rule]))
        self.assertEqual(rows[0]["dropped"], ["SSDT-1.aml", "SSDT-2.aml"])
        self.assertEqual(problems, [])

    def test_delete_without_all_removes_the_first(self):
        rule = {"Enabled": True, "TableSignature": b"SSDT", "OemTableId": b"", "TableLength": 0, "All": False}
        t = {"SSDT-1.aml": table(b"SSDT"), "SSDT-2.aml": table(b"SSDT")}
        rows, _ = ledger(t, small_config(deletes=[rule]))
        self.assertEqual(rows[0]["dropped"], ["SSDT-1.aml"])

    def test_patch_does_not_see_a_deleted_table(self):
        rule = {"Enabled": True, "TableSignature": b"SSDT", "OemTableId": b"", "TableLength": 0, "All": True}
        rows, _ = ledger({"SSDT-1.aml": table(b"SSDT", self.A)},
                         small_config([patch(self.A, self.B, sig=b"SSDT")], [rule]))
        self.assertEqual([r["status"] for r in rows], ["ok", "miss"])

    def test_find_and_replace_of_different_length_is_refused(self):
        with self.assertRaises(SystemExit):
            self.one(small_config([patch(self.A, b"\x01")]), self.A)

    def test_base_is_not_modelled(self):
        with self.assertRaises(SystemExit):
            self.one(small_config([patch(self.A, self.B, Base="\\_SB.PC00")]), self.A)

    def test_input_is_not_changed(self):
        t = good_set()
        before = dict(t)
        ledger(t)
        self.assertEqual(t, before)


class Files(unittest.TestCase):
    def test_load_tables_reads_aml_and_dat_only(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("DSDT.aml", "SSDT-1.dat", "notes.txt"):
                with open(os.path.join(d, name), "wb") as f:
                    f.write(table(b"SSDT"))
            self.assertEqual(sorted(L.load_tables(d)), ["DSDT.aml", "SSDT-1.dat"])

    def test_rsdp_is_skipped_not_refused(self):
        # A saved dump folder has RSDP.aml, the 36-byte root pointer. It is not a table with a header.
        rsdp = b"RSD PTR " + b"\0" * 28
        self.assertEqual(len(rsdp), 36)
        with tempfile.TemporaryDirectory() as d:
            for name, data in (("DSDT.aml", table(b"DSDT")), ("RSDP.aml", rsdp), ("SSDT-1.aml", table(b"SSDT"))):
                with open(os.path.join(d, name), "wb") as f:
                    f.write(data)
            self.assertEqual(sorted(L.load_tables(d)), ["DSDT.aml", "SSDT-1.aml"])

    def test_table_called_rsd_is_still_checked(self):
        # Only the pointer's own 8-byte signature is skipped; a short file of another kind is still refused.
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "x.aml"), "wb") as f:
                f.write(b"RSDT" + b"\0" * 32)
            with self.assertRaises(SystemExit):
                L.load_tables(d)

    def test_table_with_a_short_header_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "x.aml"), "wb") as f:
                f.write(b"SSDT\x10\0\0\0")
            with self.assertRaises(SystemExit):
                L.load_tables(d)

    def test_header_length_must_be_the_file_size(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "x.aml"), "wb") as f:
                f.write(table(b"SSDT", b"\0" * 8) + b"\0" * 4)
            with self.assertRaises(SystemExit):
                L.load_tables(d)

    def test_empty_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit):
                L.load_tables(d)

    def test_two_dsdts_are_refused(self):
        with self.assertRaises(SystemExit):
            ledger({"a.aml": table(b"DSDT"), "b.aml": table(b"DSDT")})


if __name__ == "__main__":
    unittest.main()
