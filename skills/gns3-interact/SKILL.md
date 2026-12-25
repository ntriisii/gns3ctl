---
name: gns3-interact
description: Operate GNS3 v3 labs via the stateless gns3ctl CLI with minimal context overhead, compact plain-text queries, WebSocket console execution, and reusable Python automation scripts.
---

# gns3ctl Skill (`gns3-interact`)

Use `gns3ctl` for GNS3 v3 topology management, device configuration, and WebSocket console (`/console/ws`) queries. It is **stateless** (no workspace config files) and prints compact plain text by default; pass `--json` only when parsing stdout inside a script.

---

## 1. Minimal-Context Rules

1. **Act directly when targets are known.** If the user named the devices, run `gns3ctl send` / `gns3ctl config` right away—skip pre-checks like `server version`, `project list`, or `node list`.
2. **One snapshot when state is unknown.** Run `gns3ctl status` (or `gns3ctl status -l` if links are needed) instead of chaining separate list calls.
3. **Target projects statelessly.** Resolution order is `-p <name>` (global or per subcommand) > `GNS3_PROJECT` env var > sole open project on the server. When multiple labs are open, run `gns3ctl -p LabA ...` and `gns3ctl -p LabB ...` concurrently—no project switching needed.
4. **Narrow every listing.** Never list all projects just to find an active lab; use `gns3ctl project list --open`. Filter other queries with `--started`, `--stopped`, `--names`, `--free`, `--connected`, or `--filter <substr>`.
5. **Keep default plain text.** Reserve `--json` strictly for Python scripts consuming structured output.
6. **Filter on the device.** Append CLI pipes inside `gns3ctl send` (e.g., `| include ^O`, `| section router bgp`, `| exclude unassigned`) rather than pulling full configs or tables.
7. **Batch targets.** Pass comma-separated names (`R1,R2,R3`) or `--all` (automatically targets started text-console nodes in parallel).
8. **Address by name, not UUID.** Projects, templates, nodes, ports (`f0/0`, `s2/0`, `e0`, `Gi0/1`), links (`R1:f0/0`), and snapshots all accept human-readable names.

---

## 2. Command Reference

```bash
# Context & health
gns3ctl status                    # Active project + nodes (auto if 1 open)
gns3ctl status -l                 # Active project + nodes + links
gns3ctl -p LabA status -l         # Target a specific open lab (-p works anywhere)
gns3ctl project list --open       # Only open projects
gns3ctl project open <name>       # Open a closed project
gns3ctl doctor                    # Diagnose URL and list open labs

# Console queries & config (parallel across comma-list or --all)
gns3ctl send R1 "show ip int brief | exclude unassigned"
gns3ctl send R1,R2,R3 "show ip ospf neighbor"
gns3ctl send --all "show version | include uptime"
gns3ctl config R1 --cmd "int lo0;ip add 1.1.1.1 255.255.255.255" --save -q
gns3ctl config R1 --file r1.cfg --save -q
gns3ctl send R1 --file commands.txt --conf --save --no-pager
gns3ctl console attach R1         # Interactive (Ctrl-] to detach)
gns3ctl console reset R1          # Add --all for every node

# Nodes
gns3ctl node list --started       # Compact: name, type, status, console
gns3ctl node list --names         # Names only
gns3ctl node ports R1 --free      # Unconnected ports only
gns3ctl node create -t c7200 -n R1 --x 0 --y 0
gns3ctl node create-raw --name SW1 --node-type ethernet_switch
gns3ctl node set R1 --ram 512 --slot 1=PA-2FE-TX
gns3ctl node start R1,R2          # Waits for prompt (--no-wait returns fast)
gns3ctl node stop R1,R2
gns3ctl node delete R1,R2

# Links & captures
gns3ctl link list
gns3ctl link connect R1:f0/0 SW1:e0
gns3ctl link disconnect R1:f0/0
gns3ctl link update R1:f0/0 --delay 20 --jitter 5 --loss 1
gns3ctl link suspend R1:f0/0
gns3ctl link resume R1:f0/0
gns3ctl link capture start R1:f0/0
gns3ctl link capture stop R1:f0/0
gns3ctl link capture download R1:f0/0 --out r1.pcap

# Templates, snapshots, files, drawings
gns3ctl template list --filter c7200
gns3ctl project snapshot create before_bgp    # Requires stopped nodes
gns3ctl project snapshot restore before_bgp
gns3ctl file read R1 configs/i1_startup-config.cfg   # Raw text by default
gns3ctl file write R1 configs/i1_startup-config.cfg --from-file r1.cfg
gns3ctl drawing create --type text --x 100 --y 50 --text "Area 0"
```

Defaults to `http://localhost:3080` (`admin`/`admin`); override with `GNS3_URL` or `--host`/`--port` for a remote server.

---

## 3. Token-Saving CLI Examples

```bash
# 1. One snapshot instead of separate project/node/link calls
#    Avoid: gns3ctl project list --json && gns3ctl node list --json && gns3ctl link list --json
gns3ctl status -l

# 2. Narrow listings to only the data you need
gns3ctl project list --open                 # Active labs only
gns3ctl node list --names --started         # Plain names, one per line
gns3ctl node ports R1 --free                # Unconnected ports before wiring
gns3ctl template list --filter c7200        # Match template name substring

# 3. Filter on the device instead of pulling full tables/configs
#    Avoid: gns3ctl send R1 "show running-config"
#    Avoid: gns3ctl send R1 "show ip route"
gns3ctl send R1 "show running-config | section router ospf"
gns3ctl send R1 "show ip route | include ^O|^B"
gns3ctl send R1 "show ip int brief | exclude unassigned"

# 4. Batch identical commands & combine multiple commands in one session
#    Avoid: running 3 separate `gns3ctl send R1 ...`, `R2 ...`, `R3 ...` calls
gns3ctl send R1,R2,R3 "show ip ospf neighbor;show ip route summary"
gns3ctl send --all "show version | include uptime"

# 5. Suppress config echo with -q (prints only `ok (saved)` or `%` error lines)
gns3ctl config R1,R2 --cmd "no ip domain-lookup;logging console errors" --save -q

# 6. Push multi-line configs from stdin without temp files
gns3ctl config R1 --file - --save -q <<'EOF'
interface Loopback0
 ip address 1.1.1.1 255.255.255.255
router ospf 1
 network 1.1.1.1 0.0.0.0 area 0
EOF
```

---

## 4. Script-First Automation & Verification

Whenever a task involves building/rewiring topologies, pushing templated configs to 2+ devices, any repeatable lab workflow, or end-to-end verification, write a single idempotent Python script instead of issuing manual sequential CLI calls. Pin `GNS3_PROJECT` in the script env (or pass `-p`), keep `--json` inside the script (`--brief` for listings), run multi-node work concurrently, and print only a concise summary (`[PASS]`/`[FAIL]`, changes, or error lines).

### Shared Helper

```python
import json
import os
import subprocess

ENV = {**os.environ, "GNS3_PROJECT": "My_Lab"}  # Optional if only 1 lab is open


def ctl(*args: str, as_json: bool = False):
    res = subprocess.run(["gns3ctl", *args], env=ENV, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"gns3ctl {' '.join(args)}: {res.stderr.strip() or res.stdout.strip()}")
    return json.loads(res.stdout) if as_json else res.stdout
```

### Example A: Idempotent Topology Build & Wiring

```python
existing = set(ctl("node", "list", "--names", "--json", as_json=True))
layout = [
    ("R1", "c7200", -150, 0),
    ("R2", "c7200", 150, 0),
]
for name, template, x, y in layout:
    if name not in existing:
        ctl("node", "create", "-t", template, "-n", name, "--x", str(x), "--y", str(y))

if "SW1" not in existing:
    ctl("node", "create-raw", "--name", "SW1", "--node-type", "ethernet_switch", "--x", "0", "--y", "0")

existing_links = {lk["link"] for lk in ctl("link", "list", "--brief", "--json", as_json=True)}
for a, b in [("R1:f0/0", "SW1:e0"), ("R2:f0/0", "SW1:e1")]:
    if f"{a} <-> {b}" not in existing_links and f"{b} <-> {a}" not in existing_links:
        ctl("link", "connect", a, b)

# Batch-start all nodes and wait for console prompts once
ctl("node", "start", "R1,R2,SW1")
print("Topology ready: R1, R2, SW1")
```

### Example B: Concurrent Config Push & Concise Verification

```python
import concurrent.futures
import sys

CONFIGS = {
    "R1": "int lo0;ip add 1.1.1.1 255.255.255.255",
    "R2": "int lo0;ip add 2.2.2.2 255.255.255.255",
}
with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
    futs = [ex.submit(ctl, "config", n, "--cmd", cmd, "--save", "-q") for n, cmd in CONFIGS.items()]
    for fut in futs:
        print(fut.result().strip())

results = ctl("send", ",".join(CONFIGS), "show ip int brief | include Loopback0", "--json", as_json=True)
if isinstance(results, dict):
    results = [results]

failures = 0
for item in results:
    ok = item["ok"] and "up" in item["output"]
    print(f"[{'PASS' if ok else 'FAIL'}] {item['name']} Loopback0")
    failures += 0 if ok else 1

sys.exit(1 if failures else 0)
```

### Example C: Fleet Audit (Print Anomalies Only)

```python
nodes = ctl("node", "list", "--started", "--brief", "--json", as_json=True)
targets = [n["name"] for n in nodes if n["console_type"] in ("telnet", "ssh")]
if targets:
    results = ctl("send", ",".join(targets), "show ip ospf neighbor", "--json", as_json=True)
    if isinstance(results, dict):
        results = [results]
    for r in results:
        full_count = r["output"].count("FULL")
        print(f"{r['name']}: {full_count} FULL neighbor(s)" if r["ok"] else f"{r['name']}: ERROR {r['error']}")
```

**Script tips:**
- Use comma-lists (`send R1,R2,R3 "..."`) when every node runs the same command; use `ThreadPoolExecutor` when each node has a unique config.
- Use `--brief --json` on `node list` / `link list` to avoid parsing bloated controller JSON.
- Handle the single-node `send --json` case (returns a `dict` instead of a `list`).
