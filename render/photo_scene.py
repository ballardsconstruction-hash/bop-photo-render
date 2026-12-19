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


# Site pictures (owner 2026-12-18, checked on ARCHCAD's demo house): sun 65 degrees off the view direction (was 35:
# faces lit flat), 1.4x sun and 0.7x sky for crisper shadows, PBR Neutral exposed 1.2 stops under the AgX value.
SITE_SUN_OFF_VIEW = 65
SITE_SUN, SITE_SKY, SITE_NEUTRAL_EXPOSURE = 1.4, 0.7, -1.2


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
    t = math.radians(SITE_SUN_OFF_VIEW)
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


# ---------------- owner 2026-12-18: "I want all the options that blender offers for this function" ----------------
# Photo settings the user dials in on the Photo window (ARCHCAD and BOP). Every one is optional; a missing or bad value
# keeps today's look. Numbers are clamped to these ranges; choices must be one of the listed names.
VIEWS = ("AgX", "Filmic", "Standard", "Khronos PBR Neutral")
CONTRASTS = ("Very Low", "Low", "Medium Low", "Base", "Medium High", "High", "Very High", "Punchy", "Greyscale")
QUALITIES = {"draft": 0.5, "standard": 1.0, "high": 4.0, "best": 8.0}  # x the size's samples (capped at 512)
SETTINGS = {
    # color (Blender's Color Management)
    "exposure": (-3.0, 3.0, 0.0), "gamma": (0.5, 2.0, 1.0),
    "temperature": (2000.0, 12000.0, 6500.0), "tint": (-50.0, 50.0, 0.0),
    # picture (applied to the finished image)
    "brightness": (-0.5, 0.5, 0.0), "contrast": (-0.5, 0.5, 0.0), "saturation": (0.0, 2.0, 1.0),
    "glow": (0.0, 1.0, 0.0), "vignette": (0.0, 1.0, 0.0),
    # light (x today's value; the sun turn is degrees around from over the camera's shoulder)
    "sun": (0.0, 3.0, 1.0), "sunTurn": (-180.0, 180.0, 0.0), "sunHeight": (0.0, 90.0, 0.0),
    "sunSoftness": (0.0, 15.0, 2.5), "sky": (0.0, 3.0, 1.0), "fill": (0.0, 3.0, 1.0), "lights": (0.0, 3.0, 1.0),
    # camera
    "fStop": (0.0, 22.0, 0.0),  # 0 = everything sharp; 1.4-22 = depth of field focused on the 3D view's target
    # render
    "bounces": (2.0, 16.0, 8.0),
}
HEX = re.compile(r"^#?[0-9a-fA-F]{6}$")


def settings(d):
    """The request's photo settings, clamped; {} when none. Keys missing from the result keep today's look."""
    s = (d.get("output") or {}).get("settings")
    if not isinstance(s, dict):
        return {}
    out = {}
    for k, (lo, hi, _) in SETTINGS.items():
        v = s.get(k)
        if _num(v):
            out[k] = min(hi, max(lo, float(v)))
    if s.get("view") in VIEWS:
        out["view"] = s["view"]
    if s.get("contrastLook") in CONTRASTS:
        out["contrastLook"] = s["contrastLook"]
    if s.get("quality") in QUALITIES:
        out["quality"] = s["quality"]
    for k in ("sunColor", "background"):
        if isinstance(s.get(k), str) and HEX.match(s[k]):
            out[k] = s[k].lstrip("#").lower()
    if isinstance(s.get("denoise"), bool):
        out["denoise"] = s["denoise"]
    return out


def look_name(view, contrast):
    """Blender's look names for a view transform and a contrast choice, most specific first."""
    if not contrast:
        return []
    return [f"{view} - {contrast}", f"{view} - {contrast} Contrast", contrast, f"{contrast} Contrast"]


def samples_for(base, s):
    """The size's samples x the chosen render quality, 1-512."""
    return max(1, min(512, int(round(base * QUALITIES.get(s.get("quality"), 1.0)))))


def turn_sun(direction, s):
    """The sun direction turned around the vertical by sunTurn degrees and set to sunHeight degrees (0 = as today)."""
    x, y, z = direction
    t = math.radians(s.get("sunTurn", 0.0))
    x, y = x * math.cos(t) - y * math.sin(t), x * math.sin(t) + y * math.cos(t)
    if s.get("sunHeight"):
        e = math.radians(max(2.0, s["sunHeight"]))
        L = math.hypot(x, y) or 1.0
        x, y, z = x / L * math.cos(e), y / L * math.cos(e), -math.sin(e)
    return (x, y, z)


def finish(px, s):
    """Picture adjustments on display values (numpy N x 4 float array, rows of the image, alpha kept):
    brightness, contrast, saturation, then vignette. Returns the array."""
    import numpy as np
    rgb = px[:, :3]
    if s.get("brightness"):
        rgb += s["brightness"]
    if s.get("contrast"):
        rgb[:] = (rgb - 0.5) * (1.0 + 2.0 * s["contrast"]) + 0.5
    if "saturation" in s and s["saturation"] != 1.0:
        g = (rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32))[:, None]
        rgb[:] = g + (rgb - g) * s["saturation"]
    np.clip(rgb, 0.0, 1.0, out=rgb)
    return px


def vignette(px, w, h, amount):
    """Darken toward the corners (amount 0-1)."""
    import numpy as np
    if not amount:
        return px
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.hypot((xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2)) / math.sqrt(2)
    k = (1.0 - amount * 0.6 * np.clip((r - 0.35) / 0.65, 0, 1) ** 2).reshape(-1, 1)
    px[:, :3] *= k
    return px


def glow(px, w, h, amount):
    """Soft glow around bright areas (windows, lights, sunlit faces): bright parts blurred and added back."""
    import numpy as np
    if not amount:
        return px
    img = px[:, :3].reshape(h, w, 3)
    f = 8
    hh, ww = h // f, w // f
    small = img[: hh * f, : ww * f].reshape(hh, f, ww, f, 3).mean(axis=(1, 3))
    bright = np.clip(small - 0.75, 0, None) * 4.0
    for _ in range(3):  # three box blurs ~ a gaussian
        for ax in (0, 1):
            bright = (np.roll(bright, 1, ax) + bright + np.roll(bright, -1, ax)) / 3.0
    up = np.repeat(np.repeat(bright, f, 0), f, 1)
    full = np.zeros_like(img)
    full[: hh * f, : ww * f] = up
    img += full * amount * 0.5
    np.clip(img, 0, 1, out=img)
    px[:, :3] = img.reshape(-1, 3)
    return px


# ---------------- owner 2026-12-18: "they change colors a lot and don't look too real" ----------------
# Real surfaces for ARCHCAD's plain-colored pieces: a little color variation and surface relief from procedural
# textures (no image files), by the piece's item name (ARCHCAD photoItem: kind, or kind:finish / kind:water).
# Each: (color variation +-, variation scale /m, relief scale /m, relief strength, roughness, metallic).
SURFACES = {
    "turf": (0.22, 2.5, 70.0, 0.35, 0.95, 0.0),
    "concrete": (0.05, 1.5, 140.0, 0.10, 0.85, 0.0),
    "pavers": (0.10, 3.0, 45.0, 0.15, 0.80, 0.0),
    "stone": (0.08, 3.0, 50.0, 0.12, 0.75, 0.0),
    "travertine": (0.07, 2.0, 60.0, 0.10, 0.55, 0.0),
    "gravel": (0.15, 12.0, 90.0, 0.40, 0.95, 0.0),
    "asphalt": (0.06, 6.0, 220.0, 0.20, 0.92, 0.0),
    "mulch": (0.20, 8.0, 60.0, 0.40, 0.98, 0.0),
    "shingle": (0.10, 5.0, 30.0, 0.30, 0.88, 0.0),
    "stucco": (0.04, 2.5, 160.0, 0.14, 0.92, 0.0),
    "brick": (0.12, 6.0, 80.0, 0.15, 0.85, 0.0),
    "wood": (0.10, 1.0, 40.0, 0.06, 0.70, 0.0),
    "composite": (0.06, 1.0, 40.0, 0.05, 0.65, 0.0),
    "tile": (0.04, 2.0, 60.0, 0.04, 0.25, 0.0),
    "water": (0.03, 0.8, 4.0, 0.06, 0.03, 0.0),
    "foliage": (0.20, 5.0, 40.0, 0.20, 0.80, 0.0),
    "metal": (0.02, 2.0, 0.0, 0.0, 0.35, 0.7),
    "iron": (0.02, 2.0, 0.0, 0.0, 0.40, 0.6),
}
KIND_SURFACE = {"roof": "shingle", "wall-exterior": "stucco", "slab": "concrete", "footing": "concrete",
                "equipment-pad": "concrete", "land-canopy": "foliage", "fascia": None}


def surface_of(item):
    """The surface for a piece's item name, or None (left as its plain color)."""
    item = str(item or "")
    if ":" in item:
        kind, fin = item.split(":", 1)
        if fin == "pool-water":
            fin = "tile"  # the pool shell; its water is kind:water
        if fin in SURFACES:
            return fin
        return KIND_SURFACE.get(kind)
    return KIND_SURFACE.get(item)


def site_view(d, s):
    """Color look for the picture: what the user picked, else Khronos PBR Neutral for ARCHCAD site pictures (keeps the
    model's colors), AgX for BOP's room pictures (as approved)."""
    if s.get("view"):
        return s["view"]
    return "Khronos PBR Neutral" if site(d) is not None else "AgX"
