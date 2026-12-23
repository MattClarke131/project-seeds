#!/usr/bin/env python3
"""Live, read-only view of a rolling Talos upgrade.

Changes nothing. It watches the cluster and infers each node's phase from
what it sees, so the upgrade itself can be run by hand or by another tool.

Usage: scripts/talos-status.py [--target v1.14.6] [--interval SECONDS] [--hold NODE ...] [--log FILE] [--once]
  --interval  seconds between redraws (default: DEFAULT_INTERVAL)
  --target  version being upgraded to (default: from `tofu.sh console`)
  --hold    nodes cordoned on purpose, so cordon alone does not mean draining
  --log     file whose last lines show under the current node (e.g. a tee'd upgrade)
"""
import argparse, json, re, statistics, subprocess, sys, threading, time
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOFU_DIR = REPO / "infrastructure/proxmox/opentofu"
STATE = REPO / ".local/state/talos-status.json"  # ignored by git
DEFAULT_INTERVAL = 1  # seconds between redraws
REFRESH_EVERY = 2  # seconds between kubectl queries, at most
HOSTS = ["livio", "nicholas", "razlo"]  # Proxmox hosts, in upgrade order
PHASES = ["drain + install", "reboot", "ready + verify", "pods settling"]
G, R, B, D = "32", "31", "94", "90"  # green, red, light blue, grey
# Typical node times from the v1.14.6 upgrade, so the first estimate is not blank.
SEED = {"_node": [141, 146, 171, 155, 126, 102, 100]}


def sh(*cmd, timeout=15):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except subprocess.TimeoutExpired:
        return ""


def paint(color, text):
    return f"\033[{color}m{text}\033[0m"


def clock(secs):
    return f"{int(secs) // 60}:{int(secs) % 60:02d}"


def target_version():
    out = subprocess.run([str(TOFU_DIR / "tofu.sh"), "console"], input="local.worker_install_image\n",
                         capture_output=True, text=True, cwd=TOFU_DIR, timeout=120).stdout
    if not out.strip():
        sys.exit(f"Could not read the version from tofu in {TOFU_DIR}. Run `./tofu.sh init` there, or pass --target.")
    return out.strip().splitlines()[-1].strip('"').rsplit(":", 1)[-1]


class Cluster:
    """Cached cluster facts, refreshed from kubectl and ssh."""

    def __init__(self):
        self.nodes, self.bad, self.pods_on, self.stall = {}, [], {}, {}
        self.ok = True

    def refresh(self):
        try:
            nodes = json.loads(sh("kubectl", "get", "nodes", "-o", "json"))["items"]
            pods = json.loads(sh("kubectl", "get", "pods", "-A", "-o", "json"))["items"]
        except ValueError:
            self.ok = False  # the API is briefly unreachable, for example during a control plane reboot
            return
        self.ok = True
        self.nodes = {
            n["metadata"]["name"].removeprefix("k8s-"): {
                "version": re.search(r"\((v[\d.]+)\)", n["status"]["nodeInfo"]["osImage"]).group(1),
                "ready": any(c["type"] == "Ready" and c["status"] == "True" for c in n["status"]["conditions"]),
                "cordoned": bool(n["spec"].get("unschedulable")),
                "cp": "node-role.kubernetes.io/control-plane" in n["metadata"]["labels"],
            } for n in nodes}
        self.bad, self.pods_on = [], {}
        for p in pods:
            node = p["spec"].get("nodeName", "").removeprefix("k8s-")
            owner = (p["metadata"].get("ownerReferences") or [{"kind": ""}])[0]["kind"]
            if owner not in ("DaemonSet", "Node") and p["status"]["phase"] != "Succeeded":
                self.pods_on[node] = self.pods_on.get(node, 0) + 1
            cs = p["status"].get("containerStatuses", [])
            if p["status"]["phase"] == "Succeeded" or (p["status"]["phase"] == "Failed" and owner == "Job"):
                continue
            if p["status"]["phase"] != "Running" or not all(c.get("ready") for c in cs):
                why = next((c["state"]["waiting"]["reason"] for c in cs if "waiting" in c.get("state", {})), p["status"]["phase"])
                self.bad.append((node or "unscheduled", why, p["metadata"]["name"].rsplit("-", 2)[0]))

    def sample_disks(self):
        for host in HOSTS:
            out = sh("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", f"root@{host}",
                     "grep ^full /proc/pressure/io", timeout=10)
            m = re.search(r"avg10=([\d.]+)", out)
            self.stall[host] = float(m[1]) if m else None


class Tracker:
    """Turns observations into phases, times them and remembers them."""

    def __init__(self, target, hold):
        self.target, self.hold = target, set(hold)
        saved = json.loads(STATE.read_text()) if STATE.exists() else {}
        self.nodes = saved.get("nodes", {}) if saved.get("target") == target else {}
        defaults = {**{p: [] for p in PHASES}, **SEED}
        self.history = {k: saved.get("history", {}).get(k, v) for k, v in defaults.items()}
        self.start = saved.get("start") if self.nodes else None
        self.healthy_polls = 0

    def phase(self, name, n, cl):
        if n["version"] == self.target and n["ready"] and not n["cordoned"]:
            return "settle" if self.nodes.get(name, {}).get("end") is None and name in self.nodes else "done"
        if not n["ready"]:
            return "reboot"
        if n["version"] == self.target:
            return "verify"
        if n["cordoned"] and (name not in self.hold or cl.pods_on.get(name, 0) == 0):
            return "drain"
        return "pending"

    def update(self, cl, now):
        if not cl.ok:
            return
        self.healthy_polls = self.healthy_polls + 1 if not cl.bad else 0
        names = {"drain": PHASES[0], "reboot": PHASES[1], "verify": PHASES[2], "settle": PHASES[3]}
        for name, n in cl.nodes.items():
            ph = self.phase(name, n, cl)
            rec = self.nodes.get(name)
            if ph in names and rec is None:
                self.start = self.start or now
                rec = self.nodes[name] = {"start": now, "phase": None, "phase_start": now, "times": {}, "end": None}
            if rec is None or rec["end"] is not None:
                continue
            if ph == "settle" and self.healthy_polls >= 3:
                self.close_phase(rec, now)
                rec["end"] = now
                self.history["_node"].append(now - rec["start"])
            elif ph in names and rec["phase"] != names[ph]:
                self.close_phase(rec, now)
                rec["phase"], rec["phase_start"] = names[ph], now
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({"target": self.target, "start": self.start, "nodes": self.nodes, "history": self.history}))

    def close_phase(self, rec, now):
        if rec["phase"]:
            took = now - rec["phase_start"]
            rec["times"][rec["phase"]] = took
            self.history[rec["phase"]].append(took)


def render(cl, tr, now, log):
    nodes = sorted(cl.nodes.items(), key=lambda kv: (kv[1]["cp"], HOSTS.index(kv[0].split("-")[0]) if kv[0].split("-")[0] in HOSTS else 9, kv[0]))
    finished = [k for k, _ in nodes if tr.phase(k, cl.nodes[k], cl) == "done" or tr.nodes.get(k, {}).get("end")]
    took = tr.history["_node"]
    cur = next((tr.nodes[k] for k, _ in nodes if k in tr.nodes and tr.nodes[k]["end"] is None), None)
    eta = "--"
    if took:
        left = statistics.median(took) * (len(nodes) - len(finished)) - (now - cur["start"] if cur else 0)
        eta = f"{datetime.now() + timedelta(seconds=max(left, 0)):%H:%M}"
    out = [f"Talos → {tr.target}    updated {datetime.now():%H:%M:%S}" + ("" if cl.ok else paint(R, "   API unreachable, showing last data")),
           f"Start {datetime.fromtimestamp(tr.start):%H:%M} | Elapsed {int(now - tr.start) // 60}m | Est. end {eta} | {len(finished)}/{len(nodes)} nodes complete"
           if tr.start else f"Waiting for the first node to start | {len(finished)}/{len(nodes)} nodes complete", ""]
    for name, n in nodes:
        rec, done = tr.nodes.get(name), name in finished
        if rec and rec["end"] is not None:
            out.append(paint(G, f"✓ {name:<14}{'done':<11}{clock(rec['end'] - rec['start'])}"))
        elif done:
            out.append(paint(G, f"✓ {name:<14}done"))
        elif rec:
            out.append(paint(B, f"▶ {name:<14}{'upgrading':<11}{clock(now - rec['start'])}"))
            idx = PHASES.index(rec["phase"]) if rec["phase"] in PHASES else 0
            for i, ph in enumerate(PHASES):
                t = rec["times"].get(ph) if i < idx else (now - rec["phase_start"] if i == idx else None)
                h = tr.history[ph]
                stats = f"min {clock(min(h))}  med {clock(statistics.median(h))}  max {clock(max(h))}" if h else ""
                color, mark = (G, "✓") if i < idx else (B, "▶") if i == idx else (D, "·")
                out.append(paint(color, f"  {mark} {ph:<18}{clock(t) if t is not None else '':<8}") + paint(D, stats))
                if i == idx:
                    groups = {}
                    for node, why, pod in cl.bad:
                        groups.setdefault((node, why), []).append(pod)
                    for (node, why), pods in sorted(groups.items()):
                        out.append(paint(R if why.endswith("Error") else D, f"      {len(pods)} on {node} {why}: {', '.join(sorted(set(pods))[:3])}"))
                    stall = ", ".join(f"{h} {v:.0f}%" for h, v in cl.stall.items() if v is not None)
                    if stall:
                        out.append(paint(D, f"      disk stall: {stall}"))
                    out += [paint(D, f"      {l[:90]}") for l in log]
        else:
            out.append(paint(D, f"· {name:<14}pending"))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target")
    ap.add_argument("--interval", type=float, default=DEFAULT_INTERVAL, help="seconds between redraws")
    ap.add_argument("--hold", nargs="*", default=[])
    ap.add_argument("--log", type=Path)
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    if args.interval <= 0:
        sys.exit("--interval must be above 0")
    tr = Tracker(args.target or target_version(), args.hold)
    cl = Cluster()
    if not args.once:
        threading.Thread(target=lambda: [(cl.sample_disks(), time.sleep(10)) for _ in iter(int, 1)], daemon=True).start()
    query_every = max(1, round(REFRESH_EVERY / args.interval))  # redraws per kubectl query
    tick = 0
    while True:
        if tick % query_every == 0:
            cl.refresh()
            tr.update(cl, time.time())
        log = args.log.read_text().splitlines()[-3:] if args.log and args.log.exists() else []
        frame = render(cl, tr, time.time(), log)
        print(frame if args.once else "\033[H\033[2J" + frame, flush=True)
        if args.once:
            return
        tick += 1
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
