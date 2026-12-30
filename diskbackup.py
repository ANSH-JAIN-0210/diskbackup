"""Local raw disk image backups. Requires Python 3.10+."""
import argparse
import hashlib
import json
import lzma
import os
import tempfile
import uuid
import zlib
from pathlib import Path

BLOCK_SIZE = 1024 * 1024
CODECS = {
    "zlib-v1": (zlib.compress, zlib.decompress),
    "xz-v1": (lzma.compress, lzma.decompress),
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def publish(path, data):
    """Publish a complete file without replacing a concurrent writer."""
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        temp = Path(staging) / "data"
        temp.write_bytes(data)
        try:
            os.link(temp, path)
        except FileExistsError:
            return False
    return True


def read_block(path, size):
    codec, payload = path.read_bytes().split(b"\n", 1)
    data = CODECS[codec.decode("ascii")][1](payload)
    if len(data) != size or digest(data) != path.name:
        raise ValueError(f"Invalid block {path.name}")
    return data


def backup(image, repository, codec="zlib-v1", *, kind="raw", validate=None):
    compress = CODECS[codec][0]
    root = Path(repository)
    blocks = root / "blocks"
    blocks.mkdir(parents=True, exist_ok=True)
    entries = []
    size = stored = 0
    with open(image, "rb") as source:
        while data := source.read(BLOCK_SIZE):
            size += len(data)
            if not any(data):
                entries.append(None)
                continue
            key = digest(data)
            entries.append(key)
            path = blocks / key
            if not path.exists() and publish(path, codec.encode() + b"\n" + compress(data)):
                stored += 1
            else:
                read_block(path, len(data))
    if validate:
        validate()
    snapshot = uuid.uuid4().hex
    manifest = {"kind": kind, "version": 1, "size": size, "blocks": entries}
    if not publish(root / f"{snapshot}.json", json.dumps(manifest).encode()):
        raise FileExistsError(snapshot)
    return {"snapshot": snapshot, "new_blocks": stored, "bytes": size}


def restore(repository, snapshot, output, *, expected=None):
    root = Path(repository)
    target = Path(output)
    if uuid.UUID(snapshot).hex != snapshot:
        raise ValueError("Invalid snapshot ID")
    manifest = json.loads((root / f"{snapshot}.json").read_bytes())
    if expected and manifest.get("kind", "raw") != expected:
        raise ValueError("Wrong backup type")
    size = manifest["size"]
    entries = manifest["blocks"]
    if (manifest["version"] != 1 or type(size) is not int or size < 0
            or not isinstance(entries, list) or len(entries) != -(-size // BLOCK_SIZE)):
        raise ValueError("Invalid manifest")
    with tempfile.TemporaryDirectory(dir=target.parent) as staging:
        temp = Path(staging) / "image"
        with temp.open("wb") as dest:
            for index, key in enumerate(entries):
                length = min(BLOCK_SIZE, size - index * BLOCK_SIZE)
                if key is None:
                    dest.write(bytes(length))
                else:
                    if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
                        raise ValueError("Invalid block ID")
                    dest.write(read_block(root / "blocks" / key, length))
        os.link(temp, target)
    return manifest.get("kind", "raw")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    save = commands.add_parser("backup")
    save.add_argument("image")
    save.add_argument("repository")
    save.add_argument("--codec", choices=CODECS, default="zlib-v1")
    load = commands.add_parser("restore")
    load.add_argument("repository")
    load.add_argument("snapshot")
    load.add_argument("output")
    args = parser.parse_args()
    try:
        if args.command == "backup":
            print(json.dumps(backup(args.image, args.repository, args.codec)))
        else:
            restore(args.repository, args.snapshot, args.output)
    except (OSError, ValueError, KeyError, TypeError, zlib.error, lzma.LZMAError) as error:
        parser.exit(1, f"Error: {error}\n")
