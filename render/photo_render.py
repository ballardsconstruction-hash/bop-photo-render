"""📷 Photo render worker: builds a Blender (Cycles) scene from a BOP `bop-photo-scene` request and renders it from the
user's own 3D camera (BOP B13 = ARCHCAD R-PHOTO; generalised from ARCHCAD research/render-prototype/build_scene.py,
the owner-approved Two-Tone kitchen render of 2026-12-11).

usage: python photo_render.py <request.json[.gz]> <out_dir> [--samples N] [--scale F] [--blend]
writes <out_dir>/photo.jpg (full size), <out_dir>/preview.jpg (1280 px long edge), <out_dir>/render.json (stats).

Everything comes from the model: BOP's own triangles for the items, floor and walls (with their real door and window
models), the model's colours, roughness, metalness, glass, textures and lights. No can lights are added (owner: "rather
have no can lights than too many"); the only light added is the daylight (sky + sun through the windows) and a soft
fill on the camera side. The ceiling is a flat ceiling at the room height (BOP does not model ceiling finishes).
"""
import argparse
import base64
import json
import math
import os
import random
import sys
import tempfile
import time

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import photo_scene as PS  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("request")
ap.add_argument("out_dir")
ap.add_argument("--samples", type=int, default=0, help="override the request's samples (tests)")
ap.add_argument("--scale", type=float, default=1.0, help="scale the output size (tests)")
ap.add_argument("--blend", action="store_true", help="also save the .blend")
args = ap.parse_args([a for a in sys.argv[1:] if a != "--"])

T0 = time.time()
D = PS.load(args.request)
OUT = D["output"]
MODE = OUT["mode"]
LK = dict(PS.LOOK[MODE])
SITE = PS.site(D)  # ARCHCAD whole-building picture (T372); None for BOP's room requests
LK["exposure"] = PS.site_exposure(D) if SITE else PS.exposure(D)
S = PS.settings(D)  # owner 2026-12-18: the Photo window's settings; {} keeps today's look
VIEW = PS.site_view(D, S)
if SITE:  # owner 2026-12-18: true colors (PBR Neutral), stronger sun and softer sky for crisper shadows (checked on the demo house)
    LK["sun"] *= PS.SITE_SUN
    LK["sky"] *= PS.SITE_SKY
    if VIEW == "Khronos PBR Neutral":
        LK["exposure"] += PS.SITE_NEUTRAL_EXPOSURE
LK["exposure"] += S.get("exposure", 0.0)
for k in ("sky", "sun", "fill"):
    LK[k] *= S.get(k, 1.0)
LK["emission"] *= S.get("lights", 1.0)
if "sunColor" in S:
    LK["sun_color"] = tuple(int(S["sunColor"][i:i + 2], 16) / 255.0 for i in (0, 2, 4))
for k, env in (("exposure", "EXPO"), ("sky", "SKY"), ("sun", "SUN"), ("fill", "FILL")):
    if os.environ.get(env):
        LK[k] = float(os.environ[env])
IN = PS.IN
os.makedirs(args.out_dir, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scn = bpy.context.scene
col = scn.collection
tmp = tempfile.mkdtemp(prefix="bop-photo-")


# ---------------- materials ----------------
def principled(name, color=(0.8, 0.8, 0.8, 1), rough=0.5, metal=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = color
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    return m, b


IMAGES = {}


def image_for(tex_id):
    if tex_id in IMAGES:
        return IMAGES[tex_id]
    img = None
    for t in D.get("textures") or []:
        if t.get("id") == tex_id:
            head, b64 = t["data"].split(",", 1)
            ext = ".png" if "png" in head else ".jpg"
            path = os.path.join(tmp, tex_id + ext)
            with open(path, "wb") as f:
                f.write(base64.b64decode(b64))
            img = bpy.data.images.load(path)
            img.pack()
            break
    IMAGES[tex_id] = img
    return img


MAT = {}


def mat_for(g):
    key = (g["rgb"], round(g.get("a", 1), 2), g.get("r", 0.8), g.get("m", 0), g.get("e", 0), g.get("tex"), PS.surface_of(g.get("item")))
    if key in MAT:
        return MAT[key]
    h, a, r, mt, e, tex, surf = key
    kind = PS.material_kind(g)
    m, b = principled(f"m{len(MAT)}_{kind}", PS.rgba(h), max(0.05, r), mt)
    if kind == "glass":
        # clear glass tinted by the model's colour as much as it is opaque (BOP window glass is light blue at 35 %)
        c = PS.rgba(h)
        b.inputs["Base Color"].default_value = tuple(1 - a * 0.6 * (1 - v) for v in c[:3]) + (1,)
        b.inputs["Transmission Weight"].default_value = 1.0
        b.inputs["Roughness"].default_value = min(r, 0.05)
        b.inputs["IOR"].default_value = 1.5
    elif kind == "light":
        b.inputs["Emission Color"].default_value = PS.rgba(e)
        b.inputs["Emission Strength"].default_value = LK["emission"]
    elif kind == "texture":
        img = image_for(tex)
        if img is not None:
            N, L = m.node_tree.nodes, m.node_tree.links
            uv = N.new("ShaderNodeUVMap")
            uv.uv_map = "UVMap"
            ti = N.new("ShaderNodeTexImage")
            ti.image = img
            ti.interpolation = "Linear"
            L.new(uv.outputs["UV"], ti.inputs["Vector"])
            if h != 0xFFFFFF:
                mix = N.new("ShaderNodeMix")
                mix.data_type = "RGBA"
                mix.blend_type = "MULTIPLY"
                mix.inputs["Factor"].default_value = 1.0
                L.new(ti.outputs["Color"], mix.inputs[6])
                mix.inputs[7].default_value = PS.rgba(h)
                L.new(mix.outputs[2], b.inputs["Base Color"])
            else:
                L.new(ti.outputs["Color"], b.inputs["Base Color"])
    elif kind == "brushed":
        b.inputs["Roughness"].default_value = max(0.18, min(r, 0.3))
        b.inputs["Anisotropic"].default_value = 0.5
    elif kind == "polished":
        b.inputs["Coat Weight"].default_value = 0.25
    if surf and kind not in ("glass", "light", "texture"):
        add_surface(m, b, surf, PS.rgba(h))
    MAT[key] = m
    return m


def add_surface(m, b, surf, rgba):
    """Owner 2026-12-18: a real surface (color variation and relief) on a plain-colored piece."""
    var, vscale, rscale, rstrength, rough, metal = PS.SURFACES[surf]
    N, L = m.node_tree.nodes, m.node_tree.links
    tc = N.new("ShaderNodeTexCoord")
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if var:
        if surf == "brick":
            br = N.new("ShaderNodeTexBrick")
            br.inputs["Scale"].default_value = 4.0
            c = rgba
            br.inputs["Color1"].default_value = c
            br.inputs["Color2"].default_value = tuple(v * 0.82 for v in c[:3]) + (1,)
            br.inputs["Mortar"].default_value = (0.75, 0.73, 0.70, 1)
            L.new(tc.outputs["Object"], br.inputs["Vector"])
            L.new(br.outputs["Color"], b.inputs["Base Color"])
        else:
            nz = N.new("ShaderNodeTexNoise")
            nz.inputs["Scale"].default_value = vscale
            nz.inputs["Detail"].default_value = 4.0
            L.new(tc.outputs["Object"], nz.inputs["Vector"])
            mr = N.new("ShaderNodeMapRange")
            mr.inputs["To Min"].default_value = 1.0 - var
            mr.inputs["To Max"].default_value = 1.0 + var
            L.new(nz.outputs["Fac"], mr.inputs["Value"])
            mix = N.new("ShaderNodeMix")
            mix.data_type = "RGBA"
            mix.blend_type = "MULTIPLY"
            mix.inputs["Factor"].default_value = 1.0
            mix.inputs[6].default_value = rgba
            L.new(mr.outputs["Result"], mix.inputs[7])
            L.new(mix.outputs[2], b.inputs["Base Color"])
    if rstrength:
        rz = N.new("ShaderNodeTexNoise")
        rz.inputs["Scale"].default_value = rscale
        rz.inputs["Detail"].default_value = 2.0
        L.new(tc.outputs["Object"], rz.inputs["Vector"])
        bp = N.new("ShaderNodeBump")
        bp.inputs["Strength"].default_value = rstrength
        bp.inputs["Distance"].default_value = 0.01
        L.new(rz.outputs["Fac"], bp.inputs["Height"])
        L.new(bp.outputs["Normal"], b.inputs["Normal"])


# ---------------- BOP geometry: items, floor and walls ----------------
CAM_P = D["camera"]["p"]
FACES = {f["i"]: f for f in D.get("faces") or []}
stats = {"groups": 0, "tris": 0, "hiddenWalls": []}


def add_group(gi, g, prefix, separate=False):
    pos, idx = g["pos"], g["idx"]
    verts = [PS.to_blender(pos[i], pos[i + 1], pos[i + 2]) for i in range(0, len(pos), 3)]
    if separate:  # overlapping trim boxes: keep their coplanar faces apart (see photo_scene.part_offsets)
        verts = [(v[0] + o[0], v[1] + o[1], v[2] + o[2]) for v, o in zip(verts, PS.part_offsets(len(verts), idx))]
    faces = [(idx[i], idx[i + 1], idx[i + 2]) for i in range(0, len(idx), 3)]
    me = bpy.data.meshes.new(f"{prefix}{gi}")
    me.from_pydata(verts, [], faces)
    if g.get("uv") and g.get("tex"):
        uvl = me.uv_layers.new(name="UVMap")
        uv = g["uv"]
        for loop in me.loops:
            k = loop.vertex_index
            uvl.data[loop.index].uv = (uv[2 * k], uv[2 * k + 1])
    me.validate()
    me.update()
    ob = bpy.data.objects.new(f"{prefix}{gi}_{str(g.get('item', ''))[:16]}", me)
    col.objects.link(ob)
    ob.data.materials.append(mat_for(g))
    kind = PS.material_kind(g)
    if kind == "glass" or not g.get("item"):
        ob.visible_shadow = False  # glass lets the sun in; wall facings: the room walls cast the shadow
    stats["groups"] += 1
    stats["tris"] += len(faces)
    return ob


for gi, g in enumerate(D.get("groups") or []):
    if g["rgb"] == PS.HINGE_MARKER_RGB:
        continue
    add_group(gi, g, "g")

for gi, g in enumerate(D.get("walls") or []):
    ob = add_group(gi, g, "w", separate=True)
    item = str(g.get("item", ""))
    if item.startswith("wall:"):
        try:
            face = FACES.get(int(item[5:]))
        except ValueError:
            face = None
        if face and PS.wall_hidden(face, CAM_P):
            # BOP's own cutaway: the wall still casts the sun's shadow, but camera and bounce rays pass through it,
            # so faces touching it (the slab under it, the ends of the walls that meet it) are not left pitch black
            for vis in ("visible_camera", "visible_diffuse", "visible_glossy", "visible_transmission"):
                setattr(ob, vis, False)
            stats["hiddenWalls"].append(face["i"])
stats["hiddenWalls"] = sorted(set(stats["hiddenWalls"]))


def box(name, x0, x1, y0, y1, z0, z1, mat):
    me = bpy.data.meshes.new(name)
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    me.from_pydata(v, [], f)
    me.update()
    ob = bpy.data.objects.new(name, me)
    col.objects.link(ob)
    ob.data.materials.append(mat)
    return ob


# ---------------- room shell: slab under the floor, ceiling, outdoors ----------------
bx0, bx1, bz0, bz1 = PS.bounds(D)
R = D["room"]
T = max([R.get("thick") or 4.5] + [v for v in (R.get("wallThick") or []) if isinstance(v, (int, float))]) + 1.0
H = R["height"]
X0, X1 = (bx0 - T) * IN, (bx1 + T) * IN
Y0, Y1 = -(bz1 + T) * IN, -(bz0 - T) * IN  # Blender y = -plan z
GZ = -0.35  # top of the lawn (Blender metres)
if SITE:
    # ARCHCAD models its own slabs, ceilings and site: no room slab or ceiling; the lawn at the model's grade (a
    # little under it, so site paving at grade is not in the same plane) out past the model's extent.
    sx0, sx1, sz0, sz1 = SITE["bounds"]
    X0, X1, Y0, Y1 = sx0 * IN, sx1 * IN, -sz1 * IN, -sz0 * IN
    GZ = (SITE["grade"] - 0.5) * IN
    stats["ceiling"] = False
else:
    slab_m, _ = principled("slab", PS.rgba(0xD8D4CC), 0.9)
    box("slab", X0, X1, Y0, Y1, -6 * IN, -0.05 * IN, slab_m)
if SITE:
    pass
elif PS.ceiling_shown(D):
    ceil_m, _ = principled("ceiling (flat, white)", PS.rgba(0xF4F2EE), 0.9)
    box("ceiling", X0, X1, Y0, Y1, H * IN, (H + 6) * IN, ceil_m)
    stats["ceiling"] = True
else:
    stats["ceiling"] = False

TREES = os.environ.get("TREES", "1") == "1" and not SITE  # owner 2026-12-18: nothing added around ARCHCAD site pictures
gm, _ = principled("lawn", (0.09, 0.14, 0.05, 1), 0.9)
cx, cy = (X0 + X1) / 2, (Y0 + Y1) / 2
OUTDOORS = [box("ground", cx - 400, cx + 400, cy - 400, cy + 400, GZ - 0.05, GZ, gm)]
# site mode: open the lawn over below-grade water (the model's own pool / canal surfaces show at their level)
for oi, poly in enumerate(PS.site_openings(D)):
    pts = [(q[0] * IN, -q[1] * IN) for q in poly]
    area2 = sum(pts[i - 1][0] * pts[i][1] - pts[i][0] * pts[i - 1][1] for i in range(len(pts)))
    if abs(area2) < 1e-6:
        continue
    if area2 < 0:
        pts.reverse()  # counter-clockwise, so the cutter's faces point out
    n = len(pts)
    verts = [(x, y, GZ - 0.5) for x, y in pts] + [(x, y, GZ + 0.5) for x, y in pts]
    faces = [list(range(n - 1, -1, -1)), list(range(n, 2 * n))] + [[i, (i + 1) % n, n + (i + 1) % n, n + i] for i in range(n)]
    me = bpy.data.meshes.new("opening%d" % oi)
    me.from_pydata(verts, [], faces)
    me.validate()
    cut = bpy.data.objects.new("opening%d" % oi, me)
    col.objects.link(cut)
    cut.hide_render = True
    bm = OUTDOORS[0].modifiers.new("open%d" % oi, "BOOLEAN")
    bm.operation = "DIFFERENCE"
    bm.object = cut
    try:
        bm.solver = "EXACT"
    except Exception:
        pass
    stats["groundOpenings"] = oi + 1
if TREES:  # scenery seen through the windows (as in the approved render); not part of the design
    random.seed(7)
    tm, _ = principled("trees", (0.05, 0.11, 0.035, 1), 0.85)
    tk, _ = principled("trunk", (0.08, 0.06, 0.04, 1), 0.9)
    rad = max(X1 - X0, Y1 - Y0) / 2
    for i in range(26):
        ang = random.uniform(0, 2 * math.pi)
        dist = rad + random.uniform(7, 25)
        x, y = cx + dist * math.cos(ang), cy + dist * math.sin(ang)
        r = random.uniform(2.2, 4.2)
        if SITE and not PS.site_tree_clear(D, x, y, r):
            continue
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=r, location=(x, y, GZ + 0.35 + r * 0.9 + random.uniform(1.5, 3.5)))
        t = bpy.context.active_object
        t.scale = (1, 1, random.uniform(0.8, 1.2))
        t.data.materials.append(tm)
        OUTDOORS.append(t)
        dm = t.modifiers.new("d", "DISPLACE")
        tx = bpy.data.textures.new("n%d" % i, "CLOUDS")
        tx.noise_scale = 0.9
        dm.texture = tx
        dm.strength = 1.1
        OUTDOORS.append(box("trunk", x - 0.15, x + 0.15, y - 0.15, y + 0.15, GZ, GZ + 0.35 + r, tk))
# Owner 2026-12-16: in BOP's room pictures the outdoors shows only through the windows (glass), never around the edges
# where the room is cut away. The camera does not see the lawn, trees or sky directly; behind the cut-off room is a
# plain backdrop (BOP's own 3D background colour), laid in after the render. The sky still lights the room as before.
# Owner 2026-12-18: ARCHCAD site pictures get the same blank backdrop (ARCHCAD's 3D background colour) and no added
# trees; the camera sees only the model's own site.
BACKDROP_ON = PS.backdrop_shown(D)
BACKDROP = os.environ.get("BACKDROP", S.get("background") or PS.backdrop_color(D))
BACKDROP_RGB = [int(BACKDROP[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
if BACKDROP_ON:
    for o in OUTDOORS:
        o.visible_camera = False
    stats["backdrop"] = "#" + BACKDROP
else:
    stats["backdrop"] = None

# ---------------- light: sky, sun through the windows, camera-side fill ----------------
world = bpy.data.worlds.new("sky")
scn.world = world
world.use_nodes = True
wn, wl = world.node_tree.nodes, world.node_tree.links
sd = Vector(PS.turn_sun(PS.site_sun_direction(D) if SITE else PS.sun_direction(D), S))
if os.environ.get("SUNDIR"):
    sd = Vector([float(v) for v in os.environ["SUNDIR"].split(",")]).normalized()
sky = wn.new("ShaderNodeTexSky")
for st in ("MULTIPLE_SCATTERING", "NISHITA"):
    try:
        sky.sky_type = st
        break
    except Exception:
        pass
try:
    sky.sun_disc = False  # the sun lamp is the sun; no second disc in the sky
except Exception:
    pass
sky.sun_elevation = math.asin(max(0.02, -sd.z))
sky.sun_rotation = math.atan2(-sd.x, -sd.y) % (2 * math.pi)
bg = wn["Background"]
bg.inputs["Strength"].default_value = LK["sky"]
if SITE:  # owner 2026-12-18: the open blue sky turned everything blue; light by a mostly neutral sky
    hs = wn.new("ShaderNodeHueSaturation")
    hs.inputs["Saturation"].default_value = 0.35
    wl.new(sky.outputs["Color"], hs.inputs["Color"])
    wl.new(hs.outputs["Color"], bg.inputs["Color"])
else:
    wl.new(sky.outputs["Color"], bg.inputs["Color"])

sun = bpy.data.lights.new("sun", "SUN")
sun.energy = LK["sun"]
sun.angle = math.radians(S.get("sunSoftness", 2.5))
sun.color = LK["sun_color"]
so = bpy.data.objects.new("sun", sun)
col.objects.link(so)
so.rotation_euler = sd.to_track_quat("-Z", "Y").to_euler()

FILL_AT = PS.site_fill(D) if SITE else PS.fill_light(D)
if FILL_AT:
    fill = bpy.data.lights.new("fill", "AREA")
    fill.energy = LK["fill"]
    fill.size = 2.5
    fill.color = (1.0, 0.96, 0.9)
    fo = bpy.data.objects.new("fill", fill)
    col.objects.link(fo)
    floc, ftgt = FILL_AT
    fo.location = floc
    fo.rotation_euler = (Vector(ftgt) - Vector(floc)).to_track_quat("-Z", "Y").to_euler()
    fo.visible_camera = False

# ---------------- camera: the user's own 3D camera ----------------
C = PS.camera(D)
cd = bpy.data.cameras.new("cam")
cd.sensor_fit = C["sensor_fit"]
cd.sensor_height = C["sensor_height"]
cd.lens = C["lens"]
cd.clip_start = 0.02
cd.clip_end = 1000
cam = bpy.data.objects.new("cam", cd)
col.objects.link(cam)
scn.camera = cam
cam.location = C["location"]
cam.rotation_euler = (Vector(C["target"]) - Vector(C["location"])).to_track_quat("-Z", "Y").to_euler()
if S.get("fStop", 0.0) >= 1.0:  # depth of field, focused where the 3D view looks
    cd.dof.use_dof = True
    cd.dof.focus_distance = (Vector(C["target"]) - Vector(C["location"])).length
    cd.dof.aperture_fstop = S["fStop"]

# ---------------- render ----------------
W, Hh = max(64, int(C["width"] * args.scale)), max(64, int(C["height"] * args.scale))
scn.render.engine = "CYCLES"
scn.cycles.device = "CPU"
scn.cycles.samples = args.samples or PS.samples_for(OUT["samples"], S)
scn.cycles.use_adaptive_sampling = True
scn.cycles.use_denoising = S.get("denoise", True)
try:
    scn.cycles.denoiser = "OPENIMAGEDENOISE"
except Exception:
    pass
scn.cycles.max_bounces = int(S.get("bounces", 8))
scn.cycles.diffuse_bounces = 4
scn.cycles.glossy_bounces = 4
scn.cycles.transmission_bounces = 8
scn.cycles.light_sampling_threshold = 0.01
try:
    scn.view_settings.view_transform = VIEW
except Exception:
    VIEW = "AgX"
    scn.view_settings.view_transform = VIEW
looks = PS.look_name(VIEW, S["contrastLook"]) if "contrastLook" in S else ([LK["look"]] if VIEW == "AgX" else [])
stats["look"] = "None"
for name in looks + ["None"]:
    try:
        scn.view_settings.look = name
        stats["look"] = name
        break
    except Exception:
        pass
scn.view_settings.exposure = LK["exposure"]
scn.view_settings.gamma = S.get("gamma", 1.0)
if "temperature" in S or "tint" in S:  # white balance (Blender 4.3+)
    try:
        scn.view_settings.use_white_balance = True
        scn.view_settings.white_balance_temperature = S.get("temperature", 6500.0)
        scn.view_settings.white_balance_tint = S.get("tint", 0.0)
    except Exception:
        stats["whiteBalance"] = "not available in this Blender"
stats["settings"] = S
scn.render.resolution_x, scn.render.resolution_y, scn.render.resolution_percentage = W, Hh, 100
scn.render.threads_mode = "AUTO"
scn.render.film_transparent = BACKDROP_ON  # room pictures: direct view of the world (around the cut-off room) -> backdrop below
try:
    scn.render.film_transparent_glass = False  # through the window glass the outdoors stays
except Exception:
    pass
scn.render.image_settings.file_format = "PNG"
scn.render.image_settings.color_mode = "RGBA"
scn.render.image_settings.color_depth = "8"
raw = os.path.join(args.out_dir, "photo_raw.png")
photo = os.path.join(args.out_dir, "photo.jpg")
scn.render.filepath = raw
if args.blend:
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(args.out_dir, "scene.blend"))
T1 = time.time()
bpy.ops.render.render(write_still=True)
T2 = time.time()

# lay the render over the plain backdrop (straight alpha, display values) and save the JPEG
import numpy as np
img = bpy.data.images.load(raw)
px = np.empty(len(img.pixels), dtype=np.float32)
img.pixels.foreach_get(px)
px = px.reshape(-1, 4)
a = px[:, 3:4]
PS.finish(px, S)  # brightness, contrast, color strength on the model (the backdrop stays its own color)
px[:, :3] = px[:, :3] * a + np.array(BACKDROP_RGB, dtype=np.float32) * (1.0 - a)
px[:, 3] = 1.0
PS.glow(px, W, Hh, S.get("glow", 0.0))
PS.vignette(px, W, Hh, S.get("vignette", 0.0))
stats["backdropShare"] = round(float((a < 0.5).mean()), 4)
img.pixels.foreach_set(px.ravel())
img.file_format = "JPEG"
img.filepath_raw = photo
scn.render.image_settings.quality = 92
img.save()
bpy.data.images.remove(img)
try:
    os.remove(raw)
except OSError:
    pass

# preview for the Photos list and the email: 1280 px long edge
img = bpy.data.images.load(photo)
k = min(1.0, 1280 / max(W, Hh))
img.scale(max(1, int(W * k)), max(1, int(Hh * k)))
img.file_format = "JPEG"
img.filepath_raw = os.path.join(args.out_dir, "preview.jpg")
img.save()

stats.update({"site": SITE["kind"] if SITE else None, "width": W, "height": Hh, "samples": scn.cycles.samples, "mode": MODE, "camera": C,
              "sun": list(sd), "buildSeconds": round(T1 - T0, 1), "renderSeconds": round(T2 - T1, 1),
              "totalSeconds": round(time.time() - T0, 1), "threads": scn.render.threads, "blender": bpy.app.version_string})
with open(os.path.join(args.out_dir, "render.json"), "w") as f:
    json.dump(stats, f, indent=1)
print("DONE", json.dumps({k: stats[k] for k in ("width", "height", "samples", "renderSeconds", "totalSeconds", "groups", "tris")}))
