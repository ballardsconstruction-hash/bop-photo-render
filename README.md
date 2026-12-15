# bop-photo-render

Blender (Cycles) render worker for the 📷 Photo button in Build Out PRO and ARCHCAD Builder Pro (Ballard Investing Group LLC).

This repository is public so its GitHub Actions minutes are free. It holds **only the render scripts**:
no app code, no keys, no customer data. A render runs only when the Photo server starts it with a private token;
the room comes in and the picture goes out through one-time private links, and the run log shows only status words,
the request id and render numbers (enforced by `render/tests/test_photo_worker_log.py`).

- `render/photo_worker.py`: claims a request, renders it, uploads the pictures, reports done / failed.
- `render/photo_render.py`, `render/photo_scene.py`: the Blender scene builder and renderer.
- `.github/workflows/photo-render.yml`: one run per request (`repository_dispatch` "photo-render").

Needs one repository secret: `PHOTO_WORKER_KEY` (the same value as the Photo server's secret of that name).
