"""Open the installed Windows checkout even when another version is running."""
from hashlib import sha256
import os
from pathlib import Path
import socket
from threading import Thread
from time import sleep
from urllib.request import urlopen
import webbrowser

import uvicorn

from .demo_bundle import BUNDLE, ROOT


def main():
    identity = sha256(str(ROOT).encode() + BUNDLE.read_bytes() + Path(__file__).read_bytes()).hexdigest()
    os.environ["ADMISSIONS_LAUNCH_ID"] = identity
    host = "127.0.0.1"
    ports = range(8003, 8014)
    for port in ports:
        url = f"http://{host}:{port}/"
        try:
            with urlopen(url + "launch-instance", timeout=0.5) as response:
                if response.read(64).decode("ascii") == identity:
                    webbrowser.open(url)
                    return
        except (OSError, UnicodeError):
            pass

    for port in ports:
        url = f"http://{host}:{port}/"
        with socket.socket() as listener:
            try:
                listener.bind((host, port))
            except OSError:
                continue
            server = uvicorn.Server(uvicorn.Config(
                "admissions.unified:create_app", factory=True, host=host, port=port, proxy_headers=False,
            ))

            def open_when_ready():
                for _ in range(120):
                    if server.started:
                        webbrowser.open(url)
                        return
                    sleep(0.25)

            Thread(target=open_when_ready, daemon=True).start()
            server.run(sockets=[listener])
            if not server.started:
                raise RuntimeError("Сервер АИС не запустился")
            return

    raise RuntimeError("Не удалось найти свободный порт для запуска АИС")


if __name__ == "__main__":
    main()
