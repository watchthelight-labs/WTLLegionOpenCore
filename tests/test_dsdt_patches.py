# <wtl> project: legion-5-15iax10-opencore | file: tests/test_dsdt_patches.py | author: watchthelight </wtl>
"""scripts/dsdt_patches.py: the tester must apply and check all eleven patches, and the list must
be the one in config.plist."""
import contextlib
import io
import os
import plistlib
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import dsdt_patches as p  # noqa: E402

DSDT_PATCHES = p.PATCHES + p.FIXSHUTDOWN_PATCHES


def dsdt_with(finds, header=b"DSDT"):
    """A fake DSDT: header, then every find once, separated by padding that matches no find."""
    body = b"".join(bytes.fromhex(f) + b"\xEE" * 7 for f in finds)
    t = bytearray(header + b"\0" * 32 + body)
    t[4:8] = len(t).to_bytes(4, "little")
    t[9] = (-sum(t)) & 0xFF
    return bytes(t)


def run_files(dsdt, ssdts=None):
    """Run main() on files; return (exit message or None, patched DSDT bytes or None)."""
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "DSDT.aml"), os.path.join(d, "out.aml")
        with open(src, "wb") as f:
            f.write(dsdt)
        sdir = None
        if ssdts is not None:
            sdir = os.path.join(d, "ssdt")
            os.mkdir(sdir)
            for i, t in enumerate(ssdts):
                with open(os.path.join(sdir, f"SSDT-{i}.aml"), "wb") as f:
                    f.write(t)
        err = None
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                p.main(src, dst, sdir)
        except SystemExit as e:
            err = str(e)
        out = None
        if os.path.exists(dst):
            with open(dst, "rb") as f:
                out = f.read()
        return err, out


ALL_DSDT = [f for _, f, _ in DSDT_PATCHES]
ALL_SSDT = [f for _, f, _ in p.SSDT_PATCHES]


class Good(unittest.TestCase):
    def test_all_dsdt_patches_are_applied(self):
        err, out = run_files(dsdt_with(ALL_DSDT))
        self.assertIsNone(err)
        for _, f, r in DSDT_PATCHES:
            self.assertNotIn(bytes.fromhex(f), out)
            self.assertIn(bytes.fromhex(r), out)
        self.assertEqual(sum(out) & 0xFF, 0)

    def test_pts_is_renamed(self):
        _, out = run_files(dsdt_with(ALL_DSDT))
        self.assertIn(bytes.fromhex("5A50545301"), out)
        self.assertNotIn(bytes.fromhex("5F50545301"), out)

    def test_ssdt_patches_one_table_each(self):
        err, _ = run_files(dsdt_with(ALL_DSDT), [dsdt_with(ALL_SSDT, b"SSDT"), dsdt_with([], b"SSDT")])
        self.assertIsNone(err)

    def test_ssdt_patches_spread_over_tables(self):
        tables = [dsdt_with([f], b"SSDT") for f in ALL_SSDT]
        self.assertIsNone(run_files(dsdt_with(ALL_DSDT), tables)[0])

    def test_without_ssdt_dir_dsdt_alone_is_checked(self):
        self.assertIsNone(run_files(dsdt_with(ALL_DSDT))[0])

    def test_lengths_and_entries(self):
        for c, f, r in DSDT_PATCHES + p.SSDT_PATCHES:
            self.assertEqual(len(f), len(r), c)
        self.assertEqual(len(p.opencore_entries()), 11)

    def test_entries_are_the_ones_in_the_published_config(self):
        with open(os.path.join(ROOT, "EFI", "OC", "config.plist"), "rb") as f:
            cfg = plistlib.load(f)["ACPI"]["Patch"]
        for e in p.opencore_entries():
            self.assertIn(e, cfg)


class Bad(unittest.TestCase):
    def test_changed_pts_find_stops(self):
        finds = [f if f != "5F50545301" else "5F50545302" for f in ALL_DSDT]
        err, out = run_files(dsdt_with(finds))
        self.assertIn("find occurs 0 times", err or "")
        self.assertIsNone(out)

    def test_changed_first_patch_stops(self):
        finds = list(ALL_DSDT)
        finds[0] = "00" + finds[0][2:]
        self.assertIsNotNone(run_files(dsdt_with(finds))[0])

    def test_double_find_stops(self):
        err, _ = run_files(dsdt_with(ALL_DSDT + [ALL_DSDT[-1]]))
        self.assertIn("find occurs 2 times", err or "")

    def test_ssdt_find_missing_stops(self):
        err, _ = run_files(dsdt_with(ALL_DSDT), [dsdt_with(ALL_SSDT[:-1], b"SSDT")])
        self.assertIn("occurs 0 times in the SSDTs", err or "")

    def test_ssdt_find_in_two_tables_stops(self):
        tables = [dsdt_with(ALL_SSDT, b"SSDT"), dsdt_with(ALL_SSDT[:1], b"SSDT")]
        err, _ = run_files(dsdt_with(ALL_DSDT), tables)
        self.assertIn("occurs 2 times in the SSDTs", err or "")

    def test_ssdt_find_twice_in_one_table_stops(self):
        err, _ = run_files(dsdt_with(ALL_DSDT), [dsdt_with(ALL_SSDT + ALL_SSDT[:1], b"SSDT")])
        self.assertIn("occurs 2 times in the SSDTs", err or "")

    def test_empty_ssdt_dir_stops(self):
        err, _ = run_files(dsdt_with(ALL_DSDT), [])
        self.assertIsNotNone(err)

    def test_not_a_dsdt_stops(self):
        self.assertIsNotNone(run_files(b"SSDT" + b"\0" * 40)[0])


if __name__ == "__main__":
    unittest.main()
