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


if __name__ == "__main__":
    unittest.main()
