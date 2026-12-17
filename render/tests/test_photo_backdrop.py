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
        self.assertIn('os.environ.get("BACKDROP", "f4f1ea")', SRC)


class BackdropOnlyForRooms(unittest.TestCase):
    """ARCHCAD site pictures (T372) see the sky, lawn and site directly; BOP's room pictures keep the backdrop."""

    def test_room_requests_get_the_backdrop(self):
        self.assertTrue(PS.backdrop_shown(req()))

    def test_site_requests_see_the_outdoors(self):
        for kind in ("exterior", "interior"):
            d = req()
            d["site"] = {"kind": kind, "grade": -6, "bounds": [0, 100, 0, 100], "top": 150}
            self.assertFalse(PS.backdrop_shown(d))
