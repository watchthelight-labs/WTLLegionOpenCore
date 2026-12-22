# <wtl> project: legion-5-15iax10-opencore | file: tests/test_config.py | author: watchthelight </wtl>
"""Static checks of EFI/OC/config.plist against what its comments and the docs say."""
import os
import plistlib
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cpupower_problems(config):
    """LegionCpuPower runs per-core HWP writes at boot unless -legioncpunohwp is set; the released
    kext (0.4.x) can panic in that pass, so an enabled entry needs the argument, and a comment that
    says "off at boot" must be true."""
    entries = [k for k in config["Kernel"]["Add"] if k["BundlePath"] == "LegionCpuPower.kext"]
    boot_args = config["NVRAM"]["Add"]["7C436110-AB2A-4BBB-A880-FE41995C9F82"].get("boot-args", "")
    nohwp = "-legioncpunohwp" in boot_args.split()
    problems = []
    for k in entries:
        if k["Enabled"] and not nohwp:
            problems.append("LegionCpuPower is enabled but boot-args has no -legioncpunohwp")
        if "off at boot" in k["Comment"] and not nohwp:
            problems.append("comment says off at boot but nothing turns it off")
    return problems


def make(enabled=True, comment="x", boot_args="-v"):
    return {"Kernel": {"Add": [{"BundlePath": "LegionCpuPower.kext", "Enabled": enabled, "Comment": comment}]},
            "NVRAM": {"Add": {"7C436110-AB2A-4BBB-A880-FE41995C9F82": {"boot-args": boot_args}}}}


class CpuPowerCheck(unittest.TestCase):
    def test_check_flags_missing_arg(self):
        self.assertEqual(len(cpupower_problems(make())), 1)

    def test_check_flags_false_comment(self):
        self.assertEqual(len(cpupower_problems(make(enabled=False, comment="HWP (off at boot)"))), 1)

    def test_check_accepts_arg(self):
        self.assertEqual(cpupower_problems(make(comment="HWP off at boot", boot_args="-v -legioncpunohwp")), [])

    def test_check_accepts_disabled_entry(self):
        self.assertEqual(cpupower_problems(make(enabled=False)), [])

    def test_check_ignores_arg_inside_other_word(self):
        self.assertEqual(len(cpupower_problems(make(boot_args="x-legioncpunohwp"))), 1)

    def test_published_config(self):
        with open(os.path.join(ROOT, "EFI", "OC", "config.plist"), "rb") as f:
            self.assertEqual(cpupower_problems(plistlib.load(f)), [])


OC_GUID = "7C436110-AB2A-4BBB-A880-FE41995C9F82"
CSR_ALLOW_KERNEL_DEBUGGER = 1 << 3          # bsd/sys/csr.h
KEEP_STORED = {"SystemAudioVolume", "prev-lang:kbd", "run-efi-updater"}     # named in HOW-IT-WORKS


def nvram_problems(config):
    """Add keys that Delete does not list (OpenCore's Add does not replace a stored variable, so an old
    boot-args would win), apart from the three the docs name; and a debugger bit in csr-active-config
    (the docs say there is none, so a panic with 'received 1 ack' says nothing about a dead core)."""
    nv = config["NVRAM"]
    problems = []
    for guid, keys in nv["Add"].items():
        for k in keys:
            if not k.startswith("#") and k not in nv["Delete"].get(guid, []) and k not in KEEP_STORED:
                problems.append(f"{k} is in NVRAM > Add but not in Delete: a stored value would win")
    csr = int.from_bytes(nv["Add"][OC_GUID]["csr-active-config"], "little")
    if csr & CSR_ALLOW_KERNEL_DEBUGGER:
        problems.append(f"csr-active-config {csr:#x} has CSR_ALLOW_KERNEL_DEBUGGER; HOW-IT-WORKS says it has not")
    return problems


def nvram_config(add, delete, csr=0x0A43):
    add = dict(add, **{"csr-active-config": csr.to_bytes(4, "little")})
    return {"NVRAM": {"Add": {OC_GUID: add}, "Delete": {OC_GUID: delete}}}


class NvramCheck(unittest.TestCase):
    def test_published_config(self):
        with open(os.path.join(ROOT, "EFI", "OC", "config.plist"), "rb") as f:
            self.assertEqual(nvram_problems(plistlib.load(f)), [])

    def test_boot_args_missing_from_delete(self):
        c = nvram_config({"boot-args": "-v"}, ["csr-active-config"])
        self.assertEqual(len(nvram_problems(c)), 1)

    def test_kept_keys_and_comment_keys_are_fine(self):
        c = nvram_config({"boot-args": "-v", "run-efi-updater": "No", "#INFO (x)": "y"}, ["boot-args", "csr-active-config"])
        self.assertEqual(nvram_problems(c), [])

    def test_debugger_bit_in_csr(self):
        c = nvram_config({"boot-args": "-v"}, ["boot-args", "csr-active-config"], csr=0x0A4B)
        self.assertEqual(len(nvram_problems(c)), 1)


if __name__ == "__main__":
    unittest.main()
