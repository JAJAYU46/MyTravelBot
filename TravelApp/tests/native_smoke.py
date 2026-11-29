"""Smoke-test the pywebview host against a running TravelApp server."""

import os
import sys
import time
from threading import Event

import webview


def main():
    complete = Event()
    errors = []
    url = os.environ.get("TRAVELAPP_URL", "http://127.0.0.1:8765")
    window = webview.create_window("TravelApp native validation", url, width=1020, height=760)

    def check():
        try:
            if not window.events.loaded.wait(timeout=25):
                raise RuntimeError("The native view did not load.")
            heading = None
            for _ in range(30):
                heading = window.evaluate_js("document.querySelector('h1')?.textContent")
                if heading == "Your travel projects":
                    break
                time.sleep(.2)
            if heading != "Your travel projects":
                raise RuntimeError(f"Unexpected native view: {heading!r}")
            print(f"Native TravelApp view loaded: {heading}", flush=True)
        except Exception as error:
            errors.append(error)
        finally:
            complete.set()
            window.destroy()

    webview.start(check)
    if errors:
        raise errors[0]
    if not complete.is_set():
        sys.exit("The native view closed before it could be verified.")


if __name__ == "__main__":
    main()
