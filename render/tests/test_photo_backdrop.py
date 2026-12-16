"""Owner 2026-12-16: outdoors only through the windows; a plain backdrop where the room is cut away."""
import os
import unittest

SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "photo_render.py")).read()


class Backdrop(unittest.TestCase):
    def test_outdoors_hidden_from_direct_view(self):
        self.assertIn("o.visible_camera = False", SRC)
        self.assertIn('OUTDOORS.append(box("trunk"', SRC)

    def test_world_transparent_but_not_glass(self):
        self.assertIn("film_transparent = True", SRC)
        self.assertIn("film_transparent_glass = False", SRC)

    def test_backdrop_is_bops_3d_background(self):
        self.assertIn('os.environ.get("BACKDROP", "f4f1ea")', SRC)
