"""Serve the editor with waitress, loading the cutout model in the background so the first cutout is quick."""

import threading

from waitress import serve

from emoji_editor import prep
from emoji_editor.server import app

# _rembg_session is lru_cached, so this load is the one later cutouts reuse.
threading.Thread(target=prep._rembg_session, daemon=True).start()
serve(app, host="0.0.0.0", port=8080, threads=8)
