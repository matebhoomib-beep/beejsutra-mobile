"""Entry point for running BeejSutra Mobile PWA server."""

import argparse
import os
import threading
import webbrowser

from pathlib import Path

from beejsutra_mobile.server import create_server
from beejsutra_mobile.sms_gateway import active_sms_provider


def _load_local_dotenv() -> None:
    """Load key=value pairs from a local .env file without overriding process env vars."""
    env_file = Path(__file__).resolve().parent / ".env"
    if not env_file.is_file():
        return
    try:
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass


def main() -> None:
    _load_local_dotenv()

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
    provider = active_sms_provider()

    print("=" * 60)
    print("  BEEJSUTRA MOBILE PWA - From Seed to Market")
    print(f"  Server Listening: {url}")
    if provider:
        print(f"  OTP Delivery Gateway: ACTIVE ({provider})")
    else:
        print("  OTP Delivery Gateway: NOT CONFIGURED (set SMSGATE_LOGIN/SMSGATE_PASSWORD, TEXTBEE_API_KEY, or WHATSAPP_ACCESS_TOKEN/WHATSAPP_PHONE_NUMBER_ID)")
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
