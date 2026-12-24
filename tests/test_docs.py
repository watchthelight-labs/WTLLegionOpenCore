#!/usr/bin/env python3
# <wtl> project: legion-5-15iax10-opencore | file: tests/test_docs.py | author: watchthelight </wtl>
"""The docs agree with MANIFEST.txt and the config on what is installed and from which day it is."""
import plistlib
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


class DocsCheck(unittest.TestCase):
    def test_manifest_date(self):
        day = re.search(r"\((\d{4}-\d\d-\d\d)\)", read("MANIFEST.txt").splitlines()[0]).group(1)
        said = re.search(r"`MANIFEST\.txt` has the sha256 .*?\((\d{4}-\d\d-\d\d)\)", read("docs/HOW-IT-WORKS.md")).group(1)
        self.assertEqual(said, day)

    def test_update_notes_name_a_kext_of_the_config(self):
        with open(ROOT / "EFI/OC/config.plist", "rb") as f:
            kexts = {Path(k["BundlePath"]).stem for k in plistlib.load(f)["Kernel"]["Add"]}
        line = next(x for x in read("docs/HOW-IT-WORKS.md").splitlines() if x.startswith("- **macOS updates:**"))
        named = re.findall(r"\b(?:Legion|Mtk|WTL)\w+", line)
        self.assertTrue(named)
        for n in named:
            self.assertIn(n, kexts)


if __name__ == "__main__":
    unittest.main()
