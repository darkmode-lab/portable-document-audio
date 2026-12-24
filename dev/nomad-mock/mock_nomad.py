"""A stand-in for NOMAD's Command Center API, for testing install.sh without a NOMAD box.

Copies the rules of NOMAD v1.36.0 (admin/app/controllers/system_controller.ts, validators/system.ts,
services/custom_app_guard.ts) for the calls PDA's installer makes, and runs containers with the same
Docker settings NOMAD would (restart policy, port, memory, CPU cap, binds, env, NOMAD network).
"""
import json
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STORAGE = sys.argv[1]
NET = "project-nomad_default"
APPS = {}   # service_name -> record
CATS = {"productivity", "media", "security", "networking", "utility", "ai", "education", "custom"}
BLOCK = ["/etc", "/proc", "/sys", "/boot", "/dev", "/run", "/var/run", "/usr", "/lib", "/snap", "/var"]
CALLS = []


def docker(*a):
    return subprocess.run(["docker", *a], capture_output=True, text=True)


def validate(p, update=False):
    errs = []
    if update and not isinstance(p.get("service_name"), str):
        errs.append("service_name")
    fn = p.get("friendly_name")
    if not isinstance(fn, str) or not 1 <= len(fn.strip()) <= 100:
        errs.append("friendly_name")
    if not isinstance(p.get("image"), str) or not p["image"].strip():
        errs.append("image")
    for x in p.get("ports") or []:
        if not (isinstance(x.get("container"), int) and 1 <= x["container"] <= 65535
                and isinstance(x.get("host"), int) and 1024 <= x["host"] <= 65535):
            errs.append("ports")
    for v in p.get("volumes") or []:
        if not all(isinstance(v.get(k), str) and re.fullmatch(r"[^:]+", v[k]) for k in ("host_path", "container_path")):
            errs.append("volumes")
    for e in p.get("env") or []:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=[\s\S]*", e):
            errs.append("env")
    if "category" in p and p["category"] not in CATS:
        errs.append("category")
    if "memory_mb" in p and not (isinstance(p["memory_mb"], (int, float)) and p["memory_mb"] >= 64):
        errs.append("memory_mb")
    if "cpus" in p and not (isinstance(p["cpus"], (int, float)) and 0.1 <= p["cpus"] <= 64):
        errs.append("cpus")
    if "force" in p and not isinstance(p["force"], bool):
        errs.append("force")
    extra = set(p) - {"service_name", "friendly_name", "image", "ports", "volumes", "env", "category",
                      "icon", "memory_mb", "cpus", "force"}
    if extra:
        errs.append(f"unknown fields {extra}")
    return errs


def guard(p):
    blocked, warnings = [], []
    for v in p.get("volumes") or []:
        h = v["host_path"].rstrip("/")
        if any(h == b or h.startswith(b + "/") for b in BLOCK):
            blocked.append(f"Mounting system directory {h} is not allowed.")
        elif not (h == STORAGE or h.startswith(STORAGE + "/")):
            warnings.append(f"Volume {h} is outside NOMAD storage.")
    img = p["image"]
    if ":" not in img.rsplit("/", 1)[-1] or img.endswith(":latest"):
        warnings.append("Image has no pinned version tag.")
    return blocked, warnings


def port_conflicts(ports, me=None):
    out = []
    used = docker("ps", "--format", "{{.Names}}\t{{.Ports}}").stdout.splitlines()
    for host in ports:
        for line in used:
            name, _, pts = line.partition("\t")
            if f":{host}->" in pts and name != me:
                out.append({"port": host, "usedBy": name})
    return out


def run(name):
    a = APPS[name]
    docker("rm", "-f", name)
    args = ["run", "-d", "--name", name, "--restart", "unless-stopped", "--network", NET,
            "--memory", f"{a['memory_mb']}m", "--cpus", str(a["cpus"])]
    for x in a["ports"]:
        args += ["-p", f"{x['host']}:{x['container']}"]
    for v in a["volumes"]:
        args += ["-v", f"{v['host_path']}:{v['container_path']}"]
    for e in a["env"]:
        args += ["-e", e]
    r = docker(*args, a["image"])
    return r.returncode == 0, r.stderr.strip()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        CALLS.append(("GET", self.path))
        if self.path == "/api/health":
            return self.reply(200, {"status": "ok"})
        if self.path == "/api/system/services":
            return self.reply(200, [{"service_name": k, "container_image": a["image"], "is_custom": True,
                                     "friendly_name": a["friendly_name"]} for k, a in APPS.items()])
        if self.path == "/api/system/services/suggest-port":
            p = 8500
            while port_conflicts([p]) or any(x["host"] == p for a in APPS.values() for x in a["ports"]):
                p += 10
            return self.reply(200, {"port": p})
        if self.path == "/__calls":
            return self.reply(200, CALLS)
        m = re.fullmatch(r"/api/system/services/custom/(\w+)", self.path)
        if m:
            a = APPS.get(m[1])
            if not a:
                return self.reply(404, {"error": f"Service {m[1]} not found"})
            return self.reply(200, {"success": True, "app": {"service_name": m[1], **{k: a[k] for k in (
                "friendly_name", "image", "category", "icon", "ports", "volumes", "env", "memory_mb", "cpus")}}})
        return self.reply(404, {"error": "not found"})

    def do_POST(self):
        self.write("POST")

    def do_PUT(self):
        self.write("PUT")

    def write(self, method):
        if self.path != "/api/system/services/custom":
            return self.reply(404, {"error": "not found"})
        p = self.body()
        CALLS.append((method, self.path, p))
        errs = validate(p, update=(method == "PUT"))
        if errs:
            return self.reply(422, {"errors": errs})
        if method == "POST":
            name = "nomad_custom_" + re.sub(r"^_+|_+$", "", re.sub(r"[^a-z0-9]+", "_", p["friendly_name"].lower()))
            if name in APPS:
                return self.reply(409, {"success": False, "message": "already exists"})
        else:
            name = p["service_name"]
            if name not in APPS:
                return self.reply(404, {"success": False, "message": "not found"})
        blocked, warnings = guard(p)
        if blocked:
            return self.reply(422, {"success": False, "message": " ".join(blocked), "blocked": blocked})
        if warnings and not p.get("force"):
            return self.reply(409, {"success": False, "message": " ".join(warnings), "warnings": warnings})
        conf = port_conflicts([x["host"] for x in p.get("ports") or []], me=name if method == "PUT" else None)
        if conf and not p.get("force"):
            return self.reply(409, {"success": False, "message": "Port conflict", "portConflicts": conf})
        old = APPS.get(name, {})
        APPS[name] = {"friendly_name": p["friendly_name"], "image": p["image"],
                      "category": p.get("category", "custom"), "icon": p.get("icon") or "IconBrandDocker",
                      "ports": p.get("ports") or [], "volumes": p.get("volumes") or [], "env": p.get("env") or [],
                      "memory_mb": p.get("memory_mb", old.get("memory_mb", 1024)),
                      "cpus": p.get("cpus", old.get("cpus", 1))}
        ok, err = run(name)
        if not ok:
            return self.reply(400, {"success": False, "message": err})
        return self.reply(200, {"success": True, "message": "ok", "service_name": name})


def seed(name, image, port, volumes, env, cpus):
    """An app added earlier by hand through the form (to test updating it)."""
    APPS[name] = {"friendly_name": name.replace("nomad_custom_", "").title(), "image": image,
                  "category": "custom", "icon": "IconBrandDocker", "ports": [{"container": 8520, "host": port}],
                  "volumes": volumes, "env": env, "memory_mb": 1024, "cpus": cpus}
    run(name)


if __name__ == "__main__":
    if len(sys.argv) > 2:
        seed(*json.loads(sys.argv[2]))
    ThreadingHTTPServer(("0.0.0.0", 8080), H).serve_forever()
