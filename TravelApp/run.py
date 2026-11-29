import argparse
import socket
from threading import Thread
from pathlib import Path


def music_picker_options(source: Path, root: Path):
    directory = next(folder for folder in (source / "Music", source, root) if folder.is_dir())
    return {"directory": str(directory),
            "file_types": ("Audio files (*.mp3;*.wav;*.m4a;*.flac;*.aac;*.ogg;*.opus)",)}


def main():
    parser = argparse.ArgumentParser(description="Start the local TravelApp desktop studio.")
    parser.add_argument("--browser", action="store_true", help="Serve locally for use in a regular browser.")
    parser.add_argument("--port", type=int, default=0, help="Local web server port (default: automatically assigned).")
    args = parser.parse_args()

    try:
        import uvicorn
        from backend.api import create_app
    except ImportError as error:
        raise SystemExit(f"Install TravelApp dependencies with python -m pip install -r requirements.txt. {error}")
    from backend.core import ROOT

    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        raise SystemExit("Build the frontend with npm --prefix frontend ci then npm --prefix frontend run build.")

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", args.port))
        listener.listen()
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(create_app(), log_level="warning"))
        if args.browser:
            print(f"Open {url}", flush=True)
            server.run(sockets=[listener])
            return
        try:
            import webview
        except ImportError as error:
            raise SystemExit("Install pywebview or use python run.py --browser.") from error

        class Desktop:
            def pick(self, kind):
                mode = webview.FileDialog.FOLDER if kind == "folder" else (
                    webview.FileDialog.SAVE if kind == "save" else webview.FileDialog.OPEN)
                options = {}
                if kind == "music":
                    from backend.core import SOURCE
                    options = music_picker_options(SOURCE, ROOT)
                results = window.create_file_dialog(mode, allow_multiple=False, **options)
                return results if isinstance(results, str) else results[0] if results else None

        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        window = webview.create_window("TravelApp · Travel Memory Studio", url, js_api=Desktop(),
                                       width=1430, height=930, min_size=(980, 690))
        try:
            webview.start()
        finally:
            server.should_exit = True
            worker.join(timeout=3)


if __name__ == "__main__":
    main()
