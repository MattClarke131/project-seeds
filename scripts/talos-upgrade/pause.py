#!/usr/bin/env python3
"""Stop optional apps before an upgrade, and put them back afterwards."""
import argparse, json, sys, time

from upgrade import HERE, STATE_DIR, kube, pods_problem, run, wait, cnpg_problem, jellyfin_busy

STATE = STATE_DIR / "paused.json"
APPS = json.loads((HERE / "apps.json").read_text())
DRY = False


def change(*cmd):
    if DRY:
        print("would run:", " ".join(cmd))
    else:
        run(list(cmd))


def flux_objects(stage):
    for name in stage.get("kustomizations", []):
        yield "kustomization", "flux-system", name
    for ref in stage.get("helmreleases", []):
        yield ("helmrelease", *ref.split("/"))


def expand(ref):
    ns, kind, name = ref.split("/")
    if name != "*":
        return [(ns, kind, name)]
    return [(ns, kind, i["metadata"]["name"]) for i in kube("get", kind, "-n", ns)["items"]]


def snapshot():
    """Record everything pause will touch, as it is now."""
    state = {"databases": [], "flux": [], "stages": []}
    for ref in APPS["databases"]:
        ns, name = ref.split("/")
        meta = kube("get", "clusters.postgresql.cnpg.io", name, "-n", ns)["metadata"]
        if meta.get("annotations", {}).get("cnpg.io/hibernation") != "on":
            state["databases"].append([ns, name])

    def active(kind, ns, name):
        return not kube("get", kind, name, "-n", ns)["spec"].get("suspend", False)

    state["flux"] = [["kustomization", "flux-system", n] for n in APPS["database_kustomizations"]
                     if active("kustomization", "flux-system", n)]
    for stage in APPS["stages"]:
        record = {"name": stage["name"], "flux": [], "workloads": [], "cronjobs": []}
        record["flux"] = [list(o) for o in flux_objects(stage) if active(*o)]
        for ref in stage.get("workloads", []):
            for ns, kind, name in expand(ref):
                replicas = kube("get", kind, name, "-n", ns)["spec"].get("replicas", 1)
                if replicas:
                    record["workloads"].append([ns, kind, name, replicas])
        for ref in stage.get("cronjobs", []):
            ns, name = ref.split("/")
            if active("cronjob", ns, name):
                record["cronjobs"].append([ns, name])
        state["stages"].append(record)
    return state


def suspend_cronjob(ns, name, value):
    change("kubectl", "patch", "cronjob", name, "-n", ns, "-p", json.dumps({"spec": {"suspend": value}}))


def hibernate(ns, name, value):
    change("kubectl", "annotate", "clusters.postgresql.cnpg.io", name, "-n", ns,
           f"cnpg.io/hibernation={value}", "--overwrite")


def pause(force):
    if STATE.exists():
        sys.exit(f"already paused (see {STATE}). Run: pause.py restore")
    pods = kube("get", "pods", "-n", "jellyfin")["items"]
    if not force and any(jellyfin_busy(p["spec"].get("nodeName")) for p in pods):
        sys.exit("Jellyfin is streaming. Use --force to stop it anyway.")
    state = snapshot()
    # Saved before the first change, so a half-finished pause can still be restored.
    if not DRY:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, indent=2))
    # Suspend all of Flux first, or it restarts what we stop.
    for kind, ns, name in state["flux"] + [o for s in state["stages"] for o in s["flux"]]:
        change("flux", "suspend", kind, name, "-n", ns)
    for stage in reversed(state["stages"]):
        for ns, name in stage["cronjobs"]:
            suspend_cronjob(ns, name, True)
        for ns, kind, name, _ in stage["workloads"]:
            change("kubectl", "scale", kind, name, "-n", ns, "--replicas=0")
    for ns, name in state["databases"]:
        hibernate(ns, name, "on")
    print("paused. Restore with: pause.py restore")


def restore():
    if not STATE.exists():
        sys.exit("nothing to restore")
    state = json.loads(STATE.read_text())

    def resume(objects):
        for kind, ns, name in objects:
            change("flux", "resume", kind, name, "-n", ns, "--wait=false")

    def settle(label, check):
        if DRY:
            return
        time.sleep(45)
        wait(label, check, 30)
        print(f"{label}: healthy")

    for ns, name in state["databases"]:
        hibernate(ns, name, "off")
    settle("databases", cnpg_problem)
    resume(state["flux"])
    # One stage at a time, so slow disks are not swamped with image pulls.
    for stage in state["stages"]:
        resume(stage["flux"])
        for ns, kind, name, replicas in stage["workloads"]:
            change("kubectl", "scale", kind, name, "-n", ns, f"--replicas={replicas}")
        for ns, name in stage["cronjobs"]:
            suspend_cronjob(ns, name, False)
        settle(stage["name"], pods_problem)
    if not DRY:
        STATE.unlink()
    print("restored")


def main():
    global DRY
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=["pause", "restore"])
    ap.add_argument("--dry-run", action="store_true", help="print the changes without making them")
    ap.add_argument("--force", action="store_true", help="pause even if Jellyfin is streaming")
    args = ap.parse_args()
    DRY = args.dry_run
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    pause(args.force) if args.action == "pause" else restore()


if __name__ == "__main__":
    main()
