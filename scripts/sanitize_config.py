#!/usr/bin/env python3
# <wtl> project: legion-5-15iax10-opencore | file: scripts/sanitize_config.py | author: watchthelight </wtl>
"""Copy an OpenCore config.plist with the machine identity replaced by OpenCore's sample placeholders.

  python3 scripts/sanitize_config.py <live config.plist> <EFI/OC/config.plist>

Replaces SystemSerialNumber, MLB, SystemUUID and ROM in PlatformInfo > Generic, and the same keys
(plus BoardSerialNumber and ChassisSerialNumber) wherever they sit in PlatformInfo > DataHub,
PlatformNVRAM and SMBIOS. Everything else is copied as it is.

Then it searches the whole result for the real values it replaced (as text, as bytes, as hex and as
base64) and for anything else that looks like an identity: a UUID or a MAC address in any string
(boot-args, Comment, DeviceProperties, NVRAM values), a serial number key that is not a placeholder,
and ROM, MLB or system-id under NVRAM > Add. It writes nothing and exits with an error on a hit.
"""
import base64
import plistlib
import re
import sys

PLACEHOLDERS = {
    "SystemSerialNumber": "W00000000001",
    "MLB": "M0000000000000001",
    "SystemUUID": "00000000-0000-0000-0000-000000000000",
    "ROM": bytes.fromhex("112233445566"),
}
# Other keys that carry the same value; they get the placeholder of the key named here.
ALIASES = {"BoardSerialNumber": "SystemSerialNumber", "ChassisSerialNumber": "SystemSerialNumber"}
IDENTITY_DICTS = ("Generic", "DataHub", "PlatformNVRAM", "SMBIOS")
NVRAM_IDENTITY_KEYS = ("ROM", "MLB", "system-id", "SystemUUID")

UUID_RE = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")
MAC_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{2}([:-])[0-9A-Fa-f]{2}(?:\1[0-9A-Fa-f]{2}){4}(?![0-9A-Fa-f])")
MIN_NEEDLE = 6


class Leak(Exception):
    pass


def _placeholder(key):
    return PLACEHOLDERS[ALIASES.get(key, key)]


def _walk(o, path=""):
    """Yield (path, kind, value) for every key ("key") and leaf value ("value") of a plist."""
    if isinstance(o, dict):
        for k, v in o.items():
            yield f"{path}/{k}", "key", k
            yield from _walk(v, f"{path}/{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _walk(v, f"{path}[{i}]")
    else:
        yield path, "value", o


def _needles(value):
    """Byte strings that show a real identity value in any common form."""
    if isinstance(value, str):
        raw = value.encode("utf-8")
        forms = {raw, raw.lower(), raw.upper(), value.replace("-", "").encode().lower()}
    elif isinstance(value, bytes):
        h = value.hex().encode()
        forms = {value, h, h.upper(), base64.b64encode(value),
                 b":".join(h[i:i + 2] for i in range(0, len(h), 2)),
                 b":".join(h[i:i + 2] for i in range(0, len(h), 2)).upper()}
    else:
        return set()
    return {f for f in forms if len(f) >= MIN_NEEDLE}


def _texts(value):
    """The forms in which a leaf can contain an identity: text, raw bytes, base64 and hex of data."""
    if isinstance(value, str):
        return [value.encode("utf-8", "replace").lower()]
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value)
        return [value.lower(), value.hex().encode(), base64.b64encode(value).lower()]
    return []


def sanitize(config):
    """Replace the identity in config (in place). Returns the number of values replaced.
    Raises Leak, with config half changed, when something that looks like an identity is left."""
    pi = config.get("PlatformInfo")
    if not isinstance(pi, dict) or not isinstance(pi.get("Generic"), dict):
        raise Leak("PlatformInfo > Generic is missing")
    originals = set()
    replaced = 0
    for name in IDENTITY_DICTS:
        d = pi.get(name)
        if not isinstance(d, dict):
            continue
        keys = list(PLACEHOLDERS) if name == "Generic" else [k for k in (*PLACEHOLDERS, *ALIASES) if k in d]
        for key in keys:
            if key in d:
                originals |= _needles(d[key])
            d[key] = _placeholder(key)
            replaced += 1
    nvram_add = config.get("NVRAM", {}).get("Add", {})
    for guid, values in nvram_add.items():
        for key in NVRAM_IDENTITY_KEYS:
            if isinstance(values, dict) and key in values:
                raise Leak(f"NVRAM > Add > {guid} > {key} holds an identity; remove it from the source config")
    originals -= {n for k in PLACEHOLDERS for n in _needles(PLACEHOLDERS[k])}
    guid_levels = {f"/NVRAM/{sec}/{g}" for sec in ("Add", "Delete", "LegacySchema") for g in config.get("NVRAM", {}).get(sec, {})}
    allowed_uuids = {PLACEHOLDERS["SystemUUID"]}
    for path, kind, value in _walk(config):
        if kind == "key" and path in guid_levels:
            continue                       # NVRAM GUID names are not identities
        for text in _texts(value):
            for n in originals:
                if n.lower() in text:
                    raise Leak(f"{path}: contains a value of the replaced identity")
        if isinstance(value, bytes):
            text = value.decode("latin-1")
        elif isinstance(value, str):
            text = value
        else:
            text = ""
        for m in UUID_RE.finditer(text):
            if m.group(0).lower() not in allowed_uuids:
                raise Leak(f"{path}: contains a UUID ({m.group(0)[:8]}...)")
        if MAC_RE.search(text):
            raise Leak(f"{path}: contains something that looks like a MAC address")
        last = path.rsplit("/", 1)[-1]
        if kind == "value" and last.lower().endswith("serialnumber") and isinstance(value, (str, bytes)) \
                and value != PLACEHOLDERS["SystemSerialNumber"] and value not in ("", b""):
            raise Leak(f"{path}: a serial number that is not the placeholder")
    return replaced


def main(src, dst):
    with open(src, "rb") as f:
        c = plistlib.load(f)
    try:
        n = sanitize(c)
    except Leak as e:
        sys.exit(f"refusing to write {dst}: {e}")
    with open(dst, "wb") as f:
        plistlib.dump(c, f)
    print(f"wrote {dst}: {n} identity values replaced by placeholders (fill in your own with GenSMBIOS before booting)")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
