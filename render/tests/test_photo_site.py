"""ARCHCAD whole-building pictures (site mode, ARCHCAD T372): the request's optional `site` block. BOP's own room
requests carry no `site` and render exactly as before. Run: python3 -m unittest discover -s render/tests"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import photo_scene as PS  # noqa: E402
from test_photo_scene import req  # noqa: E402


def site_req(kind="exterior", **over):
    d = req(camera={"p": [900, 66, 500], "t": [288, 60, -192], "fov": 40, "aspect": 1.78}, faces=[],
            room={"walls": [[-3.5, 3.5], [579.5, 3.5], [579.5, -387.5], [-3.5, -387.5]], "height": 150, "thick": 0.5, "openings": []})
    d["site"] = {"kind": kind, "grade": -6, "bounds": [-54.5, 592.5, -447.6, 63.6], "top": 150}
    d.update(over)
    return d


class SiteMode(unittest.TestCase):
    def test_bop_requests_have_no_site(self):
        self.assertIsNone(PS.site(req()))
        self.assertEqual(PS.validate(req())["format"], "bop-photo-scene")

    def test_site_validated(self):
        self.assertEqual(PS.site(PS.validate(site_req()))["kind"], "exterior")
        for bad in ({"kind": "roof"}, {"kind": "exterior", "grade": "x", "bounds": [0, 1, 0, 1]},
                    {"kind": "interior", "grade": 0, "bounds": [0, 1]}):
            with self.assertRaises(PS.BadRequest):
                PS.validate(site_req(site=bad))

    def test_exposure(self):
        lk = PS.LOOK["daylight"]
        self.assertAlmostEqual(PS.site_exposure(site_req("interior")), lk["exposure"])
        self.assertAlmostEqual(PS.site_exposure(site_req("exterior")), lk["exposure"] - lk["above_ceiling"])

    def test_sun_over_the_camera_shoulder(self):
        d = site_req()
        s = PS.site_sun_direction(d)
        self.assertAlmostEqual(math.sqrt(sum(v * v for v in s)), 1.0, places=6)
        self.assertAlmostEqual(-s[2], math.sin(math.radians(PS.LOOK["daylight"]["sun_elev"])), places=6)
        cp, ct = PS.to_blender(*d["camera"]["p"]), PS.to_blender(*d["camera"]["t"])
        vx, vy = ct[0] - cp[0], ct[1] - cp[1]
        L = math.hypot(vx, vy)
        h = math.hypot(s[0], s[1])
        ang = math.degrees(math.acos((s[0] * vx + s[1] * vy) / (L * h)))
        self.assertAlmostEqual(ang, PS.SITE_SUN_OFF_VIEW, places=4)  # light travels the way the camera looks: the seen faces are lit

    def test_fill_only_indoors(self):
        self.assertIsNone(PS.site_fill(site_req("exterior")))
        loc, tgt = PS.site_fill(site_req("interior"))
        self.assertGreater(loc[2], PS.to_blender(*site_req()["camera"]["p"])[2])

    def test_scenery_trees_keep_out_of_the_view(self):
        d = site_req()
        cp, ct = PS.to_blender(*d["camera"]["p"]), PS.to_blender(*d["camera"]["t"])
        mid = ((cp[0] + ct[0]) / 2, (cp[1] + ct[1]) / 2)
        self.assertFalse(PS.site_tree_clear(d, mid[0], mid[1], 3))
        self.assertTrue(PS.site_tree_clear(d, mid[0] + 40, mid[1] - 40, 3))

    def test_ground_openings_over_below_grade_water(self):
        self.assertEqual(PS.site_openings(site_req()), [])
        self.assertEqual(PS.site_openings(req()), [])
        poly = [[0, 0], [100, 0], [100, -50], [0, -50]]
        d = site_req()
        d["site"]["openings"] = [poly, [[0, 0], [1, 1]]]
        with self.assertRaises(PS.BadRequest):  # an outline needs three points or more
            PS.validate(d)
        d["site"]["openings"] = [poly]
        self.assertEqual(PS.site_openings(PS.validate(d)), [poly])
        for bad in ("x", [[[0, "a"], [1, 0], [1, 1]]], [[[0, 0, 0], [1, 0, 0], [1, 1, 0]]]):
            d["site"]["openings"] = bad
            with self.assertRaises(PS.BadRequest):
                PS.validate(d)

    def test_renderer_cuts_the_lawn(self):
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "photo_render.py")).read()
        self.assertIn("PS.site_openings(D)", src)
        self.assertIn('bm.operation = "DIFFERENCE"', src)
        self.assertIn("cut.hide_render = True", src)


if __name__ == "__main__":
    unittest.main()
