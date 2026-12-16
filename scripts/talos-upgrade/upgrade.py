#!/usr/bin/env python3
"""Rolling Talos upgrade, one node at a time, with a live status file."""
import argparse, json, os, re, statistics, subprocess, sys, threading, time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOFU_DIR = HERE.parents[1] / "infrastructure/proxmox/opentofu"
STATE_DIR = Path.home() / ".local/state/talos-upgrade"
STATUS = STATE_DIR / "status.txt"
LOG = STATE_DIR / "upgrade.log"
STOP = STATE_DIR / "stop"
HISTORY = STATE_DIR / "step-times.json"
NODE_TIMES = STATE_DIR / "node-times.json"

# Proxmox hosts in upgrade order. The slowest disk goes last.
HOST_ORDER = ["livio", "nicholas", "razlo"]

GREEN, RED, BLUE, GREY = "32", "31", "94", "90"
COLORS = {"✓": GREEN, "✗": RED, "▶": BLUE, "·": GREY, "–": GREY}


def paint(color, text):
    return f"\033[{color}m{text}\033[0m"


def note_color(msg):
    return RED if any(w in msg.lower() for w in ("error", "fail", "timed out", "unhealthy", "not ready")) else GREY


CP_IPS = {}  # filled by discover()


class Blocked(Exception):
    pass


NOTES = []


def note(msg):
    msg = msg.strip()
    if msg and (not NOTES or NOTES[-1] != msg):
        NOTES.append(msg)
        del NOTES[:-3]


def stream(cmd, timeout):
    """Run a long command, showing each output line as it arrives."""
    with open(LOG, "a") as log:
        log.write(f"{datetime.now():%T} $ {' '.join(cmd)}\n")
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        timer = threading.Timer(timeout, p.kill)
        timer.start()
        last = ""
        for line in p.stdout:
            log.write(line)
            log.flush()
            note(line)
            last = line.strip() or last
        p.wait()
        timer.cancel()
    if p.returncode:
        raise Blocked(f"{' '.join(cmd[:4])}: {last[:120] or p.returncode}")


def run(cmd, timeout=120, check=True, cwd=None, stdin=None):
    with open(LOG, "a") as log:
        log.write(f"{datetime.now():%T} $ {' '.join(cmd)}\n")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd, input=stdin)
    except subprocess.TimeoutExpired:
        raise Blocked(f"timed out: {' '.join(cmd[:4])}")
    if check and p.returncode:
        with open(LOG, "a") as log:
            log.write(p.stderr[-3000:] + "\n")
        tail = p.stderr.strip().splitlines()
        raise Blocked(f"{' '.join(cmd[:4])}: {tail[-1][:120] if tail else p.returncode}")
    return p.stdout


def discover():
    """Return (short name, ip, is control plane) for every node, in upgrade order."""
    nodes = []
    for n in kube("get", "nodes")["items"]:
        ip = next(a["address"] for a in n["status"]["addresses"] if a["type"] == "InternalIP")
        cp = "node-role.kubernetes.io/control-plane" in n["metadata"]["labels"]
        nodes.append((n["metadata"]["name"].removeprefix("k8s-"), ip, cp))
    CP_IPS.update({name: ip for name, ip, cp in nodes if cp})
    # The etcd leader goes last, so leadership moves only once.
    rows = run(["talosctl", "-n", ",".join(CP_IPS.values()), "etcd", "status"]).splitlines()[1:]
    leader = next((r.split()[0] for r in rows if len(set(re.findall(r"\b[0-9a-f]{16}\b", r))) == 1), None)

    def order(node):
        name, ip, cp = node
        host = name.split("-")[0]
        rank = HOST_ORDER.index(host) if host in HOST_ORDER else len(HOST_ORDER)
        return (cp, ip == leader, rank, name)

    return sorted(nodes, key=order)


def talos(ip, *args, live=False, **kw):
    # Never use the target node as the API endpoint, since it reboots.
    endpoint = next(v for v in CP_IPS.values() if v != ip)
    cmd = ["talosctl", "-e", endpoint, "-n", ip, *args]
    return stream(cmd, kw["timeout"]) if live else run(cmd, **kw)


def kube(*args):
    return json.loads(run(["kubectl", *args, "-o", "json"]))


def wait(what, check, minutes=15):
    end, last = time.time() + minutes * 60, ""
    while time.time() < end:
        try:
            problem = check()
        except Blocked as e:
            problem = str(e)
        if not problem:
            return
        last = problem
        note(problem)
        time.sleep(10)
    raise Blocked(f"{what}: {last}")


def nodes_problem():
    bad = [n["metadata"]["name"] for n in kube("get", "nodes")["items"]
           if not any(c["type"] == "Ready" and c["status"] == "True" for c in n["status"]["conditions"])]
    return f"not Ready: {', '.join(bad)}" if bad else ""


def pods_problem():
    bad = []
    for p in kube("get", "pods", "-A")["items"]:
        s = p["status"]
        if s.get("phase") == "Succeeded":
            continue
        if s.get("phase") == "Failed" and any(o["kind"] == "Job" for o in p["metadata"].get("ownerReferences", [])):
            continue
        if s.get("phase") != "Running" or not all(c.get("ready") for c in s.get("containerStatuses", [])):
            node = p["spec"].get("nodeName", "unscheduled").removeprefix("k8s-")
            bad.append(f"{p['metadata']['name'].rsplit('-', 2)[0]} on {node}")
    return f"{len(bad)} pods unhealthy: {', '.join(bad[:3])}" if bad else ""


def cnpg_clusters():
    return [c for c in kube("get", "clusters.postgresql.cnpg.io", "-A")["items"]
            if c["metadata"].get("annotations", {}).get("cnpg.io/hibernation") != "on"]


def cnpg_problem():
    for c in cnpg_clusters():
        st = c.get("status", {})
        if st.get("readyInstances") != c["spec"]["instances"] or st.get("currentPrimary") != st.get("targetPrimary"):
            return f"Postgres {c['metadata']['name']} not healthy"
    return ""


def etcd_problem():
    ips = ",".join(CP_IPS.values())
    rows = run(["talosctl", "-n", ips, "etcd", "status"]).strip().splitlines()[1:]
    if len(rows) != 3:
        return f"etcd answered from {len(rows)}/3 members"
    alarms = run(["talosctl", "-n", ips, "etcd", "alarm", "list"]).strip()
    return f"etcd alarm: {alarms.splitlines()[-1]}" if alarms else ""


def version(ip):
    out = talos(ip, "version", "--short")
    tags = [l.split()[-1] for l in out.split("Server:")[-1].splitlines() if "Tag" in l]
    return tags[0] if tags else "unknown"


def extensions(ip):
    out, dec, names, i = talos(ip, "get", "extensions", "-o", "json"), json.JSONDecoder(), set(), 0
    while i < len(out.rstrip()):
        obj, i = dec.raw_decode(out, i)
        names.add(obj["spec"]["metadata"]["name"])
        while i < len(out) and out[i].isspace():
            i += 1
    return names


def install_image_ok(ip, image):
    return f"image: {image}" in talos(ip, "get", "machineconfig", "v1alpha1", "-o", "yaml")


def cordoned(name):
    return kube("get", "node", name)["spec"].get("unschedulable", False)


def jellyfin_busy(node):
    pods = kube("get", "pods", "-n", "jellyfin")["items"]
    pod = next((p["metadata"]["name"] for p in pods if p["spec"].get("nodeName") == node
                and p["metadata"]["name"].startswith("jellyfin-")
                and not p["metadata"]["name"].startswith("jellyfin-mcp")), None)
    if not pod:
        return False
    out = run(["kubectl", "exec", "-n", "jellyfin", pod, "--", "sh", "-c",
               "for f in /proc/[0-9]*/fd/*; do readlink \"$f\"; done 2>/dev/null | grep -c '^/media/' || true"])
    return out.strip() != "0"


def promote_away(node):
    moved = False
    for c in cnpg_clusters():
        ns, name = c["metadata"]["namespace"], c["metadata"]["name"]
        pods = kube("get", "pods", "-n", ns, "-l", f"cnpg.io/cluster={name}")["items"]
        on = {p["metadata"]["name"]: p["spec"].get("nodeName") for p in pods}
        if on.get(c["status"]["currentPrimary"]) != node:
            continue
        target = next((p for p, n in on.items() if n != node), None)
        if not target:
            raise Blocked(f"no replica to promote for {name}")
        run(["kubectl", "cnpg", "promote", name, target, "-n", ns])
        wait("promotion", lambda: cnpg_problem() or (
            "" if kube("get", "clusters.postgresql.cnpg.io", name, "-n", ns)["status"]["currentPrimary"] == target
            else f"{target} not primary yet"), 10)
        moved = True
    return moved


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


class Board:
    def __init__(self, names, target):
        self.target = target
        self.history = load_json(HISTORY)
        self.start = time.time()
        self.lock = threading.Lock()
        self.nodes = {n: {"state": "pending", "start": None, "took": None, "steps": []} for n in names}

    def render(self):
        now = time.time()
        done = [n for n in self.nodes.values() if n["state"] == "done"]
        timed = [n["took"] for n in done if n["took"]]
        eta = "--"
        if timed:
            left = statistics.median(timed) * (len(self.nodes) - len(done))
            active = next((n for n in self.nodes.values() if n["state"] == "upgrading"), None)
            if active:
                left = max(left - (now - active["start"]), 0)
            eta = f"{datetime.now() + timedelta(seconds=left):%H:%M}"
        lines = [
            f"Talos → {self.target}    updated {datetime.now():%H:%M:%S}",
            f"Start {datetime.fromtimestamp(self.start):%H:%M} | Elapsed {int(now - self.start) // 60}m"
            f" | Est. end {eta} | {len(done)}/{len(self.nodes)} nodes complete",
            "",
        ]
        marks = {"done": "✓", "upgrading": "▶", "blocked": "✗", "pending": "·"}
        for name, n in self.nodes.items():
            took = n["took"] if n["took"] is not None else (now - n["start"] if n["start"] else None)
            t = "" if took is None else f"{int(took) // 60}m{int(took) % 60:02d}s"
            mark = marks[n["state"]]
            lines.append(paint(COLORS[mark], f"{mark} {name:<14}{n['state']:<11}{t}".rstrip()))
            if n["state"] in ("upgrading", "blocked"):
                for s in n["steps"]:
                    d = s["took"] if s["took"] is not None else (now - s["start"] if s["start"] else None)
                    d = "skipped" if s["mark"] == "–" else ("" if d is None else f"{int(d) // 60}:{int(d) % 60:02d}")
                    lines.append(paint(COLORS[s["mark"]], f"  {s['mark']} {s['name']:<30}{d:<7}".rstrip()))
                    past = self.history.get(s["name"])
                    if past:
                        mm = lambda v: f"{int(v) // 60}:{int(v) % 60:02d}"
                        lines[-1] = paint(COLORS[s["mark"]], f"  {s['mark']} {s['name']:<30}{d:<7}") + paint(
                            GREY, f"min {mm(min(past))}  med {mm(statistics.median(past))}  max {mm(max(past))}")
                    if s["mark"] in ("▶", "✗"):
                        lines += [paint(note_color(m), f"      {m[:90]}") for m in list(NOTES)]
                if n.get("error"):
                    lines.append(paint(RED, f"  {n['error']}"))
        return "\n".join(lines) + "\n"

    def write(self):
        with self.lock:
            tmp = STATUS.with_suffix(".tmp")
            with open(tmp, "w") as f:
                f.write(self.render())
            os.replace(tmp, STATUS)

    def ticker(self):
        while True:
            self.write()
            time.sleep(1)


def upgrade(board, name, ip, image):
    target = board.target
    node = f"k8s-{name}"
    cp = name in CP_IPS
    state = board.nodes[name]
    before = {}

    def health():
        for check in (nodes_problem, cnpg_problem, etcd_problem, pods_problem):
            wait("cluster not healthy", check, 5)
        if jellyfin_busy(node):
            raise Blocked("Jellyfin is streaming from this node")
        before["ext"] = extensions(ip)
        before["done"] = version(ip) == target

    def drain():
        if before["done"]:
            return False
        stream(["kubectl", "drain", node, "--ignore-daemonsets", "--delete-emptydir-data", "--timeout=15m"], 960)

    def install():
        if before["done"]:
            return False
        talos(ip, "upgrade", "--image", image, "--drain=false", "--progress", "plain", live=True, timeout=1900)

    def verify():
        wait("version", lambda: "" if version(ip) == target else "still on old version", 5)
        missing = before["ext"] - extensions(ip)
        if missing:
            raise Blocked(f"missing extensions: {', '.join(sorted(missing))}")

    def patch():
        # A merge patch, because JSON patches fail on multi-document configs.
        talos(ip, "patch", "mc", "-p", json.dumps({"machine": {"install": {"image": image}}}))

    ready = lambda: wait("node Ready", nodes_problem)
    steps = [("check cluster health", health)]
    if cp:
        steps.append(("check etcd before", lambda: wait("etcd", etcd_problem, 5)))
    else:
        steps.append(("promote Postgres replica", lambda: promote_away(node)))
    steps += [
        ("drain node", drain),
        ("install + reboot", install),
        ("wait for Ready", ready),
        ("verify version + extensions", verify),
        ("patch install image", patch),
        ("uncordon", lambda: run(["kubectl", "uncordon", node]) and None),
        ("wait for all cluster pods", lambda: wait("pods", pods_problem, 45)),
        ("check etcd after", lambda: wait("etcd", etcd_problem)) if cp
        else ("check Postgres health", lambda: wait("Postgres", cnpg_problem)),
    ]
    state.update(state="upgrading", start=time.time(),
                 steps=[{"name": s, "mark": "·", "start": None, "took": None} for s, _ in steps])
    for row, (_, fn) in zip(state["steps"], steps):
        NOTES.clear()
        row.update(mark="▶", start=time.time())
        board.write()
        try:
            result = fn()
        except Exception as e:
            row.update(mark="✗", took=time.time() - row["start"])
            state.update(state="blocked", took=time.time() - state["start"], error=str(e))
            board.write()
            raise
        row.update(mark="–" if result is False else "✓", took=time.time() - row["start"])
    state.update(state="done", took=time.time() - state["start"])
    for row in state["steps"]:
        if row["mark"] == "✓":
            board.history.setdefault(row["name"], []).append(row["took"])
    with open(HISTORY, "w") as f:
        json.dump(board.history, f)
    times = load_json(NODE_TIMES)
    times[name] = state["took"]
    with open(NODE_TIMES, "w") as f:
        json.dump(times, f)
    board.write()


def install_images(tofu_dir):
    images = {}
    for role in ("control_plane", "worker"):
        out = run(["tofu", "console"], cwd=tofu_dir, stdin=f"local.{role}_install_image\n")
        images[role] = out.strip().splitlines()[-1].strip('"')
    tags = {i.rsplit(":", 1)[-1] for i in images.values()}
    if len(tags) != 1 or not next(iter(tags)).startswith("v"):
        sys.exit(f"tofu did not return one Talos version: {images}")
    return images, tags.pop()


def main():
    ap = argparse.ArgumentParser(description="Rolling Talos upgrade, one node at a time.")
    ap.add_argument("--limit", type=int, help="upgrade at most this many nodes")
    ap.add_argument("--nodes", nargs="+", metavar="NAME", help="upgrade only these, e.g. livio-w2")
    ap.add_argument("--cordon", metavar="HOST", help="keep drained pods off this host's workers until their turn")
    ap.add_argument("--check", action="store_true", help="read-only: show the plan and cluster health")
    ap.add_argument("--tofu-dir", type=Path, default=TOFU_DIR, help="initialized proxmox OpenTofu directory")
    args = ap.parse_args()

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    images, target = install_images(args.tofu_dir)
    nodes = discover()
    unknown = set(args.nodes or []) - {n for n, _, _ in nodes}
    if unknown:
        sys.exit(f"unknown nodes: {', '.join(sorted(unknown))}")

    board = Board([n for n, _, _ in nodes], target)
    todo = []
    for name, ip, cp in nodes:
        image = images["control_plane" if cp else "worker"]
        if version(ip) == target and install_image_ok(ip, image) and not cordoned(f"k8s-{name}"):
            board.nodes[name].update(state="done", took=load_json(NODE_TIMES).get(name))
        elif not args.nodes or name in args.nodes:
            todo.append((name, ip, image))
    # Every node still waiting, including those beyond this run's --limit or --nodes.
    waiting = [n for n, _, _ in nodes if board.nodes[n]["state"] != "done"]
    todo = todo[:args.limit]

    if args.check:
        for check in (nodes_problem, cnpg_problem, etcd_problem, pods_problem):
            print(check.__name__.removesuffix("_problem"), check() or "ok")
        print("would upgrade:", ", ".join(n for n, _, _ in todo) or "nothing")
        print(board.render())
        return

    held = []
    if args.cordon:
        held = [f"k8s-{n}" for n in waiting
                if n.startswith(args.cordon + "-") and n not in CP_IPS and not cordoned(f"k8s-{n}")]
    STOP.unlink(missing_ok=True)
    threading.Thread(target=board.ticker, daemon=True).start()
    failed = None
    try:
        for node in held:
            run(["kubectl", "cordon", node])
        for name, ip, image in todo:
            if STOP.exists():
                break
            try:
                upgrade(board, name, ip, image)
            except Exception as e:
                failed = f"k8s-{name}"
                sys.exit(f"blocked on {name}: {e}")
    finally:
        # Leave a failed node as it is, for inspection.
        for node in held:
            if node != failed:
                run(["kubectl", "uncordon", node], check=False)
        board.write()


if __name__ == "__main__":
    main()
