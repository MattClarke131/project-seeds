# Talos upgrade

Upgrade the live fleet to the Talos version that `main` pins.

## Before you start

1. Merge the `talos_version` bump and pull.
2. Run `tofu apply` in `infrastructure/proxmox/opentofu` to refresh the node ISOs.
3. Optional: pre-pull the installer on each node with `talosctl image pull --namespace system <image>`.

## Rolling upgrade

Apps stay up. Each node drains, upgrades and returns before the next starts.

```sh
./upgrade.py --check            # read-only: show the plan and cluster health
./upgrade.py --limit 1          # try one node first
./upgrade.py                    # the rest
```

Watch from another terminal:

```sh
watch --color -n 1 cat ~/.local/state/talos-upgrade/status.txt
```

- **Stop early:** `touch ~/.local/state/talos-upgrade/stop` stops after the current node.
- **Rerun:** finished nodes are skipped.
- **Blocked:** the script stops and leaves the node as is. See `upgrade.log` beside the status file.

## Faster upgrade, with optional apps off

Drained pods pull images wherever they land, which is slow on razlo's disk.
Stopping optional apps took nodes from over 10 minutes to about 2.

```sh
./pause.py pause --dry-run      # list what would stop
./pause.py pause
./upgrade.py --cordon razlo
./pause.py restore
```

- **Downtime:** every app in `apps.json` is off, including Jellyfin, `ntfy` and outside access.
- **Databases:** both Postgres clusters hibernate. Nothing backs them up (#111).
- **Restore:** `paused.json` records what `pause` changed. `restore` undoes only that.
