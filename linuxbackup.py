"""Linux filesystem and PostgreSQL backups using diskbackup."""
import argparse
import uuid
from datetime import datetime
import json
import subprocess
import tempfile
from pathlib import Path

import diskbackup

TAR = ["tar", "--numeric-owner", "--acls", "--xattrs", "--xattrs-include=*",
       "--selinux", "--sparse"]


def snapshot_volume(repo, volume, capacity):
    origin = Path(volume)
    name = "backup_" + uuid.uuid4().hex
    device = origin.parent / name
    subprocess.run(["lvcreate", "--snapshot", "--size", capacity, "--name", name,
                    str(origin)], check=True)
    try:
        subprocess.run(["udevadm", "settle"], check=True)
        def validate():
            state = subprocess.check_output(["lvs", "--noheadings", "-o", "lv_attr", device],
                                        text=True).strip()
            if state[4:5] != "a":
                raise ValueError("Snapshot became invalid")
        return diskbackup.backup(device, repo, kind="lvm", validate=validate)
    finally:
        subprocess.run(["lvremove", "--yes", device], check=True)


def base_backup(repo):
    with tempfile.TemporaryDirectory(dir=repo) as staging:
        cluster = Path(staging) / "cluster"
        subprocess.run(["pg_basebackup", "-D", cluster, "-X", "stream",
                        "--no-password"], check=True)
        subprocess.run(["pg_verifybackup", cluster], check=True)
        return capture(repo, "base", cluster)


def pitr(repo, snapshot, target, wal, timestamp):
    when = datetime.fromisoformat(timestamp)
    if when.tzinfo is None:
        raise ValueError("Specify a timezone offset")
    archive = Path(wal).resolve(strict=True)
    if not archive.is_dir() or not all(c.isascii() and (c.isalnum() or c in "/._-")
                                      for c in archive.as_posix()):
        raise ValueError("Use a simple absolute WAL directory path")
    destination = Path(target).absolute()
    with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
        data = Path(staging) / "data"
        recover(repo, snapshot, data, expected="base")
        config = data / "postgresql.auto.conf"
        with config.open("a") as stream:
            stream.write(f"""
restore_command = 'cp {archive.as_posix()}/%f %p'
recovery_target_time = '{when.isoformat()}'
recovery_target_action = 'pause'
archive_mode = 'off'
""")
        (data / "recovery.signal").touch()
        if destination.exists():
            raise FileExistsError(destination)
        data.rename(destination)


def capture(repo, kind, source):
    with tempfile.TemporaryDirectory(dir=repo) as staging:
        archive = Path(staging) / "archive"
        if kind in ("linux", "base"):
            root = Path(source).resolve(strict=True)
            if not root.is_dir():
                raise ValueError("Expected a directory")
            command = TAR + ["--create", "--one-file-system", "--file", str(archive)]
            if repo.is_relative_to(root):
                if repo == root:
                    raise ValueError("Repository cannot be the source")
                command.append("--exclude=./" + str(repo.relative_to(root)))
            command += ["-C", str(root), "."]
        else:
            command = ["pg_dump", "--format=custom", "--compress=0",
                       "--file", str(archive), "--dbname", source]
        subprocess.run(command, check=True)
        return diskbackup.backup(archive, repo, kind=kind)


def recover(repo, snapshot, target, expected=None):
    with tempfile.TemporaryDirectory(dir=repo) as staging:
        archive = Path(staging) / "archive"
        kind = diskbackup.restore(repo, snapshot, archive, expected=expected)
        if kind == "postgres":
            subprocess.run(["pg_restore", "--single-transaction", "--exit-on-error",
                            "--dbname", target, str(archive)], check=True)
        elif kind in ("linux", "base"):
            destination = Path(target)
            destination.mkdir()
            subprocess.run(TAR + ["--extract", "--same-owner", "--same-permissions",
                                  "--file", str(archive), "-C", str(destination)], check=True)
        else:
            raise ValueError("Use diskbackup.py to restore raw images")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    for kind in ("linux", "postgres"):
        commands.add_parser(kind).add_argument("source")
    lvm = commands.add_parser("lvm")
    lvm.add_argument("volume")
    lvm.add_argument("capacity")
    commands.add_parser("base")
    point = commands.add_parser("pitr")
    for argument in ("snapshot", "target", "wal", "timestamp"):
        point.add_argument(argument)
    restore = commands.add_parser("restore")
    restore.add_argument("snapshot")
    restore.add_argument("target")
    commands.add_parser("list")
    args = parser.parse_args()
    repo = args.repo.resolve()
    if args.action == "list":
        for path in sorted(repo.glob("*.json")):
            info = json.loads(path.read_bytes())
            print(path.stem, info.get("kind", "raw"), info["size"])
    elif args.action == "restore":
        recover(repo, args.snapshot, args.target)
    else:
        repo.mkdir(mode=0o700, parents=True, exist_ok=True)
        if args.action == "lvm":
            result = snapshot_volume(repo, args.volume, args.capacity)
        elif args.action == "base":
            result = base_backup(repo)
        elif args.action == "pitr":
            pitr(repo, args.snapshot, args.target, args.wal, args.timestamp)
            return
        else:
            result = capture(repo, args.action, args.source)
        print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))
