# Installing BasiCAM CNC

| File | For |
|---|---|
| `BasiCAM-CNC-<version>-windows-x64-setup.exe` | Windows 10 (1809) or newer, 64-bit |
| `BasiCAM-CNC-<version>-linux-x64.run` | 64-bit Linux with glibc 2.35 or newer (Ubuntu 22.04, Debian 12, Fedora 36, ...) |
| `BasiCAM-CNC-<version>-source.zip` | Any system with Python 3.11 or newer: runs uncompiled |

Both installers ask for the language first. It is used for the rest of the installation, and the program starts in it. They then
show the license, the folder, the edition, the shortcuts and a summary. Nothing is unpacked and no folder is created before you
confirm the summary.

## Standard or Rust expansion

Both editions have the same features and open the same projects. The Rust expansion adds a native engine
([rust_accelerator.md](rust_accelerator.md)) in the folder `accelerator`. **Help > About** shows which engine is running. Run the
installer again to change the edition.

## Windows

The program is installed for you alone, without administrator rights. If you choose a protected folder such as `C:\Program Files`,
setup offers to start again as administrator and installs for every user. Remove it in **Settings > Apps**.

Without questions:

```powershell
.\BasiCAM-CNC-1.8.1-windows-x64-setup.exe /VERYSILENT /LANG=de /DIR="D:\BasiCAM CNC" /COMPONENTS="program,engine,engine\rust" /TASKS="desktopicon"
```

`/LANG` is `en_US`, `en_GB`, `de`, `es`, `fr`, `it`, `pt_BR` or `ja`; use `engine\standard` for the standard edition. `/ALLUSERS`
installs for every user.

## Linux

```bash
chmod +x BasiCAM-CNC-1.8.1-linux-x64.run
./BasiCAM-CNC-1.8.1-linux-x64.run
```

Questions appear in windows (zenity), in the terminal (whiptail) or as plain text, whichever is there. Run it with `sudo` to install
for every user in `/opt/basicam-cnc`. Without questions:

```bash
./BasiCAM-CNC-1.8.1-linux-x64.run --yes --lang de-DE --dir ~/apps/basicam-cnc --edition rust
```

`--help` lists every option. `uninstall.sh` in the install folder removes the program; files you added there, your settings and your
projects stay.

Qt needs the package `libxcb-cursor0` (`xcb-util-cursor` on Fedora and Arch). To reach a machine on USB, your user has to be in the
group that owns the serial ports, usually `dialout`. The installer tells you if either is missing.

## Checking an installation

`"BasiCAM CNC.exe" --self-test report.txt` (Linux: `basicam-cnc --self-test report.txt`) starts the program without a window, generates
a small program and writes the result, the engine and the languages to the file.

## Making the packages

```powershell
.\scripts\build_rust.ps1                            # the Rust wheel, dist\wheels\
python build_nuitka.py                              # the program, dist\BasiCAM CNC\
python packaging\build_packages.py installer        # dist\release\ (Windows needs Inno Setup 6.3 or newer)
python packaging\build_packages.py source           # the source zip, from the last commit
```

On Linux use `scripts/build_rust.sh`. `.github/workflows/build.yml` does all of this for both systems, installs both editions,
starts them, and attaches the files to the release.
