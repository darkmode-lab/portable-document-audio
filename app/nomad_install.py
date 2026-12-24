"""Adds PDA to NOMAD as a custom app, or updates the PDA already there. Run by install.sh.

Uses NOMAD's own API, the same calls its "Add a custom app" and "Manage > Edit" forms make,
so PDA ends up with an ordinary Supply Depot card. Standard library only.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

API = os.environ.get("NOMAD_API", "http://localhost:8080").rstrip("/")
IMAGE = os.environ["PDA_IMAGE"]
STORAGE = os.environ.get("NOMAD_STORAGE", "/opt/project-nomad/storage").rstrip("/")
HOST_CPUS = int(os.environ.get("HOST_CPUS") or 2)
WANT_CPUS = os.environ.get("PDA_CPUS") or ""
WANT_PORT = os.environ.get("PDA_PORT") or ""
FOLDERS = [f for f in os.environ.get("NOMAD_FOLDERS", "").split(",") if f]   # e.g. books,zim
NAME = "PDA"
IMAGE_NAMES = ("portable-document-audio", "pda-nomad")   # now, and before it was renamed


def say(msg):
    print(f"==> {msg}", flush=True)


def call(method, path, body=None):
    """(status, parsed reply) for one NOMAD API call."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:   # installs can take minutes
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    try:
        return status, json.loads(raw or b"{}")
    except ValueError:
        return status, {"message": raw.decode("utf-8", "replace")[:300]}


def stop(msg):
    print(f"PDA install stopped: {msg}", file=sys.stderr, flush=True)
    sys.exit(1)


def our_volumes():
    vols = [{"host_path": f"{STORAGE}/pda", "container_path": "/data"}]
    for f in FOLDERS:
        vols.append({"host_path": f"{STORAGE}/{f}", "container_path": f"/{f}"})
    return vols


def find_existing():
    """The PDA custom app already in NOMAD, whatever it was named when added by hand."""
    status, services = call("GET", "/api/system/services")
    if status != 200 or not isinstance(services, list):
        stop(f"couldn't list NOMAD's apps (HTTP {status}).")
    for s in services:
        if s.get("is_custom") and (any(n in (s.get("container_image") or "") for n in IMAGE_NAMES)
                                   or s.get("service_name") == "nomad_custom_pda"):
            return s["service_name"]
    return None


def update(service):
    status, cur = call("GET", f"/api/system/services/custom/{service}")
    if status != 200:
        stop(f"couldn't read the current PDA settings (HTTP {status}).")
    app = cur["app"]
    have = {v["container_path"] for v in app.get("volumes") or []}
    volumes = (app.get("volumes") or []) + [v for v in our_volumes() if v["container_path"] not in have]
    ports = app.get("ports") or []
    if WANT_PORT:
        ports = [{"container": 8520, "host": int(WANT_PORT)}]
    if not ports:
        ports = [{"container": 8520, "host": 8520}]
    cpus = float(WANT_CPUS) if WANT_CPUS else (app.get("cpus") or 0)
    if cpus < 2:      # NOMAD's default of 1 CPU makes the voice slow: use every core
        cpus = HOST_CPUS
    body = {"service_name": service, "friendly_name": app.get("friendly_name") or NAME, "image": IMAGE,
            "ports": ports, "volumes": volumes, "env": app.get("env") or [],
            "category": app.get("category") or "education", "icon": app.get("icon") or "IconBook",
            "memory_mb": max(int(app.get("memory_mb") or 0), 1536), "cpus": cpus}
    say(f"Updating {body['friendly_name']} in NOMAD to {IMAGE} (library, notes and settings are kept)")
    status, reply = call("PUT", "/api/system/services/custom", body)
    if status == 409 and reply.get("warnings"):
        # Warnings about settings that were already in place (e.g. a folder outside NOMAD storage).
        say("Keeping your existing settings: " + " ".join(reply["warnings"]))
        status, reply = call("PUT", "/api/system/services/custom", {**body, "force": True})
    if status != 200:
        stop(f"NOMAD refused the update (HTTP {status}): {reply.get('message', reply)}")
    return ports[0]["host"]


def create():
    port = int(WANT_PORT or 8520)
    body = {"friendly_name": NAME, "image": IMAGE, "ports": [{"container": 8520, "host": port}],
            "volumes": our_volumes(), "category": "education", "icon": "IconBook",
            "memory_mb": 1536, "cpus": float(WANT_CPUS or HOST_CPUS)}
    say(f"Adding PDA to NOMAD's Supply Depot on port {port}")
    status, reply = call("POST", "/api/system/services/custom", body)
    if status == 409 and reply.get("portConflicts") and not WANT_PORT:
        s, r = call("GET", "/api/system/services/suggest-port")
        if s != 200 or not r.get("port"):
            stop(f"port {port} is in use and NOMAD didn't suggest another.")
        port = int(r["port"])
        say(f"Port in use, using {port} instead")
        body["ports"] = [{"container": 8520, "host": port}]
        status, reply = call("POST", "/api/system/services/custom", body)
    if status != 200:
        stop(f"NOMAD refused to add PDA (HTTP {status}): {reply.get('message', reply)}")
    return port


def wait_ready(port):
    say("Starting PDA (the voice takes about 20 seconds to load)")
    for _ in range(80):
        try:
            with urllib.request.urlopen(f"http://localhost:{port}/healthz", timeout=3) as r:
                if json.loads(r.read()).get("ready"):
                    return
        except (OSError, ValueError):
            pass
        time.sleep(3)
    stop("PDA didn't start. In NOMAD, open Supply Depot, PDA, Manage, Logs.")


if __name__ == "__main__":
    existing = find_existing()
    port = update(existing) if existing else create()
    wait_ready(port)
    print(f"PORT={port}", flush=True)
