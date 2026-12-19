"""Owner 2026-12-16: outdoors only through the windows; a plain backdrop where the room is cut away."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import photo_scene as PS  # noqa: E402
from test_photo_scene import req  # noqa: E402

SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "photo_render.py")).read()


class Backdrop(unittest.TestCase):
    def test_outdoors_hidden_from_direct_view(self):
        self.assertIn("if BACKDROP_ON:\n    for o in OUTDOORS:\n        o.visible_camera = False", SRC)
        self.assertIn('OUTDOORS.append(box("trunk"', SRC)

    def test_world_transparent_but_not_glass(self):
        self.assertIn("film_transparent = BACKDROP_ON", SRC)
        self.assertIn("film_transparent_glass = False", SRC)

    def test_backdrop_is_bops_3d_background(self):
        self.assertIn('os.environ.get("BACKDROP", S.get("background") or PS.backdrop_color(D))', SRC)


class BackdropForRoomsAndSites(unittest.TestCase):
    """Room pictures and (owner 2026-12-18) ARCHCAD site pictures both get the plain backdrop."""

    def test_room_requests_get_the_backdrop(self):
        self.assertTrue(PS.backdrop_shown(req()))

    def test_site_requests_get_archcads_blank_background(self):
        self.assertEqual(PS.backdrop_color(req()), "f4f1ea")
        for kind in ("exterior", "interior"):
            d = req()
            d["site"] = {"kind": kind, "grade": -6, "bounds": [0, 100, 0, 100], "top": 150}
            self.assertTrue(PS.backdrop_shown(d))
            self.assertEqual(PS.backdrop_color(d), "dbe0d2")
