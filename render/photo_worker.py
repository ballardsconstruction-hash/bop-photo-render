"""📷 Photo render worker run by GitHub Actions (.github/workflows/photo-render.yml; BOP B13 = ARCHCAD R-PHOTO).

One request per run: claim it from BOP's server function, download the room, render it with Blender
(photo_render.py), upload the pictures to BOP's private storage through one-time signed links, and mark it done (the
server then emails the account holder who asked for it). Any failure marks the request failed with a short reason.

Environment (GitHub secrets / variables; nothing here is stored in the repo):
  REQUEST_ID          the request's id (uuid) from the dispatch
  PHOTO_FUNCTION_URL  https://<project>.supabase.co/functions/v1/photo-render-v001
  SUPABASE_ANON_KEY   optional: BOP's public anon key (lets the call through the functions gateway; not a secret).
                      When unset it is read from the live page (https://app.ballardandson.com/), which ships it.
  PHOTO_WORKER_KEY    shared worker secret (Supabase secret of the same name); the only credential the worker has
Never prints the room, the links, names, emails or the key: this runs in a PUBLIC repository (free Actions minutes,
owner 2026-12-14), so the log shows only fixed status words, the request id and numbers. Details of a failure go to the
server (private), never to the log.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
RENDER_TIMEOUT = int(os.environ.get("PHOTO_RENDER_TIMEOUT", "1500"))  # seconds


def env(k):
    v = os.environ.get(k, "").strip()
    if not v:
        raise SystemExit(f"missing {k}")
    return v


_ANON = []
STAGE = ["start"]  # fixed step names only; shown in the public log when the worker stops unexpectedly
HTTP = [0]


def anon_key():
    if _ANON:
        return _ANON[0]
    k = os.environ.get("SUPABASE_ANON_KEY", "").strip()
    STAGE[0] = "public key lookup"
    if not k:
        page = os.environ.get("PHOTO_APP_URL", "https://app.ballardandson.com/")
        with urllib.request.urlopen(urllib.request.Request(page, headers={"User-Agent": "bop-photo-render"}), timeout=60) as r:
            html = r.read().decode(errors="replace")
        m = re.search(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", html)
        if not m:
            raise SystemExit("public key not found")
        k = m.group(0)
    _ANON.append(k)
    return k


def call(action, **body):
    req = urllib.request.Request(env("PHOTO_FUNCTION_URL"), method="POST", data=json.dumps(dict(body, action=action)).encode(),
                                 headers={"Content-Type": "application/json", "apikey": anon_key(),
                                          "Authorization": "Bearer " + anon_key(),
                                          "x-photo-worker-key": env("PHOTO_WORKER_KEY")})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        HTTP[0] = e.code
        msg = e.read().decode(errors="replace")[:300]
        raise RuntimeError(f"{action} failed ({e.code}): {msg}") from None


def download(url, path):
    with urllib.request.urlopen(url, timeout=120) as r, open(path, "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)


def upload(url, path, ctype):
    with open(path, "rb") as f:
        data = f.read()
    req = urllib.request.Request(url, method="PUT", data=data, headers={"Content-Type": ctype, "x-upsert": "true"})
    with urllib.request.urlopen(req, timeout=180) as r:
        if r.status >= 300:
            raise RuntimeError(f"upload failed ({r.status})")


def public_line(stdout):
    """The one Blender line the public log may show: the DONE stats, numbers only."""
    for ln in reversed(stdout.splitlines()):
        if ln.startswith("DONE "):
            try:
                st = json.loads(ln[5:])
            except ValueError:
                break
            return "render " + " ".join(f"{k}={st[k]}" for k in ("width", "height", "samples", "renderSeconds", "totalSeconds", "groups", "tris")
                                         if isinstance(st.get(k), (int, float)))
    return "render finished without stats"


def main():
    rid = env("REQUEST_ID").lower()
    if not UUID.match(rid):
        raise SystemExit("bad request id")
    run = os.environ.get("GITHUB_RUN_ID", "local")
    t0 = time.time()
    STAGE[0] = "claim"
    job = call("claim", id=rid, runId=run)
    if not job.get("ok"):
        print("nothing to do")
        return 0
    try:
        work = tempfile.mkdtemp(prefix="photo-")
        scene = os.path.join(work, "scene.json.gz")
        download(job["sceneUrl"], scene)
        out = os.path.join(work, "out")
        cmd = [sys.executable, os.path.join(HERE, "photo_render.py"), scene, out]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=RENDER_TIMEOUT)
        tail = [ln for ln in (p.stdout + p.stderr).splitlines() if ln.startswith(("DONE", "Traceback", "photo_scene.BadRequest")) or "Error" in ln][-6:]
        print(public_line(p.stdout))  # numbers only; the details stay off the public log
        if p.returncode != 0 or not os.path.exists(os.path.join(out, "photo.jpg")):
            raise RuntimeError("Blender could not render this room" + (": " + tail[-1][:200] if tail else ""))
        upload(job["uploads"]["photo"], os.path.join(out, "photo.jpg"), "image/jpeg")
        upload(job["uploads"]["preview"], os.path.join(out, "preview.jpg"), "image/jpeg")
        with open(os.path.join(out, "render.json")) as f:
            stats = json.load(f)
        keep = {k: stats.get(k) for k in ("width", "height", "samples", "mode", "renderSeconds", "totalSeconds", "groups", "tris", "threads", "blender", "ceiling", "hiddenWalls")}
        keep["workerSeconds"] = round(time.time() - t0, 1)
        call("complete", id=rid, runId=run, stats=keep)
        print("done in", keep["workerSeconds"], "s")
        return 0
    except subprocess.TimeoutExpired:
        report(rid, run, "The render took too long and was stopped. Try HD size.")
        return 1
    except Exception as e:  # noqa: BLE001 - report every failure on the request
        report(rid, run, str(e)[:300])
        return 1


def report(rid, run, error):
    """Failure reason goes to the server (private); the public log only says it failed."""
    print("render failed; reason sent to the server")
    try:
        call("fail", id=rid, runId=run, error=error)
    except Exception:  # noqa: BLE001
        print("could not report the failure")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as e:  # noqa: BLE001 - never let a traceback (with links or names) reach the public log
        code = HTTP[0] or getattr(e, "code", 0)
        print("worker stopped unexpectedly at", STAGE[0], "(" + type(e).__name__ + (f" {int(code)}" if isinstance(code, int) and code else "") + ")")
        sys.exit(1)
