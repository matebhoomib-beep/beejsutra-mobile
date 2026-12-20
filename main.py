"""Entry point for running BeejSutra Mobile PWA server."""

import argparse
import os
import threading
import webbrowser

from beejsutra_mobile.server import create_server


def main() -> None:
    env_port = os.environ.get("PORT", "").strip()
    default_port = int(env_port) if env_port.isdigit() else 8080
    default_host = os.environ.get("HOST") or ("0.0.0.0" if env_port else "127.0.0.1")

    parser = argparse.ArgumentParser(description="BeejSutra Mobile PWA Server")
    parser.add_argument("--host", default=default_host, help="Host interface to bind")
    parser.add_argument("--port", type=int, default=default_port, help="Port number (default 8080 or $PORT)")
    parser.add_argument("--open", action="store_true", help="Open BeejSutra Mobile in browser")
    args = parser.parse_args()

    server = create_server(host=args.host, port=args.port)
    actual_port = server.server_address[1]
    url = f"http://{args.host}:{actual_port}"

    print("=" * 60)
    print("  BEEJSUTRA MOBILE PWA - From Seed to Market")
    print(f"  Server Listening: {url}")
    print("  Press Ctrl+C to stop.")
    print("=" * 60)

    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down BeejSutra Mobile server...")
        server.server_close()


if __name__ == "__main__":
    main()
