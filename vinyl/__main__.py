"""`python -m vinyl` opens the app; `python -m vinyl --web` only serves it (open it in a browser)."""

import os
import sys
import threading
import time

from . import library
from .base import store
from .system import mediakeys

DEFAULT_PORT = 8735


def port() -> int:
    """The port to serve on: VINYL_PORT if set, otherwise 8735."""
    value = os.environ.get("VINYL_PORT", "")
    return int(value) if value.isdigit() else DEFAULT_PORT


def start_library() -> None:
    library.start_background_tasks()

    # measuring loudness runs ffmpeg over every new song: let the first screen load first
    def later():
        time.sleep(5)
        library.scan_loudness_async()

    threading.Thread(target=later, daemon=True).start()


def run_web() -> None:
    from .server import routes

    server = routes.make_server(port())
    start_library()
    server.serve_forever()


def main() -> None:
    store.paths()
    web_only = "--web" in sys.argv[1:]
    try:
        if web_only:
            if os.environ.get("VINYL_MEDIA_KEYS") is not None:
                mediakeys.start()  # testing aid: the desktop window starts this itself
            run_web()
        else:
            from .system import desktop

            desktop.run(port())
    except KeyboardInterrupt:
        pass
    except Exception as e:
        store.error(f"{type(e).__name__}: {e}")
        if sys.stderr:
            print(e, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
