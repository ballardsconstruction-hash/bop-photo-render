"""Pure helpers for the 📷 Photo render worker (BOP B13 = ARCHCAD R-PHOTO). No Blender import here, so the
mapping from BOP's 3D (inches; x right, y up, z = plan z) to Blender (metres; x, -z, y) is unit tested without bpy.

The request format (`bop-photo-scene` v1) is written by `Live/.../App/photo-render-v75.js` (buildPayload).
"""
import gzip
import json
import math
import re

IN = 0.0254  # metres per inch
FORMAT = "bop-photo-scene"
HINGE_MARKER_RGB = 0x1D6FD6
MAX_GROUPS = 4000
MAX_VERTS = 1_500_000
TEX_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
TEX_DATA = re.compile(r"^data:image/(jpeg|png);base64,")
# The approved look (owner 2026-12-11, Two-Tone kitchen): AgX Medium High Contrast, exposure 0.55, sky 0.9, sun 9,
# camera-side fill 80 W, sun about 45 degrees high shining in through the largest window.
LOOK = {
    "daylight": {"look": "AgX - Medium High Contrast", "exposure": 0.55, "sky": 0.9, "sun": 9.0, "sun_elev": 45.0,
                 "sun_color": (1.0, 0.97, 0.92), "fill": 80.0, "emission": 18.0, "above_ceiling": 2.05},
    "evening": {"look": "AgX - Medium High Contrast", "exposure": 0.9, "sky": 0.08, "sun": 1.6, "sun_elev": 5.0,
                "sun_color": (1.0, 0.55, 0.3), "fill": 25.0, "emission": 40.0, "above_ceiling": 0.4},
}


class BadRequest(ValueError):
    pass


def load(path_or_bytes):
    """The request JSON from a file path or bytes, plain or gzip."""
    raw = path_or_bytes
    if isinstance(path_or_bytes, str):
        with open(path_or_bytes, "rb") as f:
            raw = f.read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return validate(json.loads(raw.decode("utf-8")))


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def validate(d):
    if not isinstance(d, dict) or d.get("format") != FORMAT or d.get("version") != 1:
        raise BadRequest("not a bop-photo-scene v1 request")
    room = d.get("room")
    if not isinstance(room, dict) or not isinstance(room.get("walls"), list) or len(room["walls"]) < 3:
        raise BadRequest("room walls missing")
    for p in room["walls"]:
        if not (isinstance(p, list) and len(p) == 2 and all(_num(v) for v in p)):
            raise BadRequest("bad wall point")
    if not _num(room.get("height")) or not 36 <= room["height"] <= 400:
        raise BadRequest("bad room height")
    cam = d.get("camera")
    if not isinstance(cam, dict) or not all(isinstance(cam.get(k), list) and len(cam[k]) == 3 and all(_num(v) for v in cam[k]) for k in ("p", "t")):
        raise BadRequest("camera missing")
    if not _num(cam.get("fov")) or not 5 < cam["fov"] < 150:
        raise BadRequest("bad camera fov")
    out = d.get("output")
    if not isinstance(out, dict) or not all(isinstance(out.get(k), int) and 64 <= out[k] <= 4096 for k in ("width", "height")):
        raise BadRequest("bad output size")
    if not isinstance(out.get("samples"), int) or not 1 <= out["samples"] <= 1024:
        raise BadRequest("bad samples")
    if out.get("mode") not in LOOK:
        raise BadRequest("bad light mode")
    groups = (d.get("groups") or []) + (d.get("walls") or [])
    if len(groups) > MAX_GROUPS:
        raise BadRequest("too many groups")
    nv = 0
    for g in groups:
        pos, idx = g.get("pos"), g.get("idx")
        if not isinstance(pos, list) or not isinstance(idx, list) or len(pos) % 3 or len(idx) % 3:
            raise BadRequest("bad group")
        n = len(pos) // 3
        nv += n
        if any((not isinstance(k, int)) or k < 0 or k >= n for k in idx):
            raise BadRequest("index out of range")
    if nv > MAX_VERTS:
        raise BadRequest("too many vertices")
    # texture ids become temp file names in the worker: letters, digits, _ and - only; data must be a PNG / JPEG data URL
    for t in d.get("textures") or []:
        if not (isinstance(t, dict) and isinstance(t.get("id"), str) and TEX_ID.match(t["id"])
                and isinstance(t.get("data"), str) and TEX_DATA.match(t["data"])):
            raise BadRequest("bad texture")
    for f in d.get("faces") or []:
        if not (isinstance(f, dict) and isinstance(f.get("i"), int) and _num(f.get("x0")) and _num(f.get("z0"))
                and isinstance(f.get("n"), list) and len(f["n"]) == 2 and all(_num(v) for v in f["n"])):
            raise BadRequest("bad wall face")
    s = d.get("site")
    if s is not None:
        if not (isinstance(s, dict) and s.get("kind") in ("interior", "exterior") and _num(s.get("grade"))
                and isinstance(s.get("bounds"), list) and len(s["bounds"]) == 4 and all(_num(v) for v in s["bounds"])):
            raise BadRequest("bad site")
        o = s.get("openings")
        if o is not None and not (isinstance(o, list) and len(o) <= 200 and all(
                isinstance(poly, list) and 3 <= len(poly) <= 2000 and all(
                    isinstance(q, list) and len(q) == 2 and all(_num(v) for v in q) for q in poly) for poly in o)):
            raise BadRequest("bad site openings")
    return d


def site(d):
    """ARCHCAD's whole-building picture (T372): {kind: interior | exterior, grade, bounds [x0, x1, z0, z1], top} in BOP
    inches. None for BOP's own room requests, which render exactly as before."""
    s = d.get("site")
    return s if isinstance(s, dict) and s.get("kind") in ("interior", "exterior") else None


def site_openings(d):
    """Site mode: plan outlines (BOP inches, [x, z] points) where the lawn is opened so below-grade water (a pool, a
    canal behind its bulkhead) shows at its own level, as ARCHCAD's 3D tab opens its ground plane (F233). [] if none."""
    s = site(d)
    o = s.get("openings") if s else None
    return [poly for poly in o if len(poly) >= 3] if isinstance(o, list) else []


def backdrop_shown(d):
    """Owner 2026-12-16: BOP's room pictures show the outdoors only through the window glass, with a plain backdrop
    where the room is cut away. Owner 2026-12-18: ARCHCAD site pictures too: a blank background like the 3D view,
    nothing added (no extra lawn, trees or sky in view); only the model's own site shows."""
    return True


def backdrop_color(d):
    """BOP's 3D background for room pictures; ARCHCAD's 3D view background for site pictures (owner 2026-12-18
    screenshot: #dbe0d2)."""
    return "dbe0d2" if site(d) is not None else "f4f1ea"


def site_exposure(d):
    """Site mode: an interior view is exposed as BOP's approved room view under a ceiling; an exterior view in direct
    sun and open sky as BOP's view from above (LOOK[mode].above_ceiling stops darker)."""
    lk = LOOK[d["output"]["mode"]]
    return lk["exposure"] if site(d)["kind"] == "interior" else lk["exposure"] - lk["above_ceiling"]


def site_sun_direction(d):
    """Site mode: the sun over the camera's shoulder (35 degrees off the view direction in plan, LOOK[mode].sun_elev
    high), so the faces the camera looks at are in sunlight, as architectural photographs are taken."""
    elev = math.radians(LOOK[d["output"]["mode"]]["sun_elev"])
    c = d["camera"]
    vx, vy = to_blender(*c["t"])[0] - to_blender(*c["p"])[0], to_blender(*c["t"])[1] - to_blender(*c["p"])[1]
    L = math.hypot(vx, vy)
    vx, vy = (vx / L, vy / L) if L > 1e-6 else (-0.6, -0.35)
    t = math.radians(35)
    hx, hy = vx * math.cos(t) - vy * math.sin(t), vx * math.sin(t) + vy * math.cos(t)
    return (hx * math.cos(elev), hy * math.cos(elev), -math.sin(elev))


def site_fill(d):
    """Site mode: the camera-side fill only for an interior view (just behind and above the camera, aimed at the
    target), as BOP's room fill; outdoors the sun and sky light the building. (location, target) in Blender, or None."""
    if site(d)["kind"] != "interior":
        return None
    p, t = d["camera"]["p"], d["camera"]["t"]
    dx, dz = p[0] - t[0], p[2] - t[2]
    L = math.hypot(dx, dz) or 1.0
    back = min(24.0, L)
    return to_blender(p[0] + dx / L * back, p[1] + 12, p[2] + dz / L * back), to_blender(*t)


def site_tree_clear(d, x, y, r):
    """Site mode: a scenery tree (Blender x, y, radius in metres) stays out of the camera's line of sight to its
    target (3 m of air past its crown), so no tree stands in front of the building."""
    c = d["camera"]
    ax, ay = to_blender(*c["p"])[:2]
    bx, by = to_blender(*c["t"])[:2]
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    k = 0.0 if L2 < 1e-9 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L2))
    return math.hypot(x - (ax + k * dx), y - (ay + k * dy)) > r + 3.0


def to_blender(x, y, z):
    """BOP 3D point (inches) -> Blender (metres). A proper rotation (det +1): triangle winding is kept."""
    return (x * IN, -z * IN, y * IN)


def srgb_to_linear(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def rgba(h):
    return (srgb_to_linear((h >> 16) & 255), srgb_to_linear((h >> 8) & 255), srgb_to_linear(h & 255), 1.0)


def camera(d):
    """Blender camera settings from the user's 3D camera: same position, aim and vertical field of view."""
    c = d["camera"]
    sensor_h = 24.0
    lens = sensor_h / 2 / math.tan(math.radians(c["fov"]) / 2)
    return {"location": to_blender(*c["p"]), "target": to_blender(*c["t"]), "sensor_fit": "VERTICAL",
            "sensor_height": sensor_h, "lens": lens, "width": d["output"]["width"], "height": d["output"]["height"]}


def wall_hidden(face, cam_p):
    """Mirror of BOP's own 3D cutaway (index.html V9.cutaway): a room wall is hidden from the camera when the camera is
    beyond its outer face, unless the camera is high above (> 400 in) or the wall is a partition."""
    if face.get("part"):
        return False
    x, y, z = cam_p
    if y > 400:
        return False
    n = face["n"]
    return (x - face["x0"]) * n[0] + (z - face["z0"]) * n[1] <= -(face.get("thick") or 4.5)


def ceiling_shown(d):
    """A flat ceiling at the room height when the camera is under it; from above (dollhouse view, as BOP's 3D shows the
    room) there is no ceiling."""
    return d["camera"]["p"][1] < d["room"]["height"]


def exposure(d):
    """The approved exposure is for a camera inside the room under a ceiling. From above (no ceiling) the sun and sky
    fall straight on the floor and in through the cut-away wall, so the picture is exposed LOOK[mode].above_ceiling
    stops darker: 2.05 in daylight, 0.4 in the evening, when the room's own lights do most of the work (checked on the
    Two-Tone kitchen dollhouse view, 2026-12-14: colours then match BOP's own 3D)."""
    lk = LOOK[d["output"]["mode"]]
    return lk["exposure"] if ceiling_shown(d) else lk["exposure"] - lk["above_ceiling"]


def bounds(d):
    xs = [p[0] for p in d["room"]["walls"]]
    zs = [p[1] for p in d["room"]["walls"]]
    return min(xs), max(xs), min(zs), max(zs)


def sun_direction(d):
    """Direction the sunlight travels, in Blender axes: in through the largest window of the room (about 30 degrees
    off its axis, LOOK[mode].sun_elev high). Without windows: the approved prototype's direction."""
    mode = d["output"]["mode"]
    elev = math.radians(LOOK[mode]["sun_elev"])
    faces = {f["i"]: f for f in d.get("faces") or [] if not f.get("part")}
    best, area = None, 0.0
    for o in d["room"].get("openings") or []:
        if o.get("kind") != "window" or o.get("wall") not in faces:
            continue
        a = float(o.get("w") or 0) * float(o.get("h") or 0)
        if a > area:
            best, area = faces[o["wall"]], a
    if best is None:
        h = (-0.6, -0.35)
    else:
        n = best["n"]  # BOP's inward wall normal in plan (x, z)
        hx, hy = n[0], -n[1]  # to Blender (x, -z)
        t = math.radians(30)
        h = (hx * math.cos(t) - hy * math.sin(t), hx * math.sin(t) + hy * math.cos(t))
    L = math.hypot(*h) or 1.0
    return (h[0] / L * math.cos(elev), h[1] / L * math.cos(elev), -math.sin(elev))


def fill_light(d):
    """A soft fill on the camera side (like the approved render): the camera's plan position pulled inside the room,
    80 % of the room height, aimed at the room's middle 0.9 m above the floor. Returns (location, target) in Blender."""
    x0, x1, z0, z1 = bounds(d)
    m = 12.0
    p = d["camera"]["p"]
    x = min(max(p[0], x0 + m), x1 - m)
    z = min(max(p[2], z0 + m), z1 - m)
    H = d["room"]["height"]
    return to_blender(x, H * 0.8, z), to_blender((x0 + x1) / 2, 0.9 / IN, (z0 + z1) / 2)


def part_offsets(n_verts, idx, step=0.00005, cycle=11):
    """Per-vertex offsets (Blender metres) that move each separate piece of a mesh by a different fraction of a
    millimetre along (1,1,1). BOP builds window / door trim from overlapping boxes whose faces are coplanar; in a path
    tracer the overlap shades black (secondary rays start inside the other box). Up to 0.5 mm: invisible."""
    parent = list(range(n_verts))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for i in range(0, len(idx), 3):
        a, b, c = find(idx[i]), find(idx[i + 1]), find(idx[i + 2])
        parent[b] = a
        parent[find(c)] = a
    label, out = {}, []
    for v in range(n_verts):
        r = find(v)
        if r not in label:
            label[r] = len(label)
        k = (label[r] % cycle) * step
        out.append((k, k, k))
    return out


def material_kind(g):
    """How a BOP surface is shaded: glass, emissive light, brushed metal, polished, textured or plain."""
    if g.get("a", 1) < 0.99:
        return "glass"
    if g.get("e"):
        return "light"
    if g.get("tex"):
        return "texture"
    h = g.get("rgb", 0)
    r, gg, b = (h >> 16) & 255, (h >> 8) & 255, h & 255
    if g.get("m", 0) >= 0.8 and max(r, gg, b) - min(r, gg, b) < 24:
        return "brushed"
    if g.get("r", 0.8) <= 0.4 and g.get("m", 0) < 0.1:
        return "polished"
    return "plain"
