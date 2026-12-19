"""Owner 2026-12-18: the Photo window's Blender settings (color, picture, light, camera, render)."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import photo_scene as PS  # noqa: E402

SRC = open(os.path.join(os.path.dirname(__file__), "..", "photo_render.py")).read()


def req(settings=None):
    out = {"width": 640, "height": 360, "samples": 32, "mode": "daylight"}
    if settings is not None:
        out["settings"] = settings
    return {"output": out}


class Settings(unittest.TestCase):
    def test_none_keeps_todays_look(self):
        self.assertEqual(PS.settings(req()), {})
        self.assertEqual(PS.settings(req("x")), {})
        self.assertEqual(PS.samples_for(32, {}), 32)
        self.assertEqual(PS.turn_sun((0.5, 0.5, -0.7), {}), (0.5, 0.5, -0.7))

    def test_clamped_and_checked(self):
        s = PS.settings(req({"exposure": 9, "saturation": -1, "sun": "lots", "view": "Filmic", "contrastLook": "High",
                             "quality": "best", "sunColor": "#FFAA00", "background": "nope", "denoise": False, "tint": True}))
        self.assertEqual(s["exposure"], 3.0)
        self.assertEqual(s["saturation"], 0.0)
        self.assertNotIn("sun", s)
        self.assertNotIn("tint", s)
        self.assertEqual((s["view"], s["contrastLook"], s["quality"], s["sunColor"], s["denoise"]), ("Filmic", "High", "best", "ffaa00", False))
        self.assertNotIn("background", s)
        self.assertNotIn("view", PS.settings(req({"view": "Rec.709; rm -rf"})))

    def test_samples_by_quality(self):
        self.assertEqual(PS.samples_for(32, {"quality": "draft"}), 16)
        self.assertEqual(PS.samples_for(24, {"quality": "high"}), 96)
        self.assertEqual(PS.samples_for(128, {"quality": "best"}), 512)

    def test_sun_turn_and_height(self):
        x, y, z = PS.turn_sun((1.0, 0.0, -1.0), {"sunTurn": 90.0})
        self.assertAlmostEqual(x, 0.0)
        self.assertAlmostEqual(y, 1.0)
        x, y, z = PS.turn_sun((1.0, 0.0, -1.0), {"sunHeight": 30.0})
        self.assertAlmostEqual(z, -0.5)
        self.assertAlmostEqual(math.hypot(x, y, z), 1.0)

    def test_picture_adjustments(self):
        import numpy as np
        px = np.array([[0.5, 0.2, 0.8, 1.0]] * 4, dtype=np.float32)
        PS.finish(px, {"saturation": 0.0})
        self.assertAlmostEqual(float(px[0, 0]), float(px[0, 1]), places=5)
        px = np.full((16 * 16, 4), 0.5, dtype=np.float32)
        PS.vignette(px, 16, 16, 1.0)
        self.assertLess(px[0, 0], px[8 * 16 + 8, 0])
        px = np.zeros((64 * 64, 4), dtype=np.float32)
        px[32 * 64 + 32, :3] = 1.0
        PS.glow(px, 64, 64, 1.0)
        self.assertTrue(np.all(px[:, :3] <= 1.0))

    def test_renderer_uses_them(self):
        for bit in ('PS.settings(D)', 'PS.samples_for(OUT["samples"], S)', 'PS.turn_sun(', 'cd.dof.use_dof = True',
                    'white_balance_temperature', 'scn.view_settings.gamma', 'PS.finish(px, S)', 'PS.glow(', 'PS.vignette(',
                    'S.get("background")', 'S.get("sunSoftness", 2.5)', 'S.get("denoise", True)'):
            self.assertIn(bit, SRC)


if __name__ == "__main__":
    unittest.main()
