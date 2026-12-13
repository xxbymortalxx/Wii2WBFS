# Wii2WBFS

A fast, dark-themed Windows drag-and-drop desktop application to convert Wii & GameCube disc images (`.nkit.iso`, `.rvz`, `.iso`, `.wia`, `.gcz`, `.ciso`, and compressed archives) directly into `.wbfs` files.

## Features

- **Drag & Drop UI:** Open `Wii2WBFS.exe` and drop one or multiple files—or entire folders—to start converting immediately.
- **Broad Format Support:**
  - Disc images: `.nkit.iso`, `.nkit.gcz`, `.iso`, `.rvz`, `.wia`, `.gcz`, `.ciso`, `.gcm`, `.tgc`, `.wbfs`
  - Compressed archives (converted directly without manual extraction): `.zip`, `.7z`, `.rar`, `.gz`
- **Multi-Engine Pipeline:** Uses **NKit CLI** as the primary engine with automatic **nodtool** fallback for edge cases.
- **FAT32 4 GB Splitting:** Optional splitting into `.wbfs` + `.wbf1` via **Wiimms ISO Tools (`wit`)** for FAT32 USB drives and SD cards.
- **USB Loader GX Layout:** Optional folder formatting (`Game Title [GAMEID]/GAMEID.wbfs`) read straight from the disc header.
- **Real-Time Queue & Progress:** Live per-file progress bar, output folder picker, cancellation support, and expandable console log.
- **Native `.exe` Launcher:** Lightweight Windows executable (`Wii2WBFS.exe`) that also accepts files dropped directly onto the `.exe`.

## Requirements & Setup (Windows)

1. Install Python 3.10+ (tested on Python 3.14) and install GUI dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
2. Download the conversion backends (`NKit CLI`, `nodtool`, and `wit`) into `bin/`:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup_tools.ps1
   ```
3. Run `Wii2WBFS.exe` (or rebuild it anytime with `.\build_exe.ps1`).

## Project Structure

```text
Wii2WBFS/
├── app/
│   ├── main.py         # PySide6 drag-and-drop GUI
│   ├── converter.py    # NKit / nodtool / wit conversion pipeline
│   ├── launcher.cs     # Native Windows .exe launcher source
│   └── icon.ico        # Application icon
├── Wii2WBFS.exe        # Windows GUI launcher executable
├── setup_tools.ps1     # Downloads NKit, nodtool, and wit into bin/
├── build_exe.ps1       # Rebuilds Wii2WBFS.exe via .NET csc.exe
├── requirements.txt
└── LICENSE
```

## Credits

Powered by open-source preservation tools:
- [NKit](https://github.com/Nanook/NKit) by Nanook
- [nod / nodtool](https://github.com/encounter/nod) by encounter
- [Wiimms ISO Tools (`wit`)](https://wit.wiimm.de/) by Wiimm
