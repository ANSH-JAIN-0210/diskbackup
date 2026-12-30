# DiskBackup

Python 3.10+ backup and recovery CLI. Use a private, trusted repository on a separate filesystem supporting hard links. Snapshots reference SHA-256 hashes of 1 MiB blocks. Zero blocks consume no payload space. Each block stores its own versioned compression codec. Restore checks length and digest before publishing a file.

## Linux and PostgreSQL

Use GNU tar, matching PostgreSQL 15+ client tools and libpq authentication. Run as an account with access to both source and repository. Allow space for a complete temporary archive, or two for base backups. Each command prints a snapshot ID.

    python3 linuxbackup.py /mnt/repo linux /home
    python3 linuxbackup.py /mnt/repo postgres inventory
    python3 linuxbackup.py /mnt/repo list
    python3 linuxbackup.py /mnt/repo restore FILE_ID /mnt/recovered
    python3 linuxbackup.py /mnt/repo restore DB_ID empty_database

Create the empty database first. Use a new filesystem destination. Run as root for ownership and ACL restoration. Capture each mount separately. Stop writers for consistency or use a snapshot. A logical dump covers one database.

## LVM and whole disks

For a classic LVM volume, run as root with LVM2 and udev. Size the snapshot for writes during capture. The temporary snapshot is removed on exit. Quiesce applications first for application consistency.

    python3 linuxbackup.py /mnt/repo lvm /dev/vg/root 10G
    python3 diskbackup.py restore /mnt/repo LV_ID root.img

For bare-metal recovery boot a rescue system and capture the entire offline disk including its partition table and boot partitions. Use a separate repository disk. Restore to a new image, then use a rescue imaging tool to write that image to a dedicated replacement disk of matching geometry. Verify the target and boot configuration before starting the recovered host.

    python3 diskbackup.py backup /dev/sda /mnt/repo
    python3 diskbackup.py restore /mnt/repo DISK_ID disk.img

## PostgreSQL point-in-time recovery

Use a single cluster without external tablespaces. Configure continuous WAL archiving before taking the base backup. Keep every required segment and timeline history file. Use a replication role and run recovery as the PostgreSQL OS user.

    python3 linuxbackup.py /mnt/repo base
    python3 linuxbackup.py /mnt/repo pitr BASE_ID /srv/recovery /srv/wal 2026-12-30T09:15:00+00:00

Choose a target after the base backup completed. The command prepares a new data directory with recovery.signal and a restore command. Start the matching PostgreSQL version on an isolated host with the archive mounted read-only. Check logs and inspect the recovered data at the pause point before resuming recovery.

## Tests

    python3 -m unittest -v

The Linux workflow exercises GNU tar and PostgreSQL logical recovery. Unit tests simulate LVM cleanup and PITR configuration. Test boot and WAL replay in a disposable environment before relying on them.
