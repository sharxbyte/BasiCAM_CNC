"""Make the release files from a finished Nuitka build (build_nuitka.py) and the Rust wheel (scripts/build_rust).

    python packaging/build_packages.py installer   # this system's installer, in dist/release/
    python packaging/build_packages.py source      # dist/release/BasiCAM-CNC-<version>-source.zip, from the last commit

Windows: BasiCAM-CNC-<version>-windows-x64-setup.exe (needs Inno Setup 6.3 or newer)
Linux:   BasiCAM-CNC-<version>-linux-x64.run
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_nuitka  # noqa: E402

RELEASE = build_nuitka.DIST / "release"
PROGRAM = build_nuitka.DIST / build_nuitka.FOLDER


def rust_module(target: Path) -> None:
    """The extension module of the newest wheel for this system."""
    system = "win" if os.name == "nt" else "linux"
    wheels = sorted((build_nuitka.DIST / "wheels").glob(f"basicam_rs-*{system}*.whl"), key=lambda p: p.stat().st_mtime)
    if not wheels:
        raise SystemExit("No Rust wheel in dist/wheels. Run scripts/build_rust first.")
    with zipfile.ZipFile(wheels[-1]) as wheel:
        names = [n for n in wheel.namelist() if n.endswith((".pyd", ".so"))]
        if len(names) != 1:
            raise SystemExit(f"{wheels[-1].name} holds {len(names)} extension modules")
        # in the top folder, so that "import basicam_rs" finds the module itself
        (target / ("basicam_rs" + Path(names[0]).suffix)).write_bytes(wheel.read(names[0]))


def inno_setup() -> str:
    for folder in (os.environ.get("LOCALAPPDATA", "") + r"\Programs", os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        path = Path(folder) / "Inno Setup 6" / "ISCC.exe"
        if path.is_file():
            return str(path)
    found = shutil.which("ISCC")
    if found:
        return found
    raise SystemExit("Inno Setup 6 was not found: winget install JRSoftware.InnoSetup")


def windows_installer(version: str) -> Path:
    with tempfile.TemporaryDirectory() as folder:
        rust_module(Path(folder))
        subprocess.run([inno_setup(), "/Q", f"/DAppVersion={version}", f"/DProgramDir={PROGRAM}", f"/DAcceleratorDir={folder}",
                        f"/DIconFile={build_nuitka.windows_icon()}", f"/O{RELEASE}",
                        str(ROOT / "packaging" / "windows" / "BasiCAM-CNC.iss")], check=True)
    return RELEASE / f"BasiCAM-CNC-{version}-windows-x64-setup.exe"


def packed(folder: Path, target: Path) -> str:
    """A .tar.gz of the folder's contents; returns its SHA-256."""
    def plain(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mode = 0o755 if info.isdir() or info.mode & 0o100 else 0o644
        return info

    with tarfile.open(target, "w:gz", compresslevel=9) as archive:
        for path in sorted(folder.rglob("*")):
            archive.add(path, "./" + path.relative_to(folder).as_posix(), recursive=False, filter=plain)
    with target.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def linux_installer(version: str) -> Path:
    from PIL import Image

    icon = Image.open(ROOT / "BCCIcon.ico").convert("RGBA")
    icon.thumbnail((256, 256))
    icon.save(PROGRAM / "icon.png")
    shutil.copy(ROOT / "packaging" / "linux" / "uninstall.sh", PROGRAM / "uninstall.sh")
    (PROGRAM / "uninstall.sh").chmod(0o755)
    size = sum(p.stat().st_size for p in PROGRAM.rglob("*") if p.is_file()) // 1_000_000 + 60
    target = RELEASE / f"BasiCAM-CNC-{version}-linux-x64.run"
    with tempfile.TemporaryDirectory() as folder:
        module, program, rust = Path(folder) / "rust", Path(folder) / "program.tar.gz", Path(folder) / "rust.tar.gz"
        module.mkdir()
        rust_module(module)
        program_sum, rust_sum = packed(PROGRAM, program), packed(module, rust)
        script = (ROOT / "packaging" / "linux" / "installer.sh").read_text(encoding="utf-8")
        for name, value in (("VERSION", version), ("PROGRAM_BYTES", program.stat().st_size), ("RUST_BYTES", rust.stat().st_size),
                            ("UNPACKED_MB", size), ("PROGRAM_SHA256", program_sum), ("RUST_SHA256", rust_sum)):
            script = script.replace(f"@{name}@", str(value))
        with target.open("wb") as out:
            out.write(script.encode("utf-8"))
            for part in (program, rust):
                with part.open("rb") as file:
                    shutil.copyfileobj(file, out, 1 << 20)
    target.chmod(0o755)
    return target


def source_zip(version: str) -> Path:
    """Everything in git at HEAD: runs uncompiled with Python, and holds the Rust sources and build scripts."""
    target = RELEASE / f"BasiCAM-CNC-{version}-source.zip"
    subprocess.run(["git", "archive", "--format=zip", f"--prefix=BasiCAM-CNC-{version}/", "-o", str(target), "HEAD"], cwd=ROOT, check=True)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("installer", "source"))
    what = parser.parse_args().what
    version = build_nuitka.app_version()
    RELEASE.mkdir(parents=True, exist_ok=True)
    if what == "source":
        made = source_zip(version)
    else:
        if not (PROGRAM / build_nuitka.EXE).is_file():
            raise SystemExit(f"{PROGRAM / build_nuitka.EXE} is missing. Run build_nuitka.py first.")
        made = windows_installer(version) if build_nuitka.WINDOWS else linux_installer(version)
    print(f"Made: {made} ({made.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
