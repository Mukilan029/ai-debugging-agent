"""Trace for Windows. Start a private loopback server and open the default browser."""

import os
import sys
import socket
import threading
import time
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import messagebox


def main():
    home = Path(os.environ["LOCALAPPDATA"]) / "Trace"
    home.mkdir(exist_ok=True, parents=True)
    os.chdir(home)
    os.environ["DEBUGAGENT_HOME"] = str(home)
    os.environ["TRACE_HOST"] = ""
    os.environ["TRACE_DESKTOP"] = "1"
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "MODEL"):
        os.environ.pop(k, None)
    from filelock import FileLock, Timeout

    guard = FileLock(str(home / "desktop.lock"))
    try:
        guard.acquire(timeout=0)
    except Timeout:
        messagebox.showinfo(
            "Trace",
            "Trace is already running. Choose Open dashboard in the Trace window.",
        )
        return
    server_socket = socket.socket()
    server_socket.bind(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{server_socket.getsockname()[1]}/"
    window = tk.Tk()
    window.title("Trace")
    window.configure(bg="#131517")
    window.resizable(False, False)
    window.geometry("380x220")

    def label(text, size, color):
        item = tk.Label(
            window, text=text, font=("Segoe UI", size), bg="#131517", fg=color
        )
        item.pack(pady=6)
        return item

    label("Trace", 24, "#ff9168")
    status = label("Starting your local workspace…", 11, "#efefef")
    bar = tk.Canvas(window, height=3, width=300, bg="#373a3d", highlightthickness=0)
    bar.pack(pady=10)
    progress = bar.create_rectangle(0, 0, 60, 3, fill="#ff9168", outline="")
    button = tk.Button(
        window,
        text="Open dashboard",
        state="disabled",
        relief="flat",
        bg="#ff9168",
        fg="#191919",
        padx=14,
        pady=5,
        command=lambda: webbrowser.open(url),
    )
    button.pack(pady=6)
    label("Close this window to stop Trace", 9, "#bbc1c8")
    state = {}

    def run():
        try:
            import uvicorn
            from debugagent.api import app

            server = uvicorn.Server(
                uvicorn.Config(
                    app,
                    host="127.0.0.1",
                    log_config=None,
                    access_log=False,
                    loop="asyncio",
                    http="h11",
                    ws="none",
                )
            )
            state["server"] = server
            server.run(sockets=[server_socket])
        except BaseException as exc:
            import traceback

            (home / "startup.log").write_text(traceback.format_exc(), encoding="utf8")
            state["error"] = str(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()

    def tick():
        if not thread.is_alive():
            messagebox.showerror(
                "Trace",
                state.get("error") or f"Startup failed. Check {home}/startup.log",
            )
            window.destroy()
        elif state.get("server") and state["server"].started:
            bar.coords(progress, 0, 0, 300, 3)
            status.config(text="Running on this computer")
            button.config(state="normal")
            if "--smoke-test" in sys.argv:
                from urllib.request import urlopen

                for path in (
                    "",
                    "static/app.js",
                    "static/demo.json",
                    "api/runs",
                    "api/health",
                ):
                    with urlopen(url + path, timeout=5) as response:
                        assert response.status == 200
                (home / "smoke.txt").write_text("OK")
                window.destroy()
            else:
                webbrowser.open(url)
        else:
            x = (time.monotonic() * 180) % 360 - 60
            bar.coords(progress, x, 0, x + 60, 3)
            window.after(16, tick)

    window.after(20, tick)
    window.mainloop()
    if state.get("server"):
        state["server"].should_exit = True
    thread.join(timeout=3)


if __name__ == "__main__":
    main()
