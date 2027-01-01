"""Start the app and open it in the browser."""
import os
import socket
import threading
import webbrowser

from . import web


def main():
    address = f"http://localhost:{web.PORT}"
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", web.PORT)) == 0:
            print(f"The app is already running: {address}")
            return webbrowser.open(address)
    if not os.environ.get("TRADE_NO_BROWSER"):
        threading.Timer(1.2, webbrowser.open, [address]).start()
    print(f"Trade helper is running: {address}\nLeave this window open. To stop, press Control and C.")
    web.serve()


if __name__ == "__main__":
    main()
