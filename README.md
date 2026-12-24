# WTLLegionOpenCore

Renamed from `Legion-5-15IAX10-OpenCore` on 2026-10-31; the EFI layout is unchanged. Old links redirect here.

The OpenCore EFI, ACPI tables and config for running macOS on a Lenovo Legion 5 15IAX10 (machine type 83F0, BIOS S2CN26WW): Intel Core Ultra 9 275HX (Arrow Lake-HX), NVIDIA RTX 5070 Laptop (`10DE:2D18`), Intel iGPU (`8086:7D67`), MediaTek MT7925 Wi-Fi and Bluetooth, Realtek RTL8111 Ethernet, WD SN7100S NVMe, 2560x1600 165 Hz panel. It runs macOS Tahoe 26.7.3 (developer beta 25G416 since 2026-11-10; 26.7.2 25G332 before, which is where the NVIDIA driver was last checked) as my daily system, with macOS Sequoia 15.8.1 also booting from the same EFI. This is the config as it runs here, with the machine identity replaced by placeholders.

Most of the hardware needed its own driver, which is why this org exists. The config ties them together.

## What works

| Part | How | State |
|---|---|---|
| Boot | OpenCore 1.0.8 on its own EFI partition; Comet Lake CPUID spoof, `ProvideCurrentCpuInfo`, a classic MADT in place of the firmware's x2APIC-only one, 11 ACPI patches | boots Tahoe and Sequoia; [WTLLegionCbmrFix](https://github.com/watchthelight-labs/WTLLegionCbmrFix) unloads a firmware driver that otherwise panics macOS |
| Graphics | [WTLNvidiaGfx](https://github.com/watchthelight-labs/WTLNvidiaGfx) (fork of NullMoth's NVIDIA driver) on the RTX 5070 | Metal 3, 2560x1600 at 165 Hz, 115 W (NvGfx 2.6.2-nvgfx.1 fixed the blocks in the Dock blur) |
| Wi-Fi | [WTLWireless](https://github.com/watchthelight-labs/WTLWireless) 0.15.0: one kext, the core and its Wi-Fi menu plugin (before 2026-11-10: MtkWlan + MtkWlanNative) | the Wi-Fi menu works: scans, joins, saves networks and auto-joins at boot (boot-args `mtkfe=native mtknativeif=1`) |
| Bluetooth | the Bluetooth plugin of [WTLWireless](https://github.com/watchthelight-labs/WTLWireless) (MtkBt before 0.14.0) + BlueToolFixup + [WTLLegionBtFix](https://github.com/watchthelight-labs/WTLLegionBtFix) | pairing, LE, AirPods (audio only with the workaround in LegionBtFix) |
| Audio | Tahoe: [WTLAudio](https://github.com/watchthelight-labs/WTLAudio) in `/Library/Extensions` (Tahoe has no AppleHDA); Sequoia: AppleALC 1.9.8 with `alcid=18` (ALC257; injected on both, used on Sequoia) | speakers and volume; microphone detected, jack and HDMI untested |
| Touchpad | VoodooI2C + VoodooI2CHID + [WTLI2CArrowLake](https://github.com/watchthelight-labs/WTLI2CArrowLake) | works, polled (`-vi2c-force-polling`) |
| Keyboard | the ITE 8258 USB controller with [WTLLegionITEKbdFix](https://github.com/watchthelight-labs/WTLLegionITEKbdFix); VoodooPS2 for the PS/2 device the DSDT declares | types; no backlight control; the arrow keys and F-key dome on my unit are hardware faults |
| Ethernet | RealtekRTL8111 | works |
| Battery, EC | VirtualSMC + SMCBatteryManager + ECEnabler, SSDT-EC-USBX | battery shown; the adapter power, charging voltage and temperature look like placeholders ([issue 1](https://github.com/watchthelight-labs/WTLLegionOpenCore/issues/1)) |
| Shut down | SSDT-FIXSHUTDOWN + `_PTS` rename | powers off (before: restarted) |
| CPU | 24 cores, name via RestrictEvents, `ProcessorType 0x0F01` | works; [WTLLegionCpuPower](https://github.com/watchthelight-labs/WTLLegionCpuPower) lifts the hidden power limit and gives every core its own HWP range, with a thermal guard and fan control; the per-core part is off at boot here (`-legioncpunohwp`, see below), so the P-core frequency range stays at XCPM's default |
| Sleep | disabled (`pmset sleep 0 hibernatemode 0 standby 0`) | not supported |
| Webcam, SD, Thunderbolt | USB port enabled for the webcam | untested; macOS lists no Thunderbolt hardware ([issue 2](https://github.com/watchthelight-labs/WTLLegionOpenCore/issues/2)) |

Windows stays on its own ESP and is started with F12 and Windows Boot Manager, never from the OpenCore picker (the Mac SMBIOS would leak into it).

## What is in the EFI

`EFI/OC/config.plist` is the live config with the four identity fields set to OpenCore's sample placeholders. Everything else is as it boots here, including the `DEBUG` logging target (it writes `opencore-*.txt` to the EFI partition; harmless with a RELEASE build). Why each table, patch, quirk and kext is there: [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md).

### ACPI

| Table | What |
|---|---|
| `SSDT-PLUG-ALT.aml` | OpenCorePkg sample: CPU power management plugin on Alder Lake and newer |
| `SSDT-EC-USBX-LAPTOP.aml` | fake EC for macOS and USBX power properties; the real EC stays untouched |
| `SSDT-RTCAWAC.aml` | `STAS = 1` under Darwin: the DSDT's legacy RTC instead of AWAC |
| `APIC-legacy.aml` | the firmware's MADT rewritten with type-0 Local APIC entries (`scripts/x2apic_to_lapic.py`); XNU counts CPUs only from those, and this firmware emits x2APIC entries only, so the kernel saw 0 CPUs and died before the console. The firmware table is deleted |
| `SSDT-DGPU-ON.aml` | listed but disabled, and not included here: a test table from the hybrid graphics work |
| `SSDT-FIXSHUTDOWN.aml` | clears the xHCI controllers' PME enable at S5, so Shut Down powers off instead of restarting; needs the `_PTS` to `ZPTS` rename below |

The `.dsl` sources are in `ACPI/`. The 11 `ACPI > Patch` entries come from `scripts/dsdt_patches.py`, each with its reason: two module-level `If (PCHA != Zero)` blocks turned into scopes (macOS's ACPICA rejected the whole DSDT otherwise), a scope retarget, three `Name` + `Store` pairs turned into methods (sideband and USB port visibility), four `_UPC` fixes in Lenovo's USB table so the keyboard (HS05), Bluetooth (HS14), webcam (HS11) and a USB-A port (HS02) are connectable under macOS, and the `_PTS` rename.

### Kexts (`Kernel > Add`, in load order)

Binaries are not in this repository. Get each from its release page. The versions are the ones of 2026-11-12, the day of the hashes in `MANIFEST.txt`. Two newer ones have booted here since, on 2026-11-26: WTLWireless 0.15.5 and LegionCpuPower 0.4.2.

| Kext | Version | From |
|---|---|---|
| Lilu | 1.7.2 | acidanthera |
| CpuTscSync | 1.1.2 | acidanthera (the first boots panicked with "Non-monotonic time") |
| VirtualSMC, SMCBatteryManager | 1.3.8 | acidanthera |
| WhateverGreen | 1.7.1 | acidanthera (the iGPU stays visible; the firmware sometimes hands the panel to it) |
| RestrictEvents | 1.1.6 | acidanthera (`revpatch=sbvmm,cpuname`) |
| ECEnabler | 1.0.6 | 1Revenger1 |
| NVMeFix | 1.1.3 | acidanthera |
| RealtekRTL8111 | 3.0.4 | Mieze |
| MCEReporterDisabler | 0.5 | plist only |
| LegionITEKbdFix | 1.0.0 | this org |
| VoodooPS2Controller (+ Keyboard, VoodooInput) | 2.3.7 | acidanthera |
| VoodooI2C (+ VoodooGPIO, VoodooI2CServices), VoodooI2CHID | 2.9.1 | VoodooI2C |
| LegionI2CArrowLake | 1.1.0 | this org |
| WTLWireless | 0.15.0 | this org; replaced MtkWlan, MtkWlanNative and MtkBt on 2026-11-10 |
| AMFIPass | 1.4.1 | dortania (lets WindowServer load the ad hoc signed Metal plugin) |
| AppleALC | 1.9.8 | acidanthera (audio on Sequoia, `alcid=18`) |
| LegionCpuProbe | 1.1.0 | this org, read-only MSR probe for the turbo question; optional |
| LegionCpuPower | 0.4.1 | this org, Tahoe only (`MinKernel 25.0.0`, `MaxKernel 25.99.99`) |
| BlueToolFixup | 2.7.2 | acidanthera (BrcmPatchRAM release) |
| LegionBtFix | 0.3.0 | this org, any Tahoe build with the same bluetoothd code, `MinKernel 25.0.0`, `MaxKernel 25.99.99` |
| WTLWireless.kext/Contents/PlugIns/WTLWirelessBt | 0.15.0 | this org, the Bluetooth firmware loader, its own `Kernel > Add` entry |
| WTLWireless.kext/Contents/PlugIns/WTLWirelessNative | 0.15.0 | this org, the Wi-Fi menu part, Tahoe only (`MinKernel 25.0.0`, `MaxKernel 25.99.99`); 0.15.0 was booted on the 26.7.3 developer beta (25G416) |
| IGPUConsoleRange | 0.4 | this org ([WTLHybridGfx](https://github.com/watchthelight-labs/WTLHybridGfx)): gives macOS a console memory range on the Intel GPU when the firmware hands the panel to it |
| XeGfxBlock | 1.1 | listed but disabled; a switch from the Intel graphics tests ([WTLIntelGfx](https://github.com/watchthelight-labs/WTLIntelGfx)), leave it out |

Graphics is NvGfx's installer package, not injected by OpenCore. The published `config.plist` is the live one of 2026-11-11 (30 entries). Its two `Misc > Tools` entries `LegionBootNext.efi` and `LegionProbeBoot.efi` are local helpers that are not published (the first restarts into Windows Boot Manager through the firmware's BootNext, the second into a Linux test stick): remove both entries, or OpenCore will list tools it cannot start.

### Drivers and tools

`OpenRuntime.efi`, `OpenHfsPlus.efi`, `ResetNvramEntry.efi`, `ToggleSipEntry.efi` and `OpenCanopy.efi` (the graphical picker, with `EFI/OC/Resources` from OcBinaryData) from OpenCore 1.0.8; `LegionCbmrFix.efi` 1.0.0 from this org. Tools: `OpenShell.efi`, and the two local helpers named above.

### Settings worth knowing

- `Kernel > Emulate`: `Cpuid1Data` spoofs a Comet Lake CPU (family 6 model 0xA5); XNU rejects the real family 6 model 0xC6.
- `Kernel > Quirks`: `ProvideCurrentCpuInfo` (hybrid CPUs need it; OpenCore's documentation requires it for Alder Lake and newer. The `EXITBS:START` hang of the early boots was the MADT, not a missing quirk), `DisableIoMapper` and `DisableIoMapperMapping` (with AppleVTD on, the NVIDIA driver reads IOMMU addresses from the BARs and refuses the card), `AppleXcpmCfgLock`, `DisableLinkeditJettison`, `PanicNoKextDump`, `PowerTimeoutKernelPanic`, `SetApfsTrimTimeout 0` (skips the TRIM of all free space that APFS runs at every mount; after a resize it took about 20 s of each boot).
- `Booter > Quirks`: `ForceExitBootServices` (a precaution: it retries ExitBootServices with a fresh memory map; the hang it was added for was the MADT), `ResizeAppleGpuBars 0` (the RTX 5070 boots with an 8 GB BAR1; NvGfx resizes it back up itself), `SetupVirtualMap` off, `DevirtualiseMmio` off, the usual rest on.
- `UEFI > Quirks`: `ReleaseUsbOwnership`, `RequestBootVarRouting`, `ResizeGpuBars -1`.
- `Misc > Boot`: the graphical picker (`ShowPicker true`, `PickerMode External` with OpenCanopy and the GoldenGate icons, `Timeout 2`, `UEFI > Output > UIScale 2` for the 2560x1600 panel), `LauncherOption Full` so OpenCore stays first in the firmware boot order. Until 2026-10-23 there was no picker (`ShowPicker false`, `Timeout 0`).
- `Misc > Security`: `SecureBootModel Disabled`, `Vault Optional`, `ScanPolicy 0x301` (only APFS and HFS+ volumes are scanned, so the Windows ESP is never a picker entry).
- `NVRAM`: `csr-active-config 0x0A43` (unsigned and unapproved kexts, for NvGfx and VoodooHDA), `WriteFlash false`, the two BlueToolFixup keys, `revcpuname` for the CPU name.
- `PlatformInfo`: `MacBookPro16,1`, `ProcessorType 0x0F01` (the Comet Lake spoof makes OpenCore pick a type macOS cannot name with 24 cores).
- `boot-args`: `-v keepsyms=1 debug=0x100` (a panic stays on screen), `-vi2c-force-polling`, `revpatch=sbvmm,cpuname revcpu=1`, the NvGfx set (`nvfb=1 nvaccel=1 nvfbheads=4 -nvkmsnosmooth -nvaccelnoheadless nvrmacpibl=1 nvrmphysctl=1 nvrmnvpcf=1 nvrmtgp=1 nvfbhidpi=1 nvrmdiag=1`), the AMFI relaxations NvGfx's plugin needs (`amfi_get_out_of_my_way=0x1 amfi=0x80 ipc_control_port_options=0`), and `alcid=18` for AppleALC.
- `boot-args` added since the first publication: `gfxrst=4` (stops WhateverGreen from copying the boot console into a new framebuffer when the panel is on the Intel GPU), `-nmintelfboff` (keeps the NVIDIA package's Intel framebuffer kext from starting at boot) and `mtkfe=native mtknativeif=1` (WTLWireless: the macOS Wi-Fi menu front end).
- `-legioncpunohwp` keeps LegionCpuPower from writing a HWP range to every core at boot. That write runs on all cores with interrupts off, and three machines have panicked with a core that did not answer such a call: a tester's ThinkBook on 0.4.1 (three `mp_kdp_enter() timed-out` panics, [issue 1 of WTLLegionCpuPower](https://github.com/watchthelight-labs/WTLLegionCpuPower/issues/1)), a Legion Pro 5 16IAX10 on 0.4.2 after two hours idle ([pull request 3](https://github.com/watchthelight-labs/WTLLegionCpuPower/pull/3)), and the maintainer's Legion, where the kext is only one suspect next to the XeGfx kexts and heavy disk reads. What stalls the core is not known. The power-limit part and the fan control still run; the P-core frequency range goes back to XCPM's default until the per-core part is switched on. Remove the argument only after a fixed kext is released; `sudo sysctl debug.legioncpu.hwp=1` turns the per-core part on for a test.

## BIOS

Secure Boot off (OpenCore and the drivers are unsigned). The panel can be driven by either GPU and the firmware changes its mind between boots; NvGfx handles the NVIDIA case, WhateverGreen keeps the iGPU usable for the other. Legion Space on Windows was set to GPU Working Mode dGPU, Performance profile. Resizable BAR stays on.

## Using it

1. Read the [OpenCore install guide](https://dortania.github.io/OpenCore-Install-Guide/) first; this repository replaces the "build your EFI" part for this laptop, nothing else.
2. Build `EFI/OC/Kexts/` from the table above, `EFI/OC/Drivers/` and `EFI/BOOT/BOOTx64.efi` from OpenCore 1.0.8 (DEBUG if you want the logs) and LegionCbmrFix. `MANIFEST.txt` lists the sha256 of every file on my EFI partition, so you can check yours against it.
3. Generate your own identity with GenSMBIOS for `MacBookPro16,1` and put it in `PlatformInfo > Generic` (the four placeholder fields). Do not boot with the placeholders.
4. Boot from USB (F12), install, then copy the EFI to its own partition. The Windows ESP on this laptop is 200 MiB and holds a custom boot shim, so I made a second EFI partition for OpenCore and let `LauncherOption Full` register it first in the firmware boot order.
5. After the first desktop: `sudo pmset -a sleep 0 hibernatemode 0 disksleep 0 standby 0`, then the NvGfx package, VoodooHDA, and `mtkwifi` from the driver repos.

Rollback: F12 and pick the USB stick with a known-good copy of this EFI. Nothing here writes to firmware NVRAM.

## Scripts

- `scripts/dsdt_patches.py`: the patch list with reasons, and a tester that applies the seven DSDT entries (including the `_PTS` rename) to a dumped DSDT so you can load the result in `acpiexec` before booting. Give it the folder with the dumped SSDTs as a third argument and it also checks that each of the four SSDT finds occurs exactly once in all of them. It stops on any find that does not occur exactly once.
- `scripts/acpi_ledger.py`: reads `config.plist` and a folder of dumped firmware tables and does what OpenCore does with `ACPI > Delete` and `ACPI > Patch`, in its order. It prints one line per entry with the number of matches, like OpenCore's `replaced N of M`, and exits 1 if a find does not occur as often as `Count` says, or if the `Delete` rule misses the MADT, which would leave the firmware table in front of `APIC-legacy.aml`. Run it on fresh dumps after a BIOS update.
- `scripts/x2apic_to_lapic.py`: builds `APIC-legacy.aml` from the firmware MADT, and prints the `TableLength` that the `ACPI > Delete` rule needs (`--config` checks it).
- `scripts/sanitize_config.py`: what produced `EFI/OC/config.plist` from the live one. It replaces the identity in `PlatformInfo`, then searches the whole result for the real values, for UUIDs, MAC addresses and serial numbers, and writes nothing if it finds one.
- `tests/run.sh`: host tests for the config and the four scripts (python3 only).

## Credits

acidanthera (OpenCore, Lilu and the kexts above), Dortania (the guides and the shutdown fix pattern, RehabMan's FixShutdown), VoodooI2C, Mieze, 1Revenger1, NullMoth Systems (the NVIDIA driver NvGfx forks), the Clover team (VoodooHDA), thanhnndev (itlmt7925, the first MT7925 driver for macOS), saspol ([UltraWake](https://github.com/saspol/UltraWake), the Arrow Lake GPE 0x6B/0x6E self-wake analysis we will follow when sleep is turned on), johnfanv2 and the [LenovoLegionLinux](https://github.com/johnfanv2/LenovoLegionLinux) contributors (the S2CN EC and WMI fan map, and since v0.1.9 a fan-level write through WMI validated on a sibling model with BIOS S2CN26WW; not tried here), KSLengYu ([LegionECMode](https://github.com/KSLengYu/LegionECMode-kext): the `_SB.GZFD.WMAA` power-mode call on a Legion 5 Pro 2025, read as a reference).

## Licence

The `.dsl` sources, scripts and config in this repository are ISC (`LICENSE`). `SSDT-PLUG-ALT.aml` is compiled from OpenCorePkg's sample (BSD-3-Clause).
