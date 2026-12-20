"""Build standalone single-file Windows executable via PyInstaller."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    spec_path = repo_root / "NVIDIA_VBIOS_Studio.spec"
    dist_exe = repo_root / "dist" / "NVIDIA_VBIOS_Studio.exe"

    if not spec_path.is_file():
        print(f"[ERROR] Spec file not found: {spec_path}", file=sys.stderr)
        return 1

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        str(spec_path),
    ]
    print(f"[BUILD] Running: {subprocess.list2cmdline(cmd)}")
    proc = subprocess.run(cmd, cwd=str(repo_root))
    if proc.returncode != 0:
        print(f"[ERROR] PyInstaller failed with exit code {proc.returncode}.", file=sys.stderr)
        return proc.returncode

    if not dist_exe.is_file():
        print(f"[ERROR] Expected executable not found: {dist_exe}", file=sys.stderr)
        return 1

    size_bytes = dist_exe.stat().st_size
    size_mib = size_bytes / (1024 * 1024)
    digest = _sha256_file(dist_exe)
    print(f"[OK] Built: {dist_exe}")
    print(f"     Size : {size_bytes:,} bytes ({size_mib:.2f} MiB)")
    print(f"     SHA256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
