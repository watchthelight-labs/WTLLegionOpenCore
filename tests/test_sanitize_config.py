# <wtl> project: legion-5-15iax10-opencore | file: tests/test_sanitize_config.py | author: watchthelight </wtl>
"""scripts/sanitize_config.py must not let a real identity through, wherever it sits in the plist."""
import contextlib
import copy
import io
import os
import plistlib
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import sanitize_config  # noqa: E402

# Fake values, not from any machine.
SERIAL = "C02FAKE12345"
MLB = "C02FAKE123456789A"
UUID = "AAAAAAAA-1111-2222-3333-444444444444"
VOL = "BBBBBBBB-5555-6666-7777-888888888888"
ROM = bytes.fromhex("a1b2c3d4e5f6")


def live():
    return {
        "PlatformInfo": {"Generic": {"SystemSerialNumber": SERIAL, "MLB": MLB, "SystemUUID": UUID, "ROM": ROM,
                                     "SystemProductName": "MacBookPro16,1"}},
        "Kernel": {"Add": [{"BundlePath": "A.kext", "Comment": "a kext"}]},
        "DeviceProperties": {"Add": {"PciRoot(0x0)/Pci(0x2,0x0)": {"AAPL,ig-platform-id": b"\x01\x02\x03\x04"}}},
        "NVRAM": {"Add": {"7C436110-AB2A-4BBB-A880-FE41995C9F82": {"boot-args": "-v keepsyms=1"}},
                  "Delete": {"7C436110-AB2A-4BBB-A880-FE41995C9F82": ["boot-args"]}},
    }


def run(config):
    """Run main() on a plist file; return (exit message or None, output bytes or None)."""
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "in.plist"), os.path.join(d, "out.plist")
        with open(src, "wb") as f:
            plistlib.dump(config, f)
        err = None
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                sanitize_config.main(src, dst)
        except SystemExit as e:
            err = str(e)
        out = None
        if os.path.exists(dst):
            with open(dst, "rb") as f:
                out = f.read()
        return err, out


class Good(unittest.TestCase):
    def test_clean_run_replaces_the_four_values(self):
        err, out = run(live())
        self.assertIsNone(err)
        g = plistlib.loads(out)["PlatformInfo"]["Generic"]
        self.assertEqual(g["SystemSerialNumber"], "W00000000001")
        self.assertEqual(g["MLB"], "M0000000000000001")
        self.assertEqual(g["ROM"], bytes.fromhex("112233445566"))
        self.assertEqual(g["SystemUUID"], "00" * 4 + "-0000-0000-0000-" + "00" * 6)
        self.assertEqual(g["SystemProductName"], "MacBookPro16,1")
        for secret in (SERIAL, MLB, UUID):
            self.assertNotIn(secret.encode(), out)

    def test_identity_in_other_platforminfo_dicts_is_replaced(self):
        c = live()
        c["PlatformInfo"]["SMBIOS"] = {"SystemSerialNumber": SERIAL, "BoardSerialNumber": SERIAL,
                                       "ChassisSerialNumber": SERIAL, "SystemUUID": UUID}
        c["PlatformInfo"]["DataHub"] = {"SystemSerialNumber": SERIAL, "SystemUUID": UUID}
        c["PlatformInfo"]["PlatformNVRAM"] = {"MLB": MLB, "ROM": ROM, "SystemUUID": UUID}
        err, out = run(c)
        self.assertIsNone(err)
        for secret in (SERIAL, MLB, UUID):
            self.assertNotIn(secret.encode(), out)
        self.assertNotIn(ROM, out)

    def test_source_that_is_already_sanitized_passes(self):
        err, out = run(live())
        self.assertIsNone(err)
        err2, _ = run(plistlib.loads(out))
        self.assertIsNone(err2)

    def test_published_config_passes_unchanged(self):
        with open(os.path.join(ROOT, "EFI", "OC", "config.plist"), "rb") as f:
            c = plistlib.load(f)
        before = copy.deepcopy(c)
        err, out = run(c)
        self.assertIsNone(err)
        self.assertEqual(plistlib.loads(out), before)

    def test_nvram_guids_and_pci_paths_are_not_identities(self):
        c = live()
        c["NVRAM"]["Add"]["4D1EDE05-38C7-4A6A-9CC6-4BCCA8B38C14"] = {"UIScale": b"\x02"}
        self.assertIsNone(run(c)[0])


class Bad(unittest.TestCase):
    def assert_refused(self, c, what=None):
        err, out = run(c)
        self.assertIsNotNone(err, "a real value got through")
        self.assertIsNone(out, "output was written")
        if what:
            self.assertIn(what, err)

    def test_serial_in_comment(self):
        c = live()
        c["Kernel"]["Add"][0]["Comment"] = f"made on {SERIAL}"
        self.assert_refused(c)

    def test_serial_in_lowercase_in_comment(self):
        c = live()
        c["Kernel"]["Add"][0]["Comment"] = SERIAL.lower()
        self.assert_refused(c)

    def test_uuid_without_dashes(self):
        c = live()
        c["Kernel"]["Add"][0]["Comment"] = UUID.replace("-", "")
        self.assert_refused(c)

    def test_mlb_in_boot_args(self):
        c = live()
        c["NVRAM"]["Add"]["7C436110-AB2A-4BBB-A880-FE41995C9F82"]["boot-args"] = f"-v mlb={MLB}"
        self.assert_refused(c)

    def test_volume_uuid_in_boot_args(self):
        c = live()
        c["NVRAM"]["Add"]["7C436110-AB2A-4BBB-A880-FE41995C9F82"]["boot-args"] = f"-v rd=uuid:{VOL}"
        self.assert_refused(c, "UUID")

    def test_volume_uuid_in_device_properties(self):
        c = live()
        c["DeviceProperties"]["Add"]["PciRoot(0x0)/Pci(0x2,0x0)"]["volume"] = VOL
        self.assert_refused(c, "UUID")

    def test_volume_uuid_in_nvram_value_as_data(self):
        c = live()
        c["NVRAM"]["Add"]["7C436110-AB2A-4BBB-A880-FE41995C9F82"]["efi-boot-device"] = VOL.encode()
        self.assert_refused(c, "UUID")

    def test_rom_as_data_elsewhere(self):
        c = live()
        c["DeviceProperties"]["Add"]["PciRoot(0x0)/Pci(0x2,0x0)"]["local-mac-address"] = ROM
        self.assert_refused(c)

    def test_rom_as_hex_text(self):
        c = live()
        c["Kernel"]["Add"][0]["Comment"] = ROM.hex().upper()
        self.assert_refused(c)

    def test_mac_address_in_comment(self):
        c = live()
        c["Kernel"]["Add"][0]["Comment"] = "wifi 00:1a:2b:3c:4d:5e"
        self.assert_refused(c, "MAC")

    def test_rom_in_nvram_add(self):
        c = live()
        c["NVRAM"]["Add"]["4D1EDE05-38C7-4A6A-9CC6-4BCCA8B38C14"] = {"ROM": ROM}
        self.assert_refused(c, "ROM")

    def test_serial_key_elsewhere(self):
        c = live()
        c["Misc"] = {"Serial": {"ExtraSerialNumber": "ZZZ999888777"}}
        c["Kernel"]["Quirks"] = {"CustomPciSerialDevice": False}
        self.assert_refused(c, "serial")

    def test_missing_generic(self):
        self.assert_refused({"Kernel": {}})


if __name__ == "__main__":
    unittest.main()
