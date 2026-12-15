"""Unit tests for the 📷 Photo worker's model -> Blender scene mapping (no Blender needed).
Run: python3 -m unittest discover -s render/tests"""
import gzip
import json
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import photo_scene as PS  # noqa: E402


def req(**over):
    d = {"format": "bop-photo-scene", "version": 1, "units": "in",
         "room": {"walls": [[0, 0], [240, 0], [240, 228], [0, 228]], "height": 108, "thick": 4.5,
                  "openings": [{"wall": 0, "kind": "window", "at": 30, "w": 30, "h": 54, "sill": 42},
                               {"wall": 1, "kind": "window", "at": 90, "w": 48, "h": 48, "sill": 42},
                               {"wall": 2, "kind": "door", "at": 102, "w": 36, "h": 80, "sill": 0}]},
         "faces": [{"i": 0, "x0": 0, "z0": 0, "n": [0, 1], "thick": 4.5, "part": False},
                   {"i": 1, "x0": 240, "z0": 0, "n": [-1, 0], "thick": 4.5, "part": False},
                   {"i": 2, "x0": 240, "z0": 228, "n": [0, -1], "thick": 4.5, "part": False},
                   {"i": 3, "x0": 0, "z0": 228, "n": [1, 0], "thick": 4.5, "part": False}],
         "groups": [{"rgb": 0xF5F3EE, "a": 1, "r": 0.35, "m": 0, "e": 0, "item": "c1", "pos": [0, 0, 0, 1, 0, 0, 0, 1, 0], "idx": [0, 1, 2]}],
         "walls": [], "textures": [],
         "camera": {"p": [196, 62, 212], "t": [96, 40, 40], "fov": 45, "aspect": 1.9},
         "output": {"quality": "hd", "mode": "daylight", "width": 1920, "height": 1010, "samples": 48}}
    d.update(over)
    return d


class Mapping(unittest.TestCase):
    def test_axes_and_units(self):
        self.assertEqual(tuple(round(v, 6) for v in PS.to_blender(100, 50, 20)), (2.54, -0.508, 1.27))
        # proper rotation (determinant +1): triangle winding is kept
        m = [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
        det = m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0]) + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
        self.assertEqual(det, 1)

    def test_camera_same_as_the_app(self):
        c = PS.camera(req())
        self.assertEqual(tuple(round(v, 4) for v in c["location"]), (4.9784, -5.3848, 1.5748))
        self.assertEqual(tuple(round(v, 4) for v in c["target"]), (2.4384, -1.016, 1.016))
        self.assertEqual(c["sensor_fit"], "VERTICAL")
        self.assertAlmostEqual(math.degrees(2 * math.atan(c["sensor_height"] / 2 / c["lens"])), 45, places=9)
        self.assertEqual((c["width"], c["height"]), (1920, 1010))

    def test_cutaway_mirrors_bop(self):
        d = req()
        f = {x["i"]: x for x in d["faces"]}
        cam = d["camera"]["p"]  # outside the front wall (plan z 212 < 228? inside) -> nothing hidden
        self.assertFalse(any(PS.wall_hidden(f[i], cam) for i in f))
        out = [120, 60, 300]  # beyond the front wall (z = 228)
        self.assertTrue(PS.wall_hidden(f[2], out))
        self.assertFalse(PS.wall_hidden(f[0], out))
        self.assertFalse(PS.wall_hidden(f[2], [120, 450, 300]), "high above: every wall shows, as in BOP")
        self.assertFalse(PS.wall_hidden(dict(f[2], part=True), out), "partitions always show")

    def test_ceiling_only_from_below(self):
        self.assertTrue(PS.ceiling_shown(req()))
        d = req()
        d["camera"]["p"] = [126, 208, 241]
        self.assertFalse(PS.ceiling_shown(d))
        self.assertAlmostEqual(PS.exposure(d), PS.LOOK["daylight"]["exposure"] - PS.LOOK["daylight"]["above_ceiling"])
        self.assertAlmostEqual(PS.exposure(d), -1.5)
        d["output"]["mode"] = "evening"
        self.assertAlmostEqual(PS.exposure(d), 0.5, msg="evening: the room lights carry the picture, small offset")
        self.assertEqual(PS.exposure(req()), 0.55, "the approved exposure inside the room")

    def test_sun_in_through_the_largest_window(self):
        s = PS.sun_direction(req())
        self.assertLess(s[2], 0, "sun shines down")
        self.assertAlmostEqual(math.degrees(math.asin(-s[2])), 45, places=6)
        # largest window is on wall 1 (x = 240, inward normal -x): the light travels toward -x
        self.assertLess(s[0], -0.5)
        d = req()
        d["room"]["openings"] = []
        self.assertLess(PS.sun_direction(d)[0], 0)

    def test_materials(self):
        self.assertEqual(PS.material_kind({"a": 0.35, "rgb": 0xBFD6E6}), "glass")
        self.assertEqual(PS.material_kind({"a": 1, "e": 0xFFE0B0, "rgb": 0xFFF3DD}), "light")
        self.assertEqual(PS.material_kind({"a": 1, "tex": "t0", "rgb": 0xFFFFFF}), "texture")
        self.assertEqual(PS.material_kind({"a": 1, "m": 0.85, "r": 0.3, "rgb": 0xC4C7CA}), "brushed")
        self.assertEqual(PS.material_kind({"a": 1, "m": 1, "r": 0.3, "rgb": 0xC2A167}), "plain", "brass is not brushed steel")
        self.assertEqual(PS.material_kind({"a": 1, "m": 0, "r": 0.35, "rgb": 0xF5F3EE}), "polished")
        self.assertEqual(PS.srgb_to_linear(255), 1.0)

    def test_validation(self):
        PS.validate(req())
        for bad in (dict(format="x"), dict(room={"walls": [[0, 0]], "height": 96}),
                    dict(camera={"p": [0, 0], "t": [1, 1, 1], "fov": 45}),
                    dict(output={"quality": "hd", "mode": "night", "width": 1920, "height": 1080, "samples": 48}),
                    dict(groups=[{"pos": [0, 0, 0], "idx": [0, 0, 5]}])):
            with self.assertRaises(PS.BadRequest):
                PS.validate(req(**bad))

    def test_textures_and_faces_checked(self):
        PS.validate(req(textures=[{"id": "t0", "data": "data:image/jpeg;base64,AAAA"}]))
        for t in ({"id": "../../etc/x", "data": "data:image/png;base64,AAAA"}, {"id": "t0", "data": "file:///etc/passwd"},
                  {"id": "t0/..", "data": "data:image/png;base64,AAAA"}, "t0"):
            with self.assertRaises(PS.BadRequest):
                PS.validate(req(textures=[t]))
        with self.assertRaises(PS.BadRequest):
            PS.validate(req(faces=[{"i": 0, "x0": 0, "z0": 0, "n": [0]}]))

    def test_trim_pieces_kept_apart(self):
        # two separate triangles + one shared-vertex pair: pieces get different sub-millimetre offsets
        idx = [0, 1, 2, 3, 4, 5, 2, 6, 7]
        off = PS.part_offsets(8, idx)
        self.assertEqual(off[0], off[2])
        self.assertEqual(off[2], off[6], "vertices of one piece move together")
        self.assertNotEqual(off[0], off[3])
        self.assertLessEqual(max(o[0] for o in off), 0.0005, "at most half a millimetre")

    def test_load_gzip(self):
        raw = gzip.compress(json.dumps(req()).encode())
        self.assertEqual(PS.load(raw)["format"], "bop-photo-scene")


if __name__ == "__main__":
    unittest.main()
