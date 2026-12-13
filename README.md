# Mac Fan Control (Bootcamp Windows)

A small, modern desktop app for monitoring and controlling the fans on a
MacBook running **Windows via Boot Camp**. It first tries Apple's
`AppleSMC.sys` kernel device if available, then falls back to the same public
raw SMC port path used by older working Boot Camp fan tools (`InpOutx64.dll`
over ports `0x300`/`0x304`).

![ui](docs/screenshot.png) <!-- replace with your own screenshot -->

## Features

- Live RPM gauges for every fan reported by the SMC
- Per-fan **Auto / Manual** mode toggle
- Smooth slider to set a manual target RPM (clamped to each fan's safe range)
- Live temperature panel (CPU, GPU, memory, battery, ambient, …) — only
  sensors that exist on your model are shown
- Animated, dark, modern UI built with [`customtkinter`](https://github.com/TomSchimansky/CustomTkinter)
- "All Auto" panic button to immediately hand control back to the SMC

## Requirements

- A MacBook (Intel) running Windows via **Boot Camp**
- Apple **Boot Camp drivers** installed
- **Python 3.10+** (download: <https://www.python.org/>)
- Administrator privileges (kernel device access)

> Apple Silicon Macs running Windows via virtualization (Parallels, etc.)
> do **not** expose the SMC the same way and are not supported.

## Install — option A: prebuilt installer (recommended)

If you have `dist\installer\MacFanControlInstaller.exe`, just double-click
it. The installer:

- Installs to `C:\Program Files\MacFanControl\` (admin required)
- Adds Start Menu and (optionally) Desktop shortcuts
- Registers a proper Windows uninstaller in *Settings → Apps*

The installed `MacFanControl.exe` is a single-file Python bundle with the
correct UAC manifest baked in, so launching it pops a UAC prompt
immediately — no need to "Run as administrator" manually.

## Install — option B: from source

From PowerShell, in the project folder:

```powershell
.\install.ps1   # creates .venv and installs customtkinter
.\run.ps1       # launches with UAC elevation
```

You can also launch directly:

```powershell
python fancontrol.py
```

The script will re-launch itself elevated if needed.

## Building the installer yourself

End-to-end installer build (icon -> PyInstaller -> Inno Setup):

```powershell
.\build_installer.ps1            # full build
.\build_installer.ps1 -Clean     # wipe build\ and dist\ first
.\build_installer.ps1 -SkipInno  # only build dist\MacFanControl\, skip .exe installer
```

Output: `dist\installer\MacFanControlInstaller.exe`.

Prerequisites:

- **Python 3.10+** on `PATH` (the build script creates its own `.venv`
  and installs PyInstaller + Pillow into it automatically).
- **Inno Setup 6** for the final `.exe` packaging step. Install it once:

  ```powershell
  winget install -e --id JRSoftware.InnoSetup `
      --override "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-"
  ```

  (Plain `winget install ... --silent` doesn't actually deploy files —
  Inno Setup's own bootstrapper needs `/VERYSILENT`.)

The pipeline:

1. `make_icon.py` -> `installer\app.ico` (Pillow)
2. `MacFanControl.spec` -> `dist\MacFanControl\MacFanControl.exe` (PyInstaller, ~3 MB; UAC admin manifest embedded)
3. `installer\installer.iss` -> `dist\installer\MacFanControlInstaller.exe` (Inno Setup, ~13 MB compressed)

## How it works

`smc.py` first opens the kernel device `\\.\AppleSMC` and issues IOCTL
`0x77E80004` (`CTL_CODE(0x77E8, 1, METHOD_BUFFERED, FILE_ANY_ACCESS)`)
with an `SMCParamStruct` matching Apple's IOKit definition. Each request
carries:

- a 4-character **SMC key** (e.g. `F0Ac`, `TC0P`, `F0Tg`)
- a **command** byte (5=read, 6=write, 9=read key info)
- up to 32 bytes of payload

The SMC returns binary data tagged with a 4-character **type**:

| Type   | Meaning                            | Used for          |
| ------ | ---------------------------------- | ----------------- |
| `ui8 ` | uint8                              | fan mode, counts  |
| `ui16` | uint16                             | counters          |
| `fpe2` | unsigned 14.2 fixed-point          | fan RPM           |
| `sp78` | signed 8.8 fixed-point (°C)        | temperature       |
| `flag` | bool                               | flags             |

Manual control is achieved by writing `1` to `F<n>Md` (forced mode) and
the desired RPM to `F<n>Tg`. Setting `F<n>Md` back to `0` returns the
fan to SMC-managed automatic control.

If `\\.\AppleSMC` does not exist, the app falls back to the Lubbo/Linux
`applesmc` protocol: load Highrez `InpOutx64.dll`/`InpOut32.dll`, send SMC
commands `0x10` (read) and `0x11` (write) through ports `0x300` (data) and
`0x304` (command/status), and decode the same SMC keys. In that backend,
manual speed control is done the classic Boot Camp way by raising `F<n>Mn`
(the fan's minimum speed); Auto restores the original minimum value cached at
startup.

## Common SMC keys used

| Key    | Meaning                          |
| ------ | -------------------------------- |
| `FNum` | Number of fans                   |
| `F0Ac` | Fan 0 actual RPM                 |
| `F0Mn` | Fan 0 minimum RPM                |
| `F0Mx` | Fan 0 maximum RPM                |
| `F0Tg` | Fan 0 target RPM (write)         |
| `F0Md` | Fan 0 mode (0=auto, 1=forced)    |
| `TC0P` | CPU proximity temperature        |
| `TG0P` | GPU proximity temperature        |
| `TB0T` | Battery temperature              |
| `Ts0S` | Skin temperature                 |

## Safety

- **Don't run fans below their reported `F<n>Mn`.** This app clamps the
  slider to the SMC-reported min/max; don't bypass that.
- Switching a fan back to **Auto** at any time hands control back to the
  SMC immediately. If something looks wrong, hit **All Auto** in the footer.
- Setting low RPMs under heavy load can cause **thermal throttling or
  shutdown**. The SMC has hardware-level safeties, but you are still
  responsible for what you set.

## Troubleshooting

- **"Cannot open \\\\.\\AppleSMC (Win32 error 2)"** – normal on many systems;
  the app will try the raw-port `InpOut` backend next.
- **"InpOut driver is not open"** – the app is not elevated, or Windows/Secure
  Boot blocked the legacy InpOut kernel driver. Launch the installed app from
  the Start Menu so the UAC prompt appears.
- **No fans listed** – your model may have no controllable fans (fanless
  MacBook), or the SMC reports `FNum=0`.
- **Temperatures look wrong / missing** – the app only shows known SMC
  keys that decode to plausible values; older or newer machines may use
  different keys. Add them in `smc.py` → `KNOWN_TEMP_KEYS`.

## Project layout

```
fancontrol/
├── fancontrol.py            # entry point (handles UAC self-elevation)
├── smc.py                   # SMC driver interface (ctypes)
├── ui.py                    # main window + cards + worker thread
├── gauge.py                 # animated semicircle gauge widget
├── theme.py                 # colors / fonts / helpers
├── requirements.txt
├── install.ps1              # creates .venv and installs deps
├── run.ps1                  # launches elevated (from source)
│
├── make_icon.py             # generates installer\app.ico (Pillow)
├── MacFanControl.spec       # PyInstaller spec (UAC admin, icon, ctk assets)
├── drivers\
│   ├── inpoutx64.dll        # Highrez InpOut raw-port backend (x64)
│   ├── inpout32.dll         # Highrez InpOut raw-port backend (x86)
│   └── InpOut-LICENSE.txt
├── installer\
│   ├── installer.iss        # Inno Setup script
│   └── app.ico              # generated by make_icon.py
└── build_installer.ps1      # one-shot: icon -> PyInstaller -> Inno Setup
                             #          -> dist\installer\MacFanControlInstaller.exe
```

## Credits / prior art

- Apple's open-source IOKit (`AppleSMCFamily`) for the `SMCParamStruct`
  layout and command numbers.
- Linux `applesmc` and Lubbo's MacBook Pro Fan Control for the public raw
  SMC port protocol (`0x300`/`0x304`, commands `0x10`/`0x11`).
- Highrez InpOut32/InpOutx64 (MIT) for Windows user-mode access to raw I/O
  ports through its helper driver.
- The fantastic [Macs Fan Control](https://crystalidea.com/macs-fan-control)
  by CrystalIdea — the de facto Windows fan tool for Macs. If this
  project doesn't work on your model, use that.

## License

MIT.
