# How this EFI works

This is the reasoning behind `EFI/OC/config.plist`, written so I can answer "why is this set" for any line of it. Everything below is what the published config does. Where the README says something different, this file follows the config and says so.

## Boot chain

The laptop has two EFI partitions on the internal NVMe. The first one (200 MiB) belongs to Windows and holds Windows Boot Manager plus a custom shim; OpenCore never touches it. The second is a separate FAT32 partition made for OpenCore, and this repository is its `EFI` folder.

1. The Lenovo firmware starts whatever is first in its boot order. `Misc > Boot > LauncherOption Full` makes OpenCore add its own firmware boot entry and keep it first, so that is OpenCore (`EFI/BOOT/BOOTx64.efi` then `EFI/OC/OpenCore.efi`).
2. OpenCore loads its drivers from `UEFI > Drivers`: `OpenRuntime.efi` (needed by the Booter quirks and the NVRAM handling), `OpenHfsPlus.efi` (to read the HFS+ installer and recovery volumes), `ResetNvramEntry.efi` and `ToggleSipEntry.efi` (two picker entries), `OpenCanopy.efi` (the graphical picker), and `LegionCbmrFix.efi`. The last one is from this org: the Lenovo BIOS loads Microsoft's cloud recovery driver (`cbmr_driver.efi`) at 0x180000000 on every boot and macOS later panics on its pages, so the driver unloads that image and reserves its range before macOS starts.
3. OpenCore shows its graphical picker (`ShowPicker true`, `PickerMode External`, OpenCanopy) for two seconds (`Timeout 2`) and then boots the default entry, the one Startup Disk sets. Until 2026-10-23 the config had no picker (`ShowPicker false`, `Timeout 0`, Option or Esc to get the text one).
4. boot.efi loads the kernel collection, OpenCore applies the kernel patches and kext injections described below, and ExitBootServices hands the machine to XNU.

Windows is started from the firmware menu (F12, Windows Boot Manager), never through OpenCore, because OpenCore would hand it the Mac SMBIOS.

A USB stick with a known-good copy of the same EFI is the rescue path: F12, pick the stick. The stick's copy differs in one place, `LauncherOption Disabled`, so booting from it does not register the stick in the firmware boot order. It shows the picker like the internal copy.

## ACPI

### Tables added

| Table | What it does | Why |
|---|---|---|
| `SSDT-PLUG-ALT.aml` | OpenCorePkg's sample, unchanged: 64 `Processor` objects `CP00` to `CP3F` under `\_SB`, visible only to Darwin, with `plugin-type = 1` on `CP00` | Arrow Lake declares its CPUs as `Device (ACPI0007)`. macOS wants `Processor` objects, and the plugin type loads the XCPM power management plugin |
| `SSDT-EC-USBX-LAPTOP.aml` | a device named `EC` (`_HID "ACID0001"`) under `\_SB.PC00.LPCB`, plus `\_SB.USBX` with the four USB sleep and wake power values; both Darwin only | macOS expects a device called `EC`. The real controller is `EC0` and stays untouched, as Dortania advises for laptops; a fake one with a harmless ID satisfies the check without touching the real embedded controller |
| `SSDT-RTCAWAC.aml` | an `_INI` at the root that sets `STAS = 1` under Darwin | The DSDT has both an AWAC clock and a legacy `PNP0B00` RTC, gated by `STAS`. With 1, AWAC turns off and the DSDT's own RTC turns on, which `AppleRTC` can use. An earlier version added a second RTC device as well, which duplicated the DSDT one and gave wrong years |
| `APIC-legacy.aml` | a replacement MADT: 24 type-0 Local APIC entries, the IOAPIC and the two interrupt source overrides copied as they are, and one type-4 Local APIC NMI entry for all CPUs | see below |
| `SSDT-FIXSHUTDOWN.aml` | a new `_PTS` that calls the firmware one (renamed to `ZPTS`), then, under Darwin and only for S5, clears PME enable on both xHCI controllers (`\_SB.PC02.XHCI` and `\_SB.PC00.TXHC`) | Without it Apple menu Shut Down came back as a restart: a controller still had PME enabled at S5 and woke the machine straight up. macOS does not clear it, Windows and Linux do. The pattern is RehabMan's FixShutdown from Dortania's post-install guide, extended to both controllers |

`SSDT-FIXSHUTDOWN` and the `_PTS` rename only work as a pair. With the rename alone the OS has no `_PTS`; with the table alone it fails to load because `ZPTS` does not exist.

### The MADT rewrite

This was the first real wall. Every early boot stopped right after `EXITBS:START` with no kernel output at all, whatever Booter quirk I changed. The cause is in XNU: it counts CPUs only from MADT type-0 (Processor Local APIC) entries (`acpi_count_enabled_logical_processors` in `osfmk/i386/acpi.c`). This firmware writes only type-9 (x2APIC) entries, 48 of them, so XNU found zero CPUs and panicked in per-CPU setup before the console existed.

`scripts/x2apic_to_lapic.py` reads the firmware MADT and writes one type-0 entry for each enabled type-9 entry, in firmware order, with Processor ID = the x2APIC UID and APIC ID = the x2APIC ID (it refuses if an ID or UID is 0xFF or more, if an entry is malformed, or if the header length is not the file size, so a dump padded past the table needs its padding cut off first). The table header keeps the firmware's OEM IDs (`LENOVO`, `CB-01`). `ACPI > Delete` drops the firmware table by signature `APIC` and OEM table ID `CB-01`, and `ACPI > Add` puts the rewritten one in its place. The next boot ran about 10 seconds into the kernel and registered all 24 CPUs. If a BIOS update changes the MADT, the table has to be rebuilt from a new dump, and the `TableLength` of the `ACPI > Delete` rule (856 for the October firmware) has to follow, or the firmware table is not dropped and two MADTs are present: the silent hang comes back. The script prints the length to use, and `--config EFI/OC/config.plist` warns when the rule's `TableLength` or `OemTableId` does not match. `TableLength 0` matches any length.

### The 11 patches

All of them come from `scripts/dsdt_patches.py`, which also applies the DSDT ones (with the `_PTS` rename) to a dumped DSDT so the result can be loaded in `acpiexec` before a boot, and, given a folder of dumped SSDTs, checks that each SSDT find occurs once across them. The ACPICA to test against is 20160930, the version inside macOS's `AppleACPIPlatform`. Each find string occurs exactly once, so every entry has `Count 1`, and each replacement has the same length as the original.

- **Two `If (PCHA != Zero)` blocks become scopes.** The PCH PCIe root `Device (PC02)` and a root-level block with `MNVB` and `Scope (_SB.PC02)` sit inside module-level `If` statements. ACPICA 20160930 runs those only after the table has loaded, so every later `Scope (_SB.PC02...)` failed and macOS rejected the whole DSDT. The symptom was a silent hang after a `\_SB.UBTC._CRS AE_NOT_FOUND` error. The patch turns each `If` into a `Scope` of the same length, padded with `Noop`.
- **`Scope (PC02.I2C0)` is retargeted to `PC00.LPCB`.** `I2C0` is defined in an SSDT that loads after the DSDT, so the scope did not resolve. The only thing inside it is `TCON`, which macOS does not use.
- **Three `Name` + `Store` pairs become methods.** The same old ACPICA never runs a bare `Store` in a `Device` body, so those names stayed 0 under macOS. `SBRG = 0` in `PC00.SBSC` and `PC02.SBPC` sent every sideband register access, including the xHCI `_PS0` and `_PS3`, to low RAM. `PU2C = 0` in `PC02.XHCI` skipped every `If (One <= PU2C) { Device (HSxx) }`, so the USB ports had no ACPI nodes. Each patch replaces the name with a method that returns the source value when it is called.
- **Four `_UPC` fixes in Lenovo's USB table (SSDT-22).** HS05 (the internal ITE keyboard), HS14 (MT7925 Bluetooth), HS11 (webcam) and HS02 (a USB-A port) return `GUPC (Zero, 0xFF)`: not connectable. Windows ignores that; macOS turns the port off. The patch changes the first argument to `One`. That makes 13 ports on `PC02.XHCI`, under the 15-port limit, so no port limit patch is needed. If a Legion of this family has a dead keyboard in Recovery, look for the same thing first: dump and disassemble the USB SSDT and search for `GUPC (Zero, 0xFF)` in the `_UPC` of the keyboard's port. One owner reports that both keyboards are dead in Recovery with a stick that does nothing about `_UPC` ([nullmoth/1401 issue 41](https://github.com/nullmoth/1401/issues/41)). That fits, but nobody has dumped that machine's table, so it is a lead and not a result. `acpi_ledger.py` counts the four finds in a dump.
- **`_PTS` to `ZPTS`** for the shutdown fix above. The find is the name plus the argument count byte (`_PTS` then `01`), so the `"_PTS="` debug strings in the DSDT are not hit.

`ACPI > Quirks` are all off except `ResetLogoStatus`.

## Booter quirks

| Quirk | Value | Why |
|---|---|---|
| `ForceExitBootServices` | true | It retries ExitBootServices with a fresh memory map if the firmware changed it in between. It went in during the `EXITBS:START` hunt and stayed. That hang turned out to be the MADT, so this quirk is a precaution here, not a proven fix |
| `SetupVirtualMap` | false | Dortania's list for firmware from 2020 on, where it can hang at ExitBootServices |
| `DevirtualiseMmio` | false | leaves all firmware MMIO regions mapped for runtime services; `MmioWhitelist` is empty |
| `ResizeAppleGpuBars` | 0 | Resizable BAR stays on in the BIOS and the RTX 5070 comes up with an 8 GB BAR1. 0 makes OpenCore report the BARs to macOS as 1 MB (the value is a power of two in MB); NvGfx resizes BAR1 itself later |
| `RebuildAppleMemoryMap`, `SyncRuntimePermissions`, `ProtectUefiServices`, `ProvideCustomSlide`, `EnableSafeModeSlide`, `AvoidRuntimeDefrag`, `FixupAppleEfiImages` | true | the usual set for current Intel firmware |

## Kernel

### CPU

- `Emulate > Cpuid1Data` is `55 06 0A 00` with mask `FF FF FF FF` on EAX only. That reports CPUID leaf 1 EAX as `0x000A0655`: family 6, model 0xA5, stepping 5, a Comet Lake. XNU rejects the real family 6 model 0xC6 (Arrow Lake-HX); the Comet Lake value is the usual spoof for Intel CPUs newer than macOS knows.
- `ProvideCurrentCpuInfo` makes OpenCore patch the kernel with the real core and thread count (MSR 0x35, 24 cores and 24 threads here), the TSC frequency and the bus frequency, which XNU cannot work out on a hybrid CPU. OpenCore's documentation requires it for Alder Lake and newer. The early boots hung at `EXITBS:START` before any kernel output; that hang was the MADT (see above), and this quirk on its own did not change it. Whether this laptop would boot without the quirk now that the MADT is rewritten has not been tried. On another Arrow Lake-H laptop the kernel panicked in `x86_validate_topology` until the quirk was on ([nullmoth/1401 issue 58](https://github.com/nullmoth/1401/issues/58)), so it stays.
- `AppleXcpmCfgLock` patches XCPM so it does not write MSR 0xE2, which panics when the firmware has CFG lock set.
- `PlatformInfo > Generic > ProcessorType` is `0x0F01`. With the Comet Lake spoof, OpenCore's automatic choice was a type that macOS names "Unknown" with 24 cores. 0x0F01 shows as a Xeon W, which RestrictEvents (`revpatch=cpuname`, NVRAM `revcpuname`) then renames to the real name.
- `CpuTscSync` (kext) syncs the TSC across cores. The first boot that reached the kernel panicked with "Non-monotonic time" in `AppleACPICPU::start`; the firmware leaves a non-zero `IA32_TSC_ADJUST`. OpenCore prints it as `OCCPU: TSC Adjust`; on this laptop it is not zero, and the firmware does not clear it. XNU does not clear it either. CpuTscSync writes 0 to it on every CPU, once at start and again after wake (`mp_rendezvous_no_intrs`, acidanthera/CpuTscSync 17db149). Keep it when you cut the kext list down to find a fault. The same panic on a Legion with an i9-13900HX went away with the same kext ([nullmoth/1401 issue 69](https://github.com/nullmoth/1401/issues/69)). A 255HX laptop in [issue 211](https://github.com/nullmoth/1401/issues/211) shows a TSC adjust of the same kind and its test kext list had no CpuTscSync; nobody has shown yet that the kext fixes that machine.

### Memory and devices

- `DisableIoMapper` and `DisableIoMapperMapping` (both true): with AppleVTD active, the NVIDIA driver saw IOMMU-translated addresses in the BARs and refused the card. With VT-d hidden from macOS, the RTX 5070 initialises.
- `DisableLinkeditJettison`: Lilu and its plugins need the kernel's `__LINKEDIT` after boot.
- `PanicNoKextDump` and `PowerTimeoutKernelPanic`: a panic shows its backtrace instead of a long kext list, and a driver that stalls a power change gets a log line instead of a panic.
- `SetApfsTrimTimeout 0`: APFS skips the trim of all free space at mount. After a partition resize that trim took about 20 s of every boot.
- `Scheme`: `KernelCache Auto`, `FuzzyMatch true`, no custom kernel. `Kernel > Patch`, `Block` and `Force` are empty.

### Kexts, in load order

OpenCore injects the kexts in the order of `Kernel > Add`, and a kext has to come after everything it links against.

| # | Kext | What it is for |
|---|---|---|
| 0 | Lilu | patching framework; everything with a Lilu dependency comes after it |
| 1 | CpuTscSync | TSC sync, see above |
| 2, 3 | VirtualSMC, SMCBatteryManager | an SMC for macOS; battery through the ACPI battery methods |
| 4 | WhateverGreen | keeps the Intel iGPU usable when the firmware hands the panel to it (see the GPU section) |
| 5 | RestrictEvents | `revpatch=sbvmm,cpuname`: software updates with a non-Mac model, and the CPU name |
| 6 | ECEnabler | lets SMCBatteryManager read the EC's multi-byte battery fields |
| 7 | NVMeFix | power management for the WD SN7100S |
| 8 | RealtekRTL8111 | Ethernet |
| 9 | MCEReporterDisabler | plist only: keeps Apple's machine-check reporter from attaching; it came in with the first config, following OpCore-Simplify's choice for this kind of CPU |
| 10 | LegionITEKbdFix | plist only: keeps Apple's HID driver off interface 1 of the ITE keyboard (`048D:C195`, the HID LampArray interface); part of the set that got the internal keyboard typing |
| 11 to 13 | VoodooPS2Controller, its Keyboard plugin, VoodooInput | the PS/2 keyboard device the DSDT declares; VoodooInput is the shared input layer, loaded once from here |
| 14, 15 | VoodooGPIO, VoodooI2CServices | VoodooI2C's own plugins, loaded first because VoodooI2C links against them |
| 16 | VoodooI2C | I2C bus driver for the touchpad (`ELAN06FA` on `PC02.I2C1`, `8086:7F4D`). Its bundled VoodooInput is not loaded, because two copies would collide |
| 17 | VoodooI2CHID | HID over I2C |
| 18 | LegionI2CArrowLake | plist only: a VoodooI2C personality for the Arrow Lake-HX I2C IDs with the Ice Lake timing values, so it comes after VoodooI2C |
| 19 | WTLWireless | MT7925 Wi-Fi: the core of the one MediaTek kext (PCI driver, firmware, Ethernet-style fallback port). Its two plugins have their own entries further down |
| 20 | AMFIPass | lets WindowServer load NvGfx's ad hoc signed Metal plugin |
| 21 | AppleALC | ALC257 audio on Sequoia (`alcid=18`); it loads on Tahoe too, but Tahoe has no AppleHDA and uses VoodooHDA from `/Library/Extensions` |
| 22 | LegionCpuProbe | read-only CPU power probe; optional |
| 23 | LegionCpuPower | lifts the firmware's hidden CPU power limit and sets a HWP range per core (the per-core part is off at boot, see `-legioncpunohwp` below); `MinKernel 25.0.0`, `MaxKernel 25.99.99` |
| 24 | BlueToolFixup | lets `bluetoothd` accept a non-Apple controller |
| 25 | LegionBtFix | patches `bluetoothd` on Tahoe; `MinKernel 25.0.0`, `MaxKernel 25.99.99`, so Sequoia never loads it |
| 26 | WTLWirelessBt (plugin inside WTLWireless.kext) | loads the MT7925 Bluetooth firmware so `bluetoothd` finds a working controller; it links nothing from the Wi-Fi core |
| 27 | WTLWirelessNative (plugin inside WTLWireless.kext) | the macOS Wi-Fi menu front end; it links against the core, so it comes after entry 19; `MinKernel 25.0.0`, `MaxKernel 25.99.99`, and it steps aside on a macOS build it has no ABI record for |
| 28 | IGPUConsoleRange | gives macOS a console memory range on the Intel GPU for the boots where the firmware hands the panel to it |
| 29 | XeGfxBlock | disabled; a switch from the Intel graphics tests |

The graphics driver is not here. NvGfx is installed from its own package into the system, not injected by OpenCore.

The published config is the live one of 2026-11-11, so this table and the README's kext table describe the same 30 entries. Two `Misc > Tools` entries, `LegionBootNext.efi` and `LegionProbeBoot.efi`, point at local helpers that are not published; remove them or OpenCore lists tools it cannot start. The boot-args `mtkfe=native mtknativeif=1` select the Wi-Fi menu front end of WTLWireless.

## NVRAM, security and SMBIOS

- `boot-args`: `-v keepsyms=1 debug=0x100` (verbose boot, and a panic stays on screen with symbols), `-vi2c-force-polling` (VoodooGPIO has no Arrow Lake GPIO data, so the touchpad is polled instead of using its interrupt pin), `revpatch=sbvmm,cpuname revcpu=1` for RestrictEvents, the NvGfx set (`nvfb=1 nvaccel=1 nvfbheads=4 -nvkmsnosmooth -nvaccelnoheadless nvrmacpibl=1 nvrmphysctl=1 nvrmnvpcf=1 nvrmtgp=1 nvfbhidpi=1 nvrmdiag=1`, documented in NvGfx), the AMFI settings its plugin needs (`amfi_get_out_of_my_way=0x1 amfi=0x80 ipc_control_port_options=0`), and `alcid=18`.
- `-legioncpunohwp` turns off LegionCpuPower's per-core HWP writes at boot. They run on every core with interrupts off, and three machines have panicked with a core that did not answer such a call: a tester's ThinkBook on 0.4.1 (three `mp_kdp_enter() timed-out` panics, WTLLegionCpuPower issue 1), a Legion Pro 5 16IAX10 on 0.4.2 after two hours idle (WTLLegionCpuPower pull request 3) and the maintainer's Legion, where the kext is one suspect among several. What stalls the core is not known. The power limit part and the fan control still work; the P-core frequency range goes back to XCPM's default until the per-core part is switched on. `sudo sysctl debug.legioncpu.hwp=1` turns the per-core part on at run time. Remove the argument only after a fixed kext is released.
- `csr-active-config` is `0x0A43`: untrusted kexts, unrestricted file system, unrestricted NVRAM, unapproved kexts and unauthenticated root. NvGfx and VoodooHDA live in the system, not in OpenCore, and need the kext bits. Bit 3 (`CSR_ALLOW_KERNEL_DEBUGGER`, 0x8) is not set. With it clear, XNU keeps `panicDebugging` off whatever `debug=` says (`kernel_debugging_restricted()` in `osfmk/kern/debug.c`), and in a panic every CPU that receives the NMI spins without acknowledging it (`NMIInterruptHandler` in `osfmk/i386/mp.c`). So a panic text such as `expected 24 acks but received 1` followed by `NMI pending on cpus:` and all the other CPUs is what this config should print for any stalled rendezvous. It does not show that one core is dead or which one is stuck. This comes from reading the XNU source; it has not been checked on this laptop. Setting the bit would weaken SIP, so it is left alone.
- `NVRAM > Delete` lists the keys that `Add` sets, apart from `SystemAudioVolume`, `prev-lang:kbd` and `run-efi-updater`, so the config's values replace the stored ones at each boot; for those three a value that is already stored wins. `WriteFlash false` means those values are set for the boot only and not written into the firmware's variable store.
  The `Delete` entry for `boot-args` matters. OpenCore's `Add` does not replace a variable that is already stored (`LegacyOverwrite` is false here): it logs `OCVAR: Setting NVRAM ...:boot-args - ignored, exists`, and the old value stays. A config without `boot-args` in `Delete` would keep the first arguments it ever booted with, including flags that were removed since. One reporter of [nullmoth/1401](https://github.com/nullmoth/1401/issues/211) lost several test rounds to this, and another had a stale `-wegnoigpu` in the stored value ([issue 58](https://github.com/nullmoth/1401/issues/58)). `tests/test_config.py` checks that every `Add` key is in `Delete`, apart from the three above.
- `UEFI > Quirks > RequestBootVarRouting` keeps macOS's Startup Disk writes in OpenCore's own GUID, so macOS cannot rearrange the firmware boot order. `ReleaseUsbOwnership` takes the xHCI controllers from the firmware's legacy USB handling. `ResizeGpuBars -1` leaves the BAR sizes as the firmware set them.
- `Misc > Security`: `SecureBootModel Disabled` (Secure Boot is off in the BIOS; OpenCore and the drivers are unsigned), `Vault Optional`, `ScanPolicy 0x301` (file system lock on, APFS and HFS+ allowed, no device filter), `DmgLoading Signed`, `BlacklistAppleUpdate true` (with `run-efi-updater No`, macOS updates never try to flash Apple firmware).
- `Misc > Debug`: `Target 67` writes the OpenCore log to `opencore-*.txt` on the EFI partition and shows warnings and errors on screen (`DisplayLevel` 0x80000002). The file is useful with a DEBUG build of OpenCore and harmless with a RELEASE one.
- `PlatformInfo`: `MacBookPro16,1`, `UpdateSMBIOSMode Create`, `SpoofVendor true`. The four identity fields carry OpenCore's sample placeholders, written by `scripts/sanitize_config.py`, which refuses to write if the real values, a UUID or a MAC address are still anywhere in the file; generate your own with GenSMBIOS before the first boot.

## Discrete or Hybrid

The BIOS GPU mode decides which GPU drives the internal panel, and the firmware does not always keep the same one between boots. The OpenCore log tells which one it got: `Current FB at 0x6000000000` is the RTX 5070, `Current FB at 0x70800000` is the Intel iGPU.

- **Discrete:** the panel is on the RTX 5070 and NvGfx drives it with Metal. This config is set up for that case: the NvGfx boot-args, `ResizeAppleGpuBars 0`, the IOMMU quirks and AMFIPass are all there for it.
- **Hybrid:** the panel is on the iGPU (`8086:7D67`), and macOS has no accelerated driver for it. This config does not load one; the Intel work is in [WTLIntelGfx](https://github.com/watchthelight-labs/WTLIntelGfx). The config makes sure macOS at least keeps the iGPU: there is no `-wegnoigpu`, and WhateverGreen is loaded. An early config had `-wegnoigpu`, and on a Hybrid boot WindowServer found no framebuffer at all and stayed on the verbose console.

Nothing in the config changes between the two modes. The same EFI boots both, and the result depends on the BIOS setting. For a daily system, set Discrete in the BIOS.

## Test boots

- `slto_us=<microseconds>` is a boot-arg for one test boot. It is not in the config. It sets XNU's spinlock timeout (`ml_init_lock_timeout` in `osfmk/i386/machine_routines.c`; the default is 0.5 s on a release kernel). The wait for the other CPUs in `mp_rendezvous` is 4 times that value with serial output off, 16 times with it on (`mp_spin_timeout` in `osfmk/i386/mp.c`). A panic that says `mp_rv_action() entry: 23 of 24 responses` therefore shows the timeout, 2 s by default. It does not show how long the core was stuck. A test boot with `slto_us=2000000` (an 8 s wait) tells the two cases apart: if the same stall still panics, the core was away for more than 8 s; if the machine only stalls and goes on, it was late. The value also stretches every other spinlock timeout, so take it out again after the test. This is read from the XNU source and has not been run on this laptop.

## Updates and rollback

- **A kext or driver:** keep the old bundle next to the new one (renamed, for example `MtkWlan.kext.bak`), copy the new one into `EFI/OC/Kexts`, and boot. If a new kext needs a `Kernel > Add` entry, add it in its place in the load order and run `ocvalidate` from the same OpenCore release.
- **OpenCore itself:** replace `BOOTx64.efi`, `OpenCore.efi` and the four OpenCore drivers from one release together, then `ocvalidate` the config against that release's schema.
- **The stick:** only a config that has booted from the internal partition is copied to the stick (rsync of the whole `EFI` folder), and then the stick's `LauncherOption` is set back to `Disabled` as described above.
- **macOS updates:** most kexts here do not care. Two do: LegionBtFix patches specific `bluetoothd` code and is limited to Darwin 25, and WTLWirelessNative, the Wi-Fi menu part of WTLWireless, checks the build it runs on. Both were checked on 26.7.2 (25G332) before being released for it.
- **Rollback:** F12 and the stick. It boots the same macOS volume with the last known-good EFI, and from there the internal EFI partition can be mounted (`diskutil mount`) and the `.bak` copy put back.
- **ACPI after a BIOS update:** the MADT has to be rebuilt with `x2apic_to_lapic.py` from a fresh dump (and `ACPI > Delete > TableLength` set to the length it prints; pass `--config` to check it), and `dsdt_patches.py` run against the new DSDT and SSDTs. A find that no longer occurs exactly once means the table changed and that patch needs a new look.
  `acpi_ledger.py config.plist FOLDER` does the same check for all entries at once, the way OpenCore applies them: it counts each find in the dumped tables, and it tells you when the `Delete` rule would miss the MADT. That case is silent in OpenCore (it logs `Failed to drop ACPI`), `ACPI > Add` only appends, and XNU uses the first MADT in the XSDT, so the firmware table would win and the boot would stop after `EXITBS:START` again.

`MANIFEST.txt` has the sha256 of every file on the EFI partition this config was taken from (2026-11-12), apart from `config.plist` and the logs.
