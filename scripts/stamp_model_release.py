"""Publish and verify the model files referenced by STAMP's Ollama manifest."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "models/qwen3-4b-instruct.ollama.json"
PART_SIZE = 1024 ** 3
TAG = "stamp-qwen3-4b-instruct-0edcdef3"
REGISTRY = "https://registry.ollama.ai/v2/library/qwen3/blobs/"
BUFFER = 1024 ** 2


def download(url, target):
    subprocess.run([
        "curl", "--fail", "--silent", "--show-error", "--location",
        "--retry", "3", "--retry-all-errors", "--connect-timeout", "15",
        "--output", str(target), url,
    ], check=True)


def blobs():
    manifest = json.loads(MANIFEST.read_bytes())
    for item in [manifest["config"], *manifest["layers"]]:
        digest, size = item["digest"], item["size"]
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest) or not isinstance(size, int) or size <= 0:
            raise ValueError("Invalid model manifest")
        yield digest, size


def parts(digest, size):
    name = digest.replace(":", "-")
    return [f"{name}.part{index:02d}" for index in range((size + PART_SIZE - 1) // PART_SIZE)]


def verify(path, digest, size):
    with path.open("rb") as data:
        actual = hashlib.file_digest(data, "sha256").hexdigest()
    if path.stat().st_size != size or "sha256:" + actual != digest:
        raise ValueError(f"Model blob failed verification: {digest}")


def mirror(directory):
    directory.mkdir(parents=True, exist_ok=True)
    download_file = directory / "download.tmp"
    for digest, size in blobs():
        download(REGISTRY + digest, download_file)
        verify(download_file, digest, size)
        with download_file.open("rb") as source:
            for name in parts(digest, size):
                with (directory / name).open("wb") as target:
                    remaining = PART_SIZE
                    while remaining:
                        chunk = source.read(min(BUFFER, remaining))
                        if not chunk:
                            break
                        target.write(chunk)
                        remaining -= len(chunk)
        download_file.unlink()
    shutil.copyfile(MANIFEST, directory / MANIFEST.name)


def restore(directory, repo):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("Invalid GitHub repository")
    source = f"https://github.com/{repo}/releases/download/{TAG}/"
    blob_dir = directory / "blobs"
    blob_dir.mkdir(parents=True, exist_ok=True)
    part = blob_dir / "stamp-part.tmp"
    for digest, size in blobs():
        final = blob_dir / digest.replace(":", "-")
        if final.exists():
            verify(final, digest, size)
            continue
        temporary = final.with_suffix(".tmp")
        with temporary.open("wb") as target:
            for name in parts(digest, size):
                download(source + name, part)
                with part.open("rb") as stream:
                    shutil.copyfileobj(stream, target, BUFFER)
                part.unlink()
        verify(temporary, digest, size)
        temporary.replace(final)
    manifest = directory / "manifests/registry.ollama.ai/library/qwen3/4b-instruct"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(MANIFEST, manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["mirror", "restore"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--repo", default="mosulonsol-max/STAMP")
    args = parser.parse_args()
    if args.mode == "mirror":
        mirror(args.directory)
    else:
        restore(args.directory, args.repo)
