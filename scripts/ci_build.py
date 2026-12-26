"""Build twice from HEAD with the toolchain pinned in ci_build.txt."""

import gzip
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile


def normalize_sdist(path: Path, epoch: int) -> None:
    # setuptools records wall-clock tar member and gzip header timestamps.
    with tarfile.open(fileobj=io.BytesIO(path.read_bytes())) as source:
        with gzip.GzipFile(path, "wb", mtime=epoch) as compressed:
            with tarfile.open(fileobj=compressed, mode="w") as dest:
                for member in sorted(source, key=lambda item: item.name):
                    member.mtime = epoch
                    member.uid = member.gid = 0
                    member.uname = member.gname = ""
                    member.pax_headers = {}
                    dest.addfile(member, source.extractfile(member) if member.isfile() else None)


def build(root: Path, epoch: int) -> Path:
    src = root / "src"
    out = root / "dist"
    src.mkdir(parents=True)
    archive = subprocess.check_output(["git", "archive", "HEAD"], cwd=Path(__file__).resolve().parents[1])
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        files.extractall(src, filter="data")
    cmd = [sys.executable, "-m", "build", "--no-isolation", "--outdir", str(out)]
    subprocess.run([*cmd, "--sdist", str(src)], check=True)
    (sdist,) = out.glob("*.tar.gz")
    normalize_sdist(sdist, epoch)
    unpacked = root / "unpacked"
    with tarfile.open(sdist) as files:
        files.extractall(unpacked, filter="data")
    (package,) = unpacked.iterdir()
    subprocess.run([*cmd, "--wheel", str(package)], check=True)
    (wheel,) = out.glob("*.whl")
    return out


def digests(directory: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir()}


def main() -> None:
    epoch = int(subprocess.check_output(["git", "show", "-s", "--format=%ct", "HEAD"]))
    os.environ.update(SOURCE_DATE_EPOCH=str(epoch), TZ="UTC")
    with tempfile.TemporaryDirectory(dir=".") as workspace:
        root = Path(workspace).resolve()
        first = build(root / "first", epoch)
        second = build(root / "second", epoch)
        expected = digests(first)
        if digests(second) != expected:
            sys.exit(f"Non-reproducible distributions: {expected} != {digests(second)}")
        for name, digest in sorted(expected.items()):
            print(f"{digest}  {name}")
        shutil.copytree(first, "dist")


if __name__ == "__main__":
    main()
