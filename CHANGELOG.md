# Changelog

## Unreleased

- HOW-IT-WORKS: `MANIFEST.txt` is from 2026-11-12, not 2026-10-17, and the kext to check at a macOS update is WTLWirelessNative (it was MtkWlanNative before 2026-11-10). `tests/test_docs.py` compares both with the manifest and the config.
- HOW-IT-WORKS: a "Test boots" section for `slto_us`, with what the 2 s in a rendezvous panic means and how to use the arg for one test boot. Read from the XNU source, not run on hardware.
- HOW-IT-WORKS: what to check when a Legion has a dead keyboard in Recovery (`_UPC` returning `GUPC (Zero, 0xFF)`), marked as a lead.
- HOW-IT-WORKS: what CpuTscSync does about `IA32_TSC_ADJUST` and the "Non-monotonic time" panic, and a note to keep it when the kext list is cut down.
- HOW-IT-WORKS explains why `boot-args` is in `NVRAM > Delete` (OpenCore's `Add` leaves a stored value alone: `ignored, exists`). A test checks that every `Add` key is in `Delete` except the three named ones.
- HOW-IT-WORKS: `csr-active-config 0x0A43` has no `CSR_ALLOW_KERNEL_DEBUGGER`, so `received 1 ack` and `NMI pending on cpus:` in a panic are no evidence of a dead core. Read from the XNU source, not run on hardware.
- README and HOW-IT-WORKS: a third machine has panicked in LegionCpuPower's per-core pass, this time on 0.4.2. The kext table says which day its versions are from and which two newer ones have booted since.
- HOW-IT-WORKS no longer says that the README blames `ProvideCurrentCpuInfo` for the `EXITBS:START` hang (the README stopped saying so). It now says what is known: the hang was the MADT, a boot without the quirk has not been tried here, and another Arrow Lake-H laptop needed it.
- New `scripts/acpi_ledger.py`: applies `ACPI > Delete` and `ACPI > Patch` of a config to a folder of dumped tables in OpenCore's order and rules (filters, `Limit`, `Skip`, masks, `Count`, patches that see earlier patches) and prints the match count of every entry. It exits 1 when a find does not occur as often as `Count` says, or when the `Delete` rule would not drop the firmware MADT, which would leave it in front of `APIC-legacy.aml`. Tests build the tables themselves, good and drifted ones. Run it after a BIOS update.
- `tests/test_x2apic_to_lapic.py` also covers MADTs with disabled entries that carry the ID `0xFFFFFFFF` (the script already leaves them out) and the shape of the shipped 856-byte table.
- Docs and comments corrected: README no longer says the `EXITBS:START` hang was a missing `ProvideCurrentCpuInfo` or `ForceExitBootServices` (it was the MADT, as HOW-IT-WORKS says); HOW-IT-WORKS names the three NVRAM keys that `Delete` does not list, the stick's one difference, and the two unpublished tools; the `.dsl` headers carry this repo's paths.
- `scripts/dsdt_patches.py` now applies all seven DSDT entries (it skipped the `_PTS` rename) and, with a folder of dumped SSDTs as a third argument, checks that each of the four SSDT finds occurs exactly once across them. Before, five of the eleven entries were never tested, so a BIOS update that changed one would not have been noticed. The patch list and `config.plist` are unchanged.
- `scripts/x2apic_to_lapic.py` stops with a message on a UID of 0xFF, an entry of length 0 or too short, an entry past the end, or a header length that is not the file size. Before, a zero-length entry looped forever and a short file raised IndexError. It reports the disabled entries it leaves out and the `TableLength` for `ACPI > Delete`; `--config` warns when the rule's `TableLength` or `OemTableId` would miss the firmware table after a BIOS update. A dump padded past the header length is refused; cut the padding off first. The output for the shipped MADT is unchanged. The docs say to update the rule.
- `scripts/sanitize_config.py` now searches the whole plist for the real serial, MLB, UUID and ROM (as text, bytes, hex and base64), for UUIDs, MAC addresses and serial number keys, and writes nothing on a hit. Before, its check compared the placeholders with themselves and could not fail, and it only looked at `PlatformInfo > Generic`. It also replaces the identity keys in `DataHub`, `PlatformNVRAM` and `SMBIOS`. New `tests/` folder (`sh tests/run.sh`).
- `config.plist`: boot-args gain `-legioncpunohwp`, and the LegionCpuPower comment now says what happens at boot. The comment said the per-core HWP writes were off at boot, but the kext turns them on unless this argument is set, and the released kext can panic in that pass. README and HOW-IT-WORKS say why. Not run on hardware.

## 2026-11-12

- WTLWireless 0.15.0 in place of 0.14.0 (booted 2026-11-11 on the 26.7.3 developer beta, 25G416). On this laptop's MT7925 nothing changes; the release adds a switched-off MT7927 row. Same three `Kernel > Add` entries, `config.plist` untouched. `MANIFEST.txt` has the new hashes of the kext's six files.

## 2026-11-11

- `EFI/OC/config.plist` refreshed from the live config (it was the one of 2026-10-17). New in it: the three WTLWireless entries in place of MtkWlan and MtkBt, LegionCpuPower, IGPUConsoleRange, the graphical picker (OpenCanopy, `ShowPicker true`, `Timeout 2`, `UIScale 2`), `ScanPolicy 0x301`, two local `Misc > Tools` entries that are not published, and the boot-args `gfxrst=4 -nmintelfboff mtkfe=native mtknativeif=1`. `SSDT-DGPU-ON.aml` and XeGfxBlock are listed but disabled.
- `MANIFEST.txt` regenerated from the EFI partition as it booted on 2026-11-11.
- README and HOW-IT-WORKS follow: kext table in the new load order, picker, drivers and tools.

## 2026-11-10

- README: Wi-Fi and Bluetooth now come from one kext, [WTLWireless](https://github.com/watchthelight-labs/WTLWireless) 0.14.0, with the Wi-Fi menu part and the Bluetooth loader as plugins inside it. It replaced MtkWlan 0.13.0, MtkWlanNative 0.4.17 and MtkBt 0.2.4 on this machine (three `Kernel > Add` entries, the core first). The published `config.plist` is unchanged and still has the older entries.

## 2026-10-27

- `SetApfsTrimTimeout` is 0 now (was -1). APFS no longer trims the free space at mount: the boot scan takes 0 s instead of about 20 s, and the login window comes up 41 s after the root mount instead of 58 s. On macOS 12 and later only 0 (skip) or -1 (default) are honoured.
- README status and kext table brought up to the running versions: Wi-Fi menu through MtkWlan 0.12.1 and MtkWlanNative 0.4.13, MtkBt 0.2.4, LegionCpuProbe 1.1.0, LegionCpuPower 0.4.1, audio through AppleALC `alcid=18`.

## 2026-10-17

- First published state: the EFI and config as they boot macOS Tahoe 26.7.1 and Sequoia 15.8.1 on the Legion 5 15IAX10 (the config that ran boot N-94 of my notebook on 2026-10-17). Includes the shutdown fix (SSDT-FIXSHUTDOWN plus the `_PTS` rename), the four `_UPC` port fixes, the MADT rewrite, the DSDT scope patches, and the kext list for all the drivers in this org.
