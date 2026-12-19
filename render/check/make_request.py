"""A tiny ARCHCAD-style site request (a house box on a slab) for the settings check workflow."""
import json, sys


def cube(x0, x1, y0, y1, z0, z1, rgb):
    p = [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), (x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]
    f = [0, 1, 2, 0, 2, 3, 4, 6, 5, 4, 7, 6, 0, 4, 5, 0, 5, 1, 3, 2, 6, 3, 6, 7, 0, 3, 7, 0, 7, 4, 1, 5, 6, 1, 6, 2]
    return {"pos": [c for v in p for c in v], "idx": f, "rgb": rgb, "r": 0.8, "item": "box"}


settings = json.loads(sys.argv[2]) if len(sys.argv) > 2 else None
out = {"width": 640, "height": 360, "samples": 8, "mode": "daylight", "quality": "hd"}
if settings is not None:
    out["settings"] = settings
d = {"format": "bop-photo-scene", "version": 1,
     "room": {"walls": [[0, 0], [400, 0], [400, 300], [0, 300]], "height": 120},
     "camera": {"p": [900, 500, 900], "t": [200, 60, 150], "fov": 40},
     "output": out,
     "groups": [cube(0, 400, 0, 120, 0, 300, 0xB8B6B0), cube(-40, 440, 120, 132, -40, 340, 0x4A4D52), cube(-300, 700, -2, 0, -300, 600, 0x7FA35A)],
     "site": {"kind": "exterior", "grade": 0, "bounds": [-300, 700, -300, 600], "top": 140}}
json.dump(d, open(sys.argv[1], "w"))
