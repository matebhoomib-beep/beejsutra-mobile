"""HTTP server, session management, and Open-Meteo REST APIs for BeejSutra Mobile PWA."""

import base64
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
from datetime import datetime, timedelta
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, quote_plus, urlparse
import urllib.request

from .database import MobileDatabase
from .seed_catalog import get_all_seeds, get_seed_by_id
from .sms_gateway import (
    SMSDeliveryError,
    SMSGatewayNotConfiguredError,
    active_sms_provider,
    format_otp_sms_text,
    is_sms_gateway_configured,
    send_otp_sms,
)
from .speech_transcriber import transcribe_wav_bytes
from .voice_assistant import interpret_voice_command
from .weather_engine import (
    WeatherAPIError,
    fetch_weather_by_coords,
    recommend_seeds_for_weather,
    search_locations,
)

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


def _resolve_default_db_path() -> Path:
    explicit = os.environ.get("BEEJSUTRA_DB_PATH", "").strip()
    if explicit:
        return Path(explicit)
    vol_mount = os.environ.get("RAILWAY_VOLUME_MOUNT_PATH", "").strip()
    if vol_mount:
        return Path(vol_mount) / "beejsutra_mobile.db"
    return BASE_DIR / "data" / "beejsutra_mobile.db"


DB_PATH = _resolve_default_db_path()
SESSION_COOKIE = "beejsutra_session"


def _build_upi_qr_svg(amount: float) -> str:
    """Generate a crisp, scannable UPI QR code SVG for BeejSutra seed payments."""
    clean_amt = max(1.0, float(amount or 0))
    amt_str = f"{clean_amt:.2f}".rstrip("0").rstrip(".")
    upi_uri = (
        f"upi://pay?pa=beejsutra@upi&pn={quote_plus('BeejSutra Seeds')}"
        f"&am={amt_str}&cu=INR&tn={quote_plus('BeejSutra Seed Order')}"
    )
    try:
        import qrcode

        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=8,
            border=2,
        )
        qr.add_data(upi_uri)
        qr.make(fit=True)
        matrix = qr.get_matrix()
        size = len(matrix)
        rects = [
            f'<rect x="{c}" y="{r}" width="1" height="1"/>'
            for r, row in enumerate(matrix)
            for c, val in enumerate(row)
            if val
        ]
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
            f'shape-rendering="crispEdges" role="img" aria-label="BeejSutra UPI QR Code">'
            f'<rect width="{size}" height="{size}" fill="#FFFFFF"/>'
            f'<g fill="#1B3B2B">{"".join(rects)}</g></svg>'
        )
    except Exception:
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 36 36">'
            '<rect width="36" height="36" fill="#FFFFFF"/>'
            '<g fill="#1B3B2B">'
            '<rect x="2" y="2" width="12" height="12" fill="none" stroke="#1B3B2B" stroke-width="2.5"/>'
            '<rect x="5.5" y="5.5" width="5" height="5"/>'
            '<rect x="22" y="2" width="12" height="12" fill="none" stroke="#1B3B2B" stroke-width="2.5"/>'
            '<rect x="25.5" y="5.5" width="5" height="5"/>'
            '<rect x="2" y="22" width="12" height="12" fill="none" stroke="#1B3B2B" stroke-width="2.5"/>'
            '<rect x="5.5" y="25.5" width="5" height="5"/>'
            '<rect x="17" y="17" width="4" height="4"/>'
            '<rect x="23" y="17" width="4" height="4"/>'
            '<rect x="25" y="24" width="9" height="9"/>'
            "</g></svg>"
        )


def normalize_phone_digits(phone: str, country_code: str = "+91") -> str:
    """Strictly validate and normalize an Indian/mobile phone string to exact 10 digits."""
    raw = (phone or "").strip()
    digits = re.sub(r"\D", "", raw)
    cc_digits = re.sub(r"\D", "", country_code or "+91") or "91"
    if len(digits) == 10:
        return "" if digits == "0000000000" else digits
    if len(digits) == 11 and digits.startswith("0"):
        ten = digits[1:]
        return "" if ten == "0000000000" else ten
    if len(digits) == 10 + len(cc_digits) and digits.startswith(cc_digits):
        ten = digits[len(cc_digits):]
        return "" if ten == "0000000000" else ten
    return ""


def _hash_otp_code(salt: str, otp_code: str) -> str:
    return hashlib.sha256(f"{salt}:{otp_code}".encode("utf-8")).hexdigest()


class MobileHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 128

    def handle_error(self, request: Any, client_address: Any) -> None:
        import sys
        _, exc, _ = sys.exc_info()
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


class MobileApplication:
    """Shared database & configuration state for BeejSutra Mobile PWA."""

    def __init__(self, db_path: Path = DB_PATH):
        self.db = MobileDatabase(db_path)


def _make_handler(app: MobileApplication):
    class BeejSutraMobileHandler(BaseHTTPRequestHandler):
        server_version = "BeejSutraMobilePWA/3.0"
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            print(f"[BeejSutra Mobile] {self.address_string()} - {format % args}")

        def _get_session_tokens(self) -> list:
            """Extract all candidate session tokens (Bearer first, then Cookie) safely."""
            tokens = []
            auth_header = self.headers.get("Authorization", "")
            if auth_header.startswith("Bearer "):
                tok = auth_header[7:].strip()
                if tok:
                    tokens.append(tok)

            raw_cookie = self.headers.get("Cookie", "")
            if raw_cookie:
                c = cookies.SimpleCookie()
                try:
                    c.load(raw_cookie)
                    if SESSION_COOKIE in c and c[SESSION_COOKIE].value:
                        tok = c[SESSION_COOKIE].value.strip()
                        if tok and tok not in tokens:
                            tokens.append(tok)
                except Exception:
                    # Fallback manual parse if an unrelated proxy/domain cookie has special chars
                    for part in raw_cookie.split(";"):
                        if "=" in part:
                            k, v = part.strip().split("=", 1)
                            if k.strip() == SESSION_COOKIE and v.strip():
                                tok = v.strip().strip('"')
                                if tok and tok not in tokens:
                                    tokens.append(tok)
            return tokens

        def _get_session_token(self) -> Optional[str]:
            tokens = self._get_session_tokens()
            return tokens[0] if tokens else None

        def _current_farmer(self) -> Optional[Dict]:
            for token in self._get_session_tokens():
                farmer = app.db.get_farmer_by_session(token)
                if farmer:
                    return farmer
            return None

        def _safe_write(self, data: bytes) -> None:
            try:
                self.wfile.write(data)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, OSError):
                pass

        def _send_json(
            self, payload: Any, status: int = 200, extra_headers: Optional[Dict[str, str]] = None
        ) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                if extra_headers:
                    for k, v in extra_headers.items():
                        self.send_header(k, v)
                self.end_headers()
                self._safe_write(body)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, OSError):
                pass

        def _read_json_body(self) -> Tuple[Dict, bool]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length == 0:
                return {}, True
            raw = self.rfile.read(length)
            try:
                return json.loads(raw.decode("utf-8")), True
            except (UnicodeDecodeError, json.JSONDecodeError):
                return {"error": "Invalid JSON payload"}, False

        def _serve_static(self, rel_path: str) -> None:
            safe_rel = rel_path.lstrip("/") or "index.html"
            target = (STATIC_DIR / safe_rel).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
                self.send_error(404, "File not found")
                return

            if target.suffix == ".webmanifest":
                mime_type = "application/manifest+json; charset=utf-8"
            else:
                mime_type, _ = mimetypes.guess_type(str(target))
                if not mime_type:
                    mime_type = "application/octet-stream"
                if mime_type.startswith("text/") or mime_type in (
                    "application/javascript",
                    "application/json",
                ):
                    mime_type = f"{mime_type}; charset=utf-8"

            data = target.read_bytes()
            try:
                self.send_response(200)
                self.send_header("Content-Type", mime_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                if safe_rel == "sw.js":
                    self.send_header("Service-Worker-Allowed", "/")
                self.end_headers()
                self._safe_write(data)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, OSError):
                pass

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/health":
                provider = active_sms_provider()
                self._send_json(
                    {
                        "status": "ok",
                        "service": "BeejSutra Mobile PWA",
                        "otp_gateway_ready": bool(provider),
                        "otp_provider": provider or None,
                    }
                )
                return

            if path == "/api/auth/me":
                farmer = self._current_farmer()
                self._send_json({"authenticated": bool(farmer), "farmer": farmer})
                return

            if path == "/api/seeds":
                self._send_json({"seeds": get_all_seeds()})
                return

            if path == "/api/payment/qr":
                qs = parse_qs(parsed.query)
                try:
                    amt = float((qs.get("amount") or ["0"])[0])
                except (TypeError, ValueError):
                    amt = 0.0
                svg = _build_upi_qr_svg(amt).encode("utf-8")
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
                    self.send_header("Content-Length", str(len(svg)))
                    self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                    self.end_headers()
                    self._safe_write(svg)
                except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, OSError):
                    pass
                return

            if path == "/api/locations/search":
                qs = parse_qs(parsed.query)
                query = (qs.get("q") or [""])[0]
                self._send_json(search_locations(query))
                return

            if path == "/api/orders":
                farmer = self._current_farmer()
                if not farmer:
                    self._send_json({"error": "Please sign in first."}, status=401)
                    return
                self._send_json({"orders": app.db.list_orders(farmer_id=farmer["id"])})
                return

            if path == "/api/sales":
                farmer = self._current_farmer()
                if not farmer:
                    self._send_json({"error": "Please sign in first."}, status=401)
                    return
                self._send_json({"sales": app.db.list_sales(farmer_id=farmer["id"])})
                return

            # Redirect legacy /admin-otp path straight to the mobile app home
            if path in ("/admin-otp", "/admin-otp.html"):
                self.send_response(302)
                self.send_header("Location", "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            if path == "/" or path == "/index.html":
                self._serve_static("index.html")
                return
            if path in ("/favicon.ico", "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
                self._serve_static("images/icons/icon-192.png")
                return
            if path == "/.well-known/assetlinks.json":
                self._send_json([])
                return
            if path in ("/manifest.webmanifest", "/sw.js"):
                self._serve_static(path.lstrip("/"))
                return
            if path.startswith("/static/"):
                self._serve_static(path[len("/static/") :])
                return
            self._serve_static(path)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            data, ok = self._read_json_body()
            if not ok:
                self._send_json(data, status=400)
                return

            if path == "/api/auth/send-otp":
                name = str(data.get("name", "")).strip()
                mobile_raw = str(data.get("mobile", "")).strip()
                country_code = str(data.get("country_code", "+91")).strip() or "+91"
                if not country_code.startswith("+"):
                    country_code = f"+{country_code}"
                lang = str(data.get("preferred_lang", "en"))

                if not name:
                    self._send_json({"error": "Farmer name is required."}, status=400)
                    return

                mobile_10 = normalize_phone_digits(mobile_raw, country_code=country_code)
                if len(mobile_10) != 10:
                    self._send_json(
                        {"error": "Please enter a valid 10-digit mobile number."},
                        status=400,
                    )
                    return

                phone_e164 = f"{country_code}{mobile_10}"
                cutoff = (datetime.now() - timedelta(minutes=15)).isoformat(timespec="seconds")
                rate = app.db.get_otp_rate_info(phone_e164, cutoff)
                if rate["count_in_window"] >= 10:
                    self._send_json(
                        {"error": "Too many OTP requests for this number. Please try again in 15 minutes."},
                        status=429,
                    )
                    return
                if rate["latest_created_at"]:
                    try:
                        elapsed = (datetime.now() - datetime.fromisoformat(rate["latest_created_at"])).total_seconds()
                    except ValueError:
                        elapsed = 999
                    if elapsed < 2:
                        self._send_json(
                            {"error": "OTP already sent. Please wait a few seconds before resending."},
                            status=429,
                        )
                        return

                otp_code = f"{secrets.randbelow(900000) + 100000:06d}"
                otp_salt = secrets.token_hex(16)
                otp_hash = _hash_otp_code(otp_salt, otp_code)
                challenge_id = f"otp_{secrets.token_urlsafe(12)}"
                expires_sec = 180
                expires_at = (datetime.now() + timedelta(seconds=expires_sec)).isoformat(timespec="seconds")

                host_hdr = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or ""
                sms_text = format_otp_sms_text(otp_code, lang=lang, app_host=host_hdr)
                try:
                    delivery_meta = send_otp_sms(
                        phone_e164=phone_e164,
                        mobile_10=mobile_10,
                        otp_code=otp_code,
                        message=sms_text,
                    )
                except SMSGatewayNotConfiguredError:
                    print(
                        "[BeejSutra OTP ERROR] 503 SMS_GATEWAY_NOT_CONFIGURED: set SMSGATE_LOGIN/SMSGATE_PASSWORD, TEXTBEE_API_KEY, WHATSAPP_ACCESS_TOKEN/WHATSAPP_PHONE_NUMBER_ID, FAST2SMS_API_KEY, or TWILIO_* in Railway Variables or local .env."
                    )
                    self._send_json(
                        {
                            "error": "SMS / Messenger OTP gateway is not configured on this server. Real OTP delivery to the owner's mobile number (Messages inbox or WhatsApp Messenger) is required before anyone can receive an OTP.",
                            "code": "SMS_GATEWAY_NOT_CONFIGURED",
                            "setup_providers": [
                                "SMS Gateway for Android (Free via SIM: SMSGATE_LOGIN, SMSGATE_PASSWORD)",
                                "TextBee Android SMS (Free tier via SIM: TEXTBEE_API_KEY)",
                                "Meta WhatsApp Cloud API (Free tier Messenger: WHATSAPP_ACCESS_TOKEN, WHATSAPP_PHONE_NUMBER_ID)",
                                "Fast2SMS (FAST2SMS_API_KEY)",
                                "Twilio (TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER)",
                            ],
                        },
                        status=503,
                    )
                    return
                except SMSDeliveryError as exc:
                    print(f"[BeejSutra OTP ERROR] 502 SMS_DELIVERY_FAILED: {exc}")
                    self._send_json(
                        {
                            "error": "Unable to deliver OTP to your mobile number right now. Please check gateway credentials/signal and try again.",
                            "code": "SMS_DELIVERY_FAILED",
                            "detail": str(exc)[:220],
                        },
                        status=502,
                    )
                    return

                provider_id = str(delivery_meta.get("provider", "sms"))
                app.db.create_otp_challenge(
                    challenge_id=challenge_id,
                    phone_e164=phone_e164,
                    mobile_10=mobile_10,
                    provider=provider_id,
                    otp_salt=otp_salt,
                    otp_hash=otp_hash,
                    expires_at=expires_at,
                    max_attempts=5,
                )
                masked = f"{country_code} ******{mobile_10[-4:]}"
                print(
                    f"[BeejSutra SMS OTP] Dispatched via {provider_id} to {masked} (expires in {expires_sec}s)"
                )

                self._send_json(
                    {
                        "challenge_id": challenge_id,
                        "phone_e164": phone_e164,
                        "mobile_10": mobile_10,
                        "masked_mobile": masked,
                        "expires_in_seconds": expires_sec,
                        "resend_cooldown_seconds": 20,
                        "delivery": {
                            "channel": delivery_meta.get("channel", "sms"),
                            "provider": delivery_meta.get("provider_label", "Mobile SMS"),
                            "sent_to_messages_inbox": True,
                        },
                    }
                )
                return

            if path == "/api/auth/verify-otp":
                name = str(data.get("name", "")).strip()
                mobile_raw = str(data.get("mobile", "")).strip()
                country_code = str(data.get("country_code", "+91")).strip() or "+91"
                if not country_code.startswith("+"):
                    country_code = f"+{country_code}"
                village = str(data.get("village", "")).strip()
                lang = str(data.get("preferred_lang", "en"))
                challenge_id = str(data.get("challenge_id", "")).strip()
                otp_entered = re.sub(r"\D", "", str(data.get("otp", "")))

                if not name:
                    self._send_json({"error": "Farmer name is required."}, status=400)
                    return

                mobile_10 = normalize_phone_digits(mobile_raw, country_code=country_code)
                if len(mobile_10) != 10:
                    self._send_json({"error": "Please enter a valid 10-digit mobile number."}, status=400)
                    return

                if len(otp_entered) != 6:
                    self._send_json({"error": "Please enter the 6-digit OTP."}, status=400)
                    return

                phone_e164 = f"{country_code}{mobile_10}"
                challenge = app.db.get_active_otp_challenge(phone_e164, challenge_id=challenge_id)
                if not challenge:
                    self._send_json(
                        {"error": "OTP session expired or already used. Please tap Resend OTP."},
                        status=400,
                    )
                    return

                try:
                    expires_dt = datetime.fromisoformat(challenge["expires_at"])
                except ValueError:
                    expires_dt = datetime.min
                if datetime.now() > expires_dt:
                    app.db.mark_otp_challenge_used(challenge["id"])
                    self._send_json(
                        {"error": "OTP has expired. Please tap Resend OTP to get a new code."},
                        status=400,
                    )
                    return

                if int(challenge["attempts_left"]) <= 0:
                    app.db.mark_otp_challenge_used(challenge["id"])
                    self._send_json(
                        {"error": "Too many wrong OTP attempts. Please tap Resend OTP."},
                        status=429,
                    )
                    return

                expected_hash = _hash_otp_code(challenge["otp_salt"], otp_entered)
                if not hmac.compare_digest(expected_hash, challenge["otp_hash"]):
                    rem = app.db.decrement_otp_attempts(challenge["id"])
                    if rem <= 0:
                        app.db.mark_otp_challenge_used(challenge["id"])
                        self._send_json(
                            {"error": "Incorrect OTP. Maximum attempts reached — please tap Resend OTP.", "attempts_left": 0},
                            status=429,
                        )
                        return
                    self._send_json(
                        {"error": f"Incorrect OTP. {rem} attempt(s) remaining.", "attempts_left": rem},
                        status=400,
                    )
                    return

                app.db.mark_otp_challenge_used(challenge["id"])
                farmer = app.db.upsert_verified_farmer(
                    name=name,
                    mobile_10=mobile_10,
                    phone_e164=phone_e164,
                    firebase_uid=f"otp:{phone_e164}",
                    village=village,
                    preferred_lang=lang,
                )
                session_token = app.db.create_session(farmer["id"])
                cookie_val = (
                    f"{SESSION_COOKIE}={session_token}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax"
                )
                self._send_json(
                    {
                        "farmer": farmer,
                        "session_token": session_token,
                        "verified_mobile": mobile_10,
                    },
                    extra_headers={"Set-Cookie": cookie_val},
                )
                return

            if path == "/api/auth/login":
                self._send_json(
                    {"error": "OTP verification is required. Please request and verify an OTP."},
                    status=403,
                )
                return

            if path == "/api/auth/logout":
                for token in self._get_session_tokens():
                    app.db.delete_session(token)
                clear_cookie = f"{SESSION_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"
                self._send_json({"ok": True}, extra_headers={"Set-Cookie": clear_cookie})
                return

            if path == "/api/weather/recommend":
                farmer = self._current_farmer()
                if not farmer:
                    self._send_json({"error": "Please sign in first."}, status=401)
                    return
                try:
                    lat = float(data.get("latitude"))
                    lon = float(data.get("longitude"))
                except (TypeError, ValueError):
                    self._send_json({"error": "Valid latitude and longitude are required."}, status=400)
                    return

                loc_name = str(data.get("location_name", "")).strip()
                try:
                    weather = fetch_weather_by_coords(lat, lon, location_name=loc_name)
                    app.db.save_weather_snapshot(farmer["id"], weather)
                    recs = recommend_seeds_for_weather(weather, limit=6)
                    self._send_json({"weather": weather, "recommendations": recs, "is_cached": False})
                except WeatherAPIError as exc:
                    cached = app.db.get_latest_weather_snapshot(farmer["id"])
                    self._send_json(
                        {
                            "error": str(exc),
                            "weather_unavailable": True,
                            "last_successful_weather": cached,
                            "recommendations": recommend_seeds_for_weather(cached, limit=6) if cached else [],
                        },
                        status=503,
                    )
                return

            if path == "/api/orders":
                farmer = self._current_farmer()
                if not farmer:
                    self._send_json({"error": "Please sign in first."}, status=401)
                    return
                lang = str(data.get("lang", "en"))
                raw_items = data.get("items") or []
                if not isinstance(raw_items, list) or not raw_items:
                    self._send_json({"error": "Cart is empty"}, status=400)
                    return

                merged: Dict[str, int] = {}
                for entry in raw_items:
                    sid = str((entry or {}).get("seed_id", ""))
                    if not get_seed_by_id(sid):
                        self._send_json({"error": f"Unknown seed selection: {sid}"}, status=400)
                        return
                    try:
                        q = max(1, min(100, int((entry or {}).get("quantity", 1))))
                    except (TypeError, ValueError):
                        q = 1
                    merged[sid] = merged.get(sid, 0) + q

                order_items = []
                for sid, q in merged.items():
                    seed = get_seed_by_id(sid)
                    seed_name = f"500g — {seed['names'].get(lang, seed['names']['en'])}"
                    order_items.append(
                        {
                            "seed_id": seed["id"],
                            "seed_name": seed_name,
                            "pack_size": seed["pack_size"],
                            "quantity": q,
                            "unit_price": seed["price"],
                            "subtotal": q * seed["price"],
                        }
                    )

                payment_method = str(data.get("payment_method") or "UPI QR")
                order = app.db.create_seed_order(
                    farmer_id=farmer["id"],
                    farmer_name=farmer["name"],
                    items=order_items,
                    payment_method=payment_method,
                )
                self._send_json({"order": order}, status=201)
                return

            if path == "/api/orders/cancel":
                farmer = self._current_farmer()
                if not farmer:
                    self._send_json({"error": "Please sign in first."}, status=401)
                    return
                try:
                    order = app.db.cancel_or_return_order(
                        order_id=str(data.get("order_id", "")),
                        action_type="cancel",
                        reason=str(data.get("reason", "")),
                    )
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                self._send_json({"order": order})
                return

            if path == "/api/orders/return":
                farmer = self._current_farmer()
                if not farmer:
                    self._send_json({"error": "Please sign in first."}, status=401)
                    return
                try:
                    order = app.db.cancel_or_return_order(
                        order_id=str(data.get("order_id", "")),
                        action_type="return",
                        reason=str(data.get("reason", "")),
                    )
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                self._send_json({"order": order})
                return

            if path == "/api/sales":
                farmer = self._current_farmer()
                if not farmer:
                    self._send_json({"error": "Please sign in first."}, status=401)
                    return
                crop_id = str(data.get("crop_id", ""))
                crop = get_seed_by_id(crop_id)
                if not crop:
                    self._send_json({"error": "Unknown crop selection"}, status=400)
                    return
                try:
                    weight_kg = max(1.0, min(50000.0, float(data.get("weight_kg", 50))))
                except (TypeError, ValueError):
                    weight_kg = 50.0
                quality_grade = str(data.get("quality_grade") or "A").upper()
                rate = float(crop["harvest_rate_per_kg"])
                if quality_grade == "B":
                    rate = round(rate * 0.88, 2)
                lang = str(data.get("lang", "en"))
                crop_name = crop["names"].get(lang, crop["names"]["en"])
                payout_method = str(data.get("payout_method") or "Direct UPI / Bank")
                sale = app.db.create_crop_sale(
                    farmer_id=farmer["id"],
                    farmer_name=farmer["name"],
                    crop_id=crop["id"],
                    crop_name=crop_name,
                    weight_kg=weight_kg,
                    quality_grade=quality_grade,
                    rate_per_kg=rate,
                    payout_method=payout_method,
                )
                self._send_json({"sale": sale}, status=201)
                return

            if path == "/api/voice/interpret":
                utterance = str(data.get("utterance", ""))
                lang = str(data.get("lang", "en"))
                self._send_json(interpret_voice_command(utterance, current_lang=lang))
                return

            if path == "/api/voice/transcribe":
                audio_b64 = str(data.get("audio_base64", ""))
                lang = str(data.get("lang", "en"))
                if not audio_b64:
                    self._send_json({"error": "No audio data received.", "transcript": ""}, status=400)
                    return
                try:
                    wav_bytes = base64.b64decode(audio_b64)
                except Exception:
                    self._send_json({"error": "Invalid audio encoding.", "transcript": ""}, status=400)
                    return
                stt = transcribe_wav_bytes(wav_bytes, lang=lang)
                transcript = stt.get("transcript", "").strip()
                if not transcript:
                    self._send_json(
                        {
                            "transcript": "",
                            "error": stt.get("error", "No speech detected."),
                            "reply": "",
                        }
                    )
                    return
                detected = stt.get("detected_language") or lang
                interpreted = interpret_voice_command(transcript, current_lang=detected)
                interpreted["transcript"] = transcript
                self._send_json(interpreted)
                return

            self._send_json({"error": "Endpoint not found"}, status=404)

    return BeejSutraMobileHandler


def create_server(
    host: str = "127.0.0.1", port: int = 8080, db_path: Path = DB_PATH
) -> MobileHTTPServer:
    """Create and return the configured BeejSutra Mobile PWA HTTP server."""
    app = MobileApplication(db_path=db_path)
    return MobileHTTPServer((host, port), _make_handler(app))
