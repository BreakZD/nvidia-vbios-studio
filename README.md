**English** | [한국어](README_ko.md)

# NVIDIA VBIOS Studio v0.5

A **multi-generation NVIDIA VBIOS extractor, universal read-only ROM inspector, GB20x flashless VBIOS editor, safe registry loader, and post-reboot verifier** desktop application covering **GTX 10-series (Pascal) through future RTX 60-series+**.

> **Safety Notice:** Modified/unsigned VBIOS ROMs are strictly limited to the **Flashless Registry Override** (`vbios` `REG_BINARY`). Direct SPI flashing via `nvflash64` is only unlocked for **intact, officially signed NVIDIA ROMs** using official `--auto` mode with **zero signature bypass** (`-6`/`-5`/`-4`/`--protectoff`/`--overridesub`/`--overrideid` are never used) and a mandatory pre-flash SPI backup (`--save`).

---

## GPU Generation Compatibility Matrix

| Generation / Series | Family ID | ROM Extract (`NvAPI` / `nvflash64 --save`) | ROM Inspect (PCIR/NPDS/BIT) | Native Edit | Flashless Registry Load |
| --- | --- | :---: | :---: | :---: | :---: |
| GTX 900 (Maxwell) | `GM20x` | Supported | Supported | Read-Only Inspector | Unsupported (Turing+ required) |
| GTX 10-series (Pascal) | `GP10x` | Supported | Supported | Read-Only Inspector | Unsupported (Turing+ required) |
| Volta | `GV10x` | Supported | Supported | Read-Only Inspector | Unsupported (Turing+ required) |
| GTX 16 / RTX 20 (Turing) | `TU10x` | Supported | Supported | Read-Only Inspector | Verified Support (512 KiB GSP limit) |
| RTX 30 (Ampere) | `GA10x` | Supported | Supported | Read-Only Inspector | Verified Support (512 KiB GSP limit) |
| Ampere Datacenter | `GA100` | Supported | Supported | Read-Only Inspector | Blocked (Datacenter) |
| RTX 40 (Ada Lovelace) | `AD10x` | Supported | Supported | Read-Only Inspector | Verified Support (512 KiB GSP limit) |
| Hopper / Blackwell Datacenter | `GH100` / `GB100` | Supported | Supported | Read-Only Inspector | Blocked (Datacenter) |
| RTX 50 (Blackwell) | `GB20x` | Supported | Supported | Supported (`v3` Object Dir) | Verified Support |
| Future RTX 60-series+ | `FUTURE_NV` | Supported | Supported | Read-Only Inspector | Experimental (Explicit Opt-In) |

---

## ROM Extraction Methods (Read-Only)

| Method | Requirements | Output & Completeness |
| --- | --- | --- |
| **Built-in `NvAPI` (`NvAPI_GPU_GetVbiosImage`)** | No external tools required | Reads the running VBIOS shadow copy from GPU memory with SHA-256 & metadata sidecars. Note: Some drivers return a partial/truncated shadow copy (flagged as **`NvAPI (Partial)`** in the Backup Vault). |
| **Read-Only `nvflash64 --save`** | Optional user-supplied `nvflash64.exe` / `nvflash.exe` | Captures a **Full SPI ROM** dump (`SPI Full`) suitable for archival, inspection, and GB20x editing. Strictly read-only — flash writes are never invoked. Configure the path in the Dashboard tab (`Browse...`) or pass `--nvflash-path`. |

---

## Why Flashless (Registry Override)?

- On modern RTX 50 series (GB20x) laptops and desktops, flashing via `nvflash64` is blocked by cryptographic signature checks (~97%) or risks bricking the hardware.
- NVIDIA Windows drivers `616.56+` / `621.x` can load a `vbios` binary value from the active display adapter registry key (`HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-...}\XXXX`) and apply it in memory on driver initialization.
- **`EnableGpuFirmware = 0x11` is NEVER used.** Forcing `EnableGpuFirmware=0x11` on `616.56+` / `621.x` drivers can trigger GSP firmware mode driver resets. This tool leaves any existing `EnableGpuFirmware` value completely untouched and preserved.

---

## Quick Start

### 1. Read-Only Status Check & ROM Extraction (CLI)
```powershell
python run_vbios_studio.py --cli-status
python run_vbios_studio.py --gpu 0 --extract-rom backups\gpu0.rom
python run_vbios_studio.py --gpu 0 --extract-rom backups\gpu0_spi.rom --extract-method nvflash --nvflash-path C:\Tools\nvflash64.exe
```
New CLI flags:
- `--gpu <index>`: Target GPU index for status/extraction (default: `0`).
- `--extract-rom <path>`: Extract the target GPU's VBIOS ROM (read-only) to `<path>` and exit.
- `--extract-method <auto|nvapi|nvflash>`: Extraction strategy (default: `auto`).
- `--nvflash-path <path>`: Optional path to `nvflash64.exe` / `nvflash.exe` for read-only `--save` extraction.

Safely inspects the active GPU, driver compatibility, **active vs stale registry keys**, Windows Fast Startup state, and NvAPI running VBIOS readback without launching the GUI.

### 2. Launch the GUI
- Standalone Executable: `NVIDIA_VBIOS_Studio.exe`
- Terminal (from source):
```powershell
python run_vbios_studio.py
```
- Simulation mode (no real HKLM registry, RunOnce, or reboot actions):
```powershell
python run_vbios_studio.py --dry-run
```
- Auto-open post-reboot verification popup:
```powershell
python run_vbios_studio.py --post-reboot-verify
```

### 3. Language Switching (`English` Default / `한국어`)
- **English** is the default language.
- **Live GUI Switcher:** Use the `English` / `한국어` dropdown in the top header bar to switch languages immediately without restarting. Your choice persists in `state/settings.json` (skipped in `--dry-run` mode).
- **CLI Flag:** Pass `--lang ko` (or `--lang en`) to any CLI or GUI command:
```powershell
python run_vbios_studio.py --lang ko
python run_vbios_studio.py --cli-status --lang ko
```

---

## Tab Guide

1. **1. Dashboard & Backup**
   - Supports **multi-GPU selection** (`Target GPU` dropdown) and shows a **GPU Generation & Feature Compatibility** card (`ROM Extract`, `ROM Inspect`, `Native Edit`, `Flashless Load`).
   - Clearly distinguishes the active GPU registry key (e.g., `...\0002`) from stale/ghost keys (e.g., `...\0000`, never written to).
   - Displays driver compatibility (`>= 616.56`), preserved `EnableGpuFirmware` state, Windows Fast Startup (`HiberbootEnabled`), and Administrator status.
   - Offers two read-only extraction options — **Built-in NvAPI** and optional **Read-Only `nvflash64 --save`** — and tags backups in the Vault as `SPI Full`, `NvAPI`, or `NvAPI (Partial)` (with SHA-256 & metadata sidecars).

2. **2. VBIOS Editor**
   - For **Blackwell (`GB20x` / `gb20x-object-directory-v3`)**: dynamically parses objects and verifies 105-object SHA-384 hashes, directory SHA-384 hash, and PCIR/NPDS checksums in real time. Supports editing power limits (`power_min_w`, `power_default_w`, `power_max_w`, `notebook_base_tgp_w`) and thermal policy (`max_operating_temp_c`). Displays an OEM safety warning if `power_max_w` is raised by more than `+20 W` above stock.
   - For **all other generations (GTX 10 Pascal through RTX 40 / future RTX 60+)**: seamlessly opens in **Universal Read-Only ROM Inspector mode** displaying architecture/family, BIT VBIOS version & build date, chain completeness, and the full PCIR/NPDS/NPDE image chain with checksums. Externally edited ROMs can still be forwarded via **Send to Safe Apply**.
   - Protects `orig_backup.rom`, `orig_backup-edited.rom`, and `orig_backup-edited.rom.json` from accidental overwrite.

3. **3. Safe Apply & Rollback**
   - Displays a **ROM Signature & Integrity Analysis** card (`verified_official`, `likely_official_unverified`, `modified_unsigned`, `incomplete_shadow`, `invalid_rom`) with a **Verify with `nvflash64` (`--version`)** button.
   - Provides an **Apply Mode Selector** with two modes:
     - **Flashless Registry Override (default)** — safe in-memory override for both modified and official ROMs (0% brick risk).
     - **Official Signed-ROM Direct SPI Flash (`nvflash64`)** — strictly official `--auto` mode with **zero signature bypass**, **automatically disabled** (with localized reason) whenever a ROM is modified, unsigned, incomplete, or invalid. Streams live output on a background `QThread` and requires 4 mandatory safety confirmations.
   - Runs a 7-point pre-flight check (Administrator privileges, driver version, active registry key mapping, PCI ID / PCIR·NPDE chain, GB20x integrity, live VBIOS version match, and Fast Startup state).
   - Provides an explicit **experimental opt-in checkbox** when a future `FUTURE_NV` (RTX 60+) GPU or ROM is detected, and clearly blocks legacy pre-Turing GPUs with an explanation.
   - Requires checking **all 4 mandatory confirmation checkboxes** before writing, and automatically generates `recovery/emergency_unload_vbios.reg` and `.bat` prior to any registry write.
   - Saves `state/pending_verification.json`, registers `HKCU\...\RunOnce` (automatically pointing to the standalone `.exe` when frozen), and offers an optional 15-second reboot countdown dialog.

### Official Signed-ROM Direct SPI Flash & 4-Layer Driver Unresponsiveness Mitigation

When flashing an intact, officially signed NVIDIA VBIOS, the tool protects against display driver blanking and hangs with 4 layers:
1. **CPU Software Qt Rendering:** Keeps the desktop GUI responsive even if the GPU display driver blanks or resets during flashing.
2. **GPU Handle Quiescing:** Automatically pauses live telemetry (`MonitorTab`), stops/joins its worker thread, and unloads all `NvAPI` handles before invoking `nvflash64`.
3. **Mandatory Pre-Flash SPI Backup & Flushed Transaction Log:** Runs a full SPI backup (`nvflash64 --save`) first and aborts before any write if backup fails. Every step and output line is flushed to `state/flash_transaction.log`.
4. **Automatic `pnputil` Recovery & Post-Reboot Diagnostics:** If the display driver fails to recover live, runs `pnputil /enable-device` and `/restart-device` and registers `RunOnce` post-reboot verification.

4. **4. Post-Reboot Verify**
   - Runs a 6-point diagnostic suite: (1) Reboot & Fast Startup, (2) Registry integrity, (3) Driver/PnP health, (4) NvAPI running VBIOS byte comparison, (5) `nvidia-smi` power limits & **laptop EC/Dynamic Boost cap detection**, and (6) Windows System Event Logs (`nvlddmkm` / `Display` / `nvpcf`).
   - Supports 1-click stock rollback (Unload) and exporting diagnostic reports as JSON.

5. **5. Live Monitor**
   - Dark-themed `pyqtgraph` real-time telemetry charts (power draw vs Enforced/Max limits, GPU temperature, core/memory clocks — rolling 120 samples).
   - Provides safe runtime power limit adjustment (`nvidia-smi -pl`) clamped within `[min, max]` when running as Administrator.

---

## ⚠️ Windows Fast Startup & Safe Mode Recovery

### Always Use **'Restart'**
When Windows **Fast Startup (`HiberbootEnabled=1`)** is enabled, a regular **'Shut down'** + power on restores kernel/driver state from hibernation, so VBIOS override apply/unload changes will **NOT** take effect. Always use Windows **'Restart'**.

### Safe Mode Emergency Recovery
If boot issues or Device Manager `Code 43` occur:
1. Boot into Windows **Safe Mode**.
2. Right-click `recovery\emergency_unload_vbios.bat` → **Run as administrator** (or merge `recovery\emergency_unload_vbios.reg`).
3. **Restart** Windows to return cleanly to the hardware stock VBIOS.

---

## Hardware Verification Reference (RTX 5070 Laptop GPU)

Observed on a real system via `python run_vbios_studio.py --cli-status`:

| Item | Observed Value |
| --- | --- |
| GPU / PCI ID / Family | NVIDIA GeForce RTX 5070 Laptop GPU (`10de:2d18`, `GB20x`) |
| Subsystem / Bus | `0x8E35103C` / `00000000:01:00.0` |
| Driver Version / PnP | `621.47` (`>= 616.56` supported, `PnP=OK`, `Problem=0`) |
| Active Registry Key | `HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0002` |
| Stale/Ghost Key (never written) | `...\0000` (auto-detected and excluded) |
| `EnableGpuFirmware` | `absent` (preserved untouched) |
| Live Power Limits (`nvidia-smi`) | `Default 80.0W` / `Min 5.0W` / `Max 115.0W` / `Enforced 90.9W` (EC/Dynamic Boost cap visible) |
| Running VBIOS / NvAPI Readback | `98.06.2a.40.da` (`465,664 B` read successfully) |
| Reference `orig_backup.rom` | Embedded `98.06.2a.80.75` (105 objects, chain `0x35800`..`0x115400`, `916,480 B`) — triggers live version mismatch warning |
| Windows Fast Startup | `HiberbootEnabled=1` (enabled — **Restart** required) |

---

## Limitations

- **Laptop EC / Dynamic Boost (NVPCF) Caps:** Even after a VBIOS override applies successfully, OEM EC or Dynamic Boost policies may keep the `Enforced Power Limit` below the VBIOS maximum.
- **VBIOS Version Mismatch:** Applying a backup extracted from a different subsystem or VBIOS version may cause driver initialization errors (`Code 43`).
- **Future Driver Changes:** Flashless registry overrides rely on internal NVIDIA driver behavior that may change in future driver releases.
- **GA100 Datacenter GPUs** are blocked for safety.

---

## Disclaimer & Attribution

- You assume all responsibility for hardware thermals, VRM/adapter limits, system stability, or data loss resulting from using this tool.
- Flashless registry loader protocol and GB20x object directory structure informed by:
  - `Panchovix/nvidia-windows-vbios-vix-loader`
  - `nvidia-vbios-vix-editor`

## Installation, Single-File `.exe` Build & License

```powershell
git clone https://github.com/BreakZD/nvidia-vbios-studio.git
cd nvidia-vbios-studio
pip install -r requirements.txt
python run_vbios_studio.py
```

### Build Standalone Single-File `.exe` (Windows)
```powershell
pip install pyinstaller
python scripts/build_exe.py
```
Outputs `dist\NVIDIA_VBIOS_Studio.exe` (windowed single-file bundle) and prints its byte size and SHA-256 checksum. Writable folders (`backups/`, `recovery/`, `state/`) are automatically created beside the `.exe`.

Licensed under the **GNU General Public License v3.0** (`GPL-3.0-or-later`). See [LICENSE](LICENSE).

