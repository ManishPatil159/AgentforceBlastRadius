"""Run the pinned gitleaks release, downloaded once and checked against its SHA-256.

Used by the pre-commit hooks and CI, so both run the same gitleaks with the same
config (.gitleaks.toml). The official release archive is downloaded from GitHub into
.tools/ (gitignored), its SHA-256 is compared with the value pinned here (from the
release's checksums file), and only then is the binary extracted and run. Nothing is
built from source.

    uv run python scripts/gitleaks.py git --pre-commit --staged --redact
    uv run python scripts/gitleaks.py git --redact          # the full history

All arguments are passed to gitleaks; its exit code is returned.
"""

from __future__ import annotations

import hashlib
import io
import platform
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

VERSION = "8.30.1"
RELEASE = f"https://github.com/gitleaks/gitleaks/releases/download/v{VERSION}/"
# From gitleaks_8.30.1_checksums.txt of the v8.30.1 release.
ARCHIVES = {
    ("Windows", "AMD64"): (
        f"gitleaks_{VERSION}_windows_x64.zip",
        "d29144deff3a68aa93ced33dddf84b7fdc26070add4aa0f4513094c8332afc4e",
    ),
    ("Linux", "x86_64"): (
        f"gitleaks_{VERSION}_linux_x64.tar.gz",
        "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
    ),
    ("Darwin", "arm64"): (
        f"gitleaks_{VERSION}_darwin_arm64.tar.gz",
        "b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5",
    ),
    ("Darwin", "x86_64"): (
        f"gitleaks_{VERSION}_darwin_x64.tar.gz",
        "dfe101a4db2255fc85120ac7f3d25e4342c3c20cf749f2c20a18081af1952709",
    ),
}
REPOSITORY = Path(__file__).resolve().parents[1]
TOOLS = REPOSITORY / ".tools" / f"gitleaks-{VERSION}"


def binary() -> Path:
    """The verified gitleaks binary, downloading and checking it on first use."""
    key = (platform.system(), platform.machine())
    if key not in ARCHIVES:
        raise SystemExit(f"no pinned gitleaks release for {key}; install gitleaks {VERSION}")
    name, digest = ARCHIVES[key]
    exe = TOOLS / ("gitleaks.exe" if key[0] == "Windows" else "gitleaks")
    if exe.is_file():
        return exe
    with urllib.request.urlopen(RELEASE + name, timeout=120) as response:  # noqa: S310 - fixed https URL
        data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise SystemExit(f"{name}: SHA-256 doesn't match the pinned value; nothing extracted")
    TOOLS.mkdir(parents=True, exist_ok=True)
    member = exe.name
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            content = archive.read(member)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            extracted = archive.extractfile(member)
            if extracted is None:
                raise SystemExit(f"{name}: no {member} inside")
            content = extracted.read()
    # Only this one member, written by name (no path from the archive), and moved into
    # place in one step, so an interrupted download never leaves a binary to reuse.
    partial = exe.with_suffix(".partial")
    partial.write_bytes(content)
    partial.chmod(0o755)
    partial.replace(exe)
    return exe


def main(argv: list[str]) -> int:
    exe = binary()
    config = ["--config", str(REPOSITORY / ".gitleaks.toml")]
    return subprocess.run([str(exe), *argv, *config], cwd=REPOSITORY, check=False).returncode  # noqa: S603


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
