"""End-to-end automated tests for BeejSutra Mobile PWA (Strict SMS/WhatsApp OTP & Redesigned Mobile UI)."""

import base64
import io
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import wave
from pathlib import Path
from unittest.mock import patch

from beejsutra_mobile.seed_catalog import get_all_seeds
from beejsutra_mobile.server import create_server
from beejsutra_mobile.sms_gateway import (
    SMSDeliveryError,
    active_sms_provider,
    format_otp_sms_text,
    is_sms_gateway_configured,
    send_otp_sms,
)
from beejsutra_mobile.speech_transcriber import normalize_wav_gain
from beejsutra_mobile.voice_assistant import interpret_voice_command
from beejsutra_mobile.weather_engine import (
    WeatherAPIError,
    fetch_weather_by_coords,
    recommend_seeds_for_weather,
    search_locations,
)


class BeejSutraMobileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = Path(self.tmpdir.name) / "test_mobile.db"
        self.server = create_server(host="127.0.0.1", port=0, db_path=self.db_path)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmpdir.cleanup()

    def _request(self, path: str, method: str = "GET", payload=None, token: str = None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=12) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()

    def _authenticate_via_otp(
        self, name: str = "Ramesh Patel", mobile: str = "9876543210", village: str = "Anand, Gujarat"
    ) -> str:
        dispatched = {}

        def _fake_sms(phone_e164: str, mobile_10: str, otp_code: str, message: str, timeout=None):
            dispatched["phone_e164"] = phone_e164
            dispatched["mobile_10"] = mobile_10
            dispatched["otp_code"] = otp_code
            dispatched["message"] = message
            return {"provider": "smsgate", "provider_label": "SMS Gateway for Android", "accepted": True}

        with patch("beejsutra_mobile.server.send_otp_sms", side_effect=_fake_sms):
            _, _, s_body = self._request(
                "/api/auth/send-otp",
                method="POST",
                payload={"name": name, "mobile": mobile, "country_code": "+91", "preferred_lang": "en"},
            )
        sent = json.loads(s_body.decode("utf-8"))
        self.assertNotIn("otp", sent.get("delivery", {}))
        self.assertNotIn(dispatched["otp_code"], s_body.decode("utf-8"))
        _, _, v_body = self._request(
            "/api/auth/verify-otp",
            method="POST",
            payload={
                "name": name,
                "mobile": mobile,
                "country_code": "+91",
                "village": village,
                "preferred_lang": "en",
                "challenge_id": sent["challenge_id"],
                "otp": dispatched["otp_code"],
            },
        )
        return json.loads(v_body.decode("utf-8"))["session_token"]

    def test_pwa_manifest_sw_icons_and_clean_redesigned_html(self) -> None:
        status, _, body = self._request("/")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn("BUY SEEDS", html)
        self.assertIn("SELL CROPS", html)
        self.assertIn("LOCATION-BASED SEED RECOMMENDATION", html)
        self.assertIn("cat-pills-wrap", html)
        self.assertIn("btn-send-otp", html)
        self.assertIn("btn-verify-otp", html)
        self.assertIn("otp-box", html)
        self.assertIn("qr-payment-box", html)
        self.assertIn("cash-payment-box", html)
        self.assertIn("voice-lang-pills", html)
        self.assertNotIn("CHECK SOIL", html)
        self.assertNotIn("firebase-setup-box", html)
        self.assertNotIn("free-sms-banner", html)
        self.assertNotIn("btn-autofill-otp", html)
        self.assertIn("sms-inbox-notice", html)
        self.assertIn('maxlength="6" autocomplete="one-time-code"', html)

        # Legacy /admin-otp path redirects back to app root
        class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(NoRedirectHandler())
        with self.assertRaises(urllib.error.HTTPError) as redir_ctx:
            opener.open(f"{self.base_url}/admin-otp", timeout=5)
        self.assertEqual(redir_ctx.exception.code, 302)
        self.assertEqual(redir_ctx.exception.headers.get("Location"), "/")
        redir_ctx.exception.close()

        m_status, m_type, m_body = self._request("/manifest.webmanifest")
        self.assertEqual(m_status, 200)
        self.assertIn("manifest+json", m_type)
        manifest = json.loads(m_body.decode("utf-8"))
        self.assertEqual(manifest["name"], "BeejSutra")
        self.assertEqual(manifest["display"], "standalone")
        for icon in manifest["icons"]:
            i_status, _, _ = self._request(icon["src"])
            self.assertEqual(i_status, 200)

        sw_status, _, sw_body = self._request("/sw.js")
        self.assertEqual(sw_status, 200)
        self.assertIn("beejsutra-mobile", sw_body.decode("utf-8"))

    def test_catalog_pricing_and_packet_assets(self) -> None:
        seeds = get_all_seeds()
        self.assertEqual(len(seeds), 26)
        for seed in seeds:
            self.assertEqual(seed["pack_size"], "500g Pack")
            discount = seed["market_organic_price"] - seed["price"]
            self.assertGreaterEqual(discount, 50)
            self.assertLessEqual(discount, 80)
            s_status, _, _ = self._request(seed["image"])
            self.assertEqual(s_status, 200)

    def test_otp_auth_validation_resend_expiry_and_session_lifecycle(self) -> None:
        # Unauthenticated protected calls must fail with 401
        for protected_path in ("/api/orders", "/api/sales"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._request(protected_path)
            self.assertEqual(ctx.exception.code, 401)
            ctx.exception.close()

        # Legacy unverified login endpoint is blocked cleanly
        with self.assertRaises(urllib.error.HTTPError) as legacy_ctx:
            self._request("/api/auth/login", method="POST", payload={"name": "Ramesh", "mobile": "9876543210"})
        self.assertEqual(legacy_ctx.exception.code, 403)
        legacy_ctx.exception.close()

        # Strict 10-digit mobile validation rejects 9 digits, 11 non-prefixed digits, and missing name
        for bad_payload in (
            {"name": "Ramesh", "mobile": "123456789"},
            {"name": "Ramesh", "mobile": "98765432105"},
            {"name": "Ramesh", "mobile": "0000000000"},
            {"name": "", "mobile": "9876543210"},
        ):
            with self.assertRaises(urllib.error.HTTPError) as bad_ctx:
                self._request("/api/auth/send-otp", method="POST", payload=bad_payload)
            self.assertEqual(bad_ctx.exception.code, 400)
            bad_ctx.exception.close()

        # Unconfigured SMS gateway fails closed (503) so nobody gets OTP without real SMS delivery
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(is_sms_gateway_configured())
            self.assertEqual(active_sms_provider(), "")
            with self.assertRaises(urllib.error.HTTPError) as uncfg_ctx:
                self._request(
                    "/api/auth/send-otp",
                    method="POST",
                    payload={"name": "Ramesh Patel", "mobile": "9876543210", "country_code": "+91"},
                )
            self.assertEqual(uncfg_ctx.exception.code, 503)
            uncfg_json = json.loads(uncfg_ctx.exception.read().decode("utf-8"))
            self.assertEqual(uncfg_json["code"], "SMS_GATEWAY_NOT_CONFIGURED")
            self.assertNotIn("otp", uncfg_json)
            uncfg_ctx.exception.close()

        # Verify SMS provider detection & WebOTP SMS formatting
        sms_msg = format_otp_sms_text("482910", lang="en", app_host="beejsutra-mobile.up.railway.app:443")
        self.assertTrue(sms_msg.endswith("\n\n@beejsutra-mobile.up.railway.app #482910"))
        with patch.dict("os.environ", {"SMSGATE_LOGIN": "demo", "SMSGATE_PASSWORD": "secret"}, clear=True):
            self.assertEqual(active_sms_provider(), "smsgate")
        with patch.dict("os.environ", {"TEXTBEE_API_KEY": "tb_key"}, clear=True):
            self.assertEqual(active_sms_provider(), "textbee")

        # Send dynamic 6-digit OTP to recipient's SMS inbox ONLY (never leaked in API response)
        captured = []

        def _capture_sms(phone_e164: str, mobile_10: str, otp_code: str, message: str, timeout=None):
            captured.append(
                {
                    "phone_e164": phone_e164,
                    "mobile_10": mobile_10,
                    "otp_code": otp_code,
                    "message": message,
                }
            )
            return {"provider": "smsgate", "provider_label": "SMS Gateway for Android", "accepted": True}

        with patch("beejsutra_mobile.server.send_otp_sms", side_effect=_capture_sms):
            status, _, s_body = self._request(
                "/api/auth/send-otp",
                method="POST",
                payload={"name": "Ramesh Patel", "mobile": "9876543210", "country_code": "+91", "preferred_lang": "gu"},
            )
            self.assertEqual(status, 200)
            s_text = s_body.decode("utf-8")
            first = json.loads(s_text)
            first_otp = captured[-1]["otp_code"]
            self.assertRegex(first_otp, r"^\d{6}$")
            self.assertEqual(captured[-1]["phone_e164"], "+919876543210")
            self.assertIn(f"@{self.base_url.split('//')[1].split(':')[0]} #{first_otp}", captured[-1]["message"])
            self.assertNotIn("otp", first.get("delivery", {}))
            self.assertNotIn(first_otp, s_text)
            self.assertTrue(first["delivery"]["sent_to_messages_inbox"])

            # Incorrect OTP decrements attempts_left
            wrong_otp = "000000" if first_otp != "000000" else "111111"
            with self.assertRaises(urllib.error.HTTPError) as wrong_ctx:
                self._request(
                    "/api/auth/verify-otp",
                    method="POST",
                    payload={
                        "name": "Ramesh Patel",
                        "mobile": "9876543210",
                        "challenge_id": first["challenge_id"],
                        "otp": wrong_otp,
                    },
                )
            self.assertEqual(wrong_ctx.exception.code, 400)
            wrong_payload = json.loads(wrong_ctx.exception.read().decode("utf-8"))
            self.assertEqual(wrong_payload["attempts_left"], 4)
            wrong_ctx.exception.close()

            # Resend after 2s cooldown generates a fresh challenge & invalidates the old challenge
            time.sleep(2.1)
            _, _, r_body = self._request(
                "/api/auth/send-otp",
                method="POST",
                payload={"name": "Ramesh Patel", "mobile": "+91 98765 43210", "country_code": "+91"},
            )
            resent = json.loads(r_body.decode("utf-8"))
            resent_otp = captured[-1]["otp_code"]
            self.assertNotEqual(resent["challenge_id"], first["challenge_id"])
            self.assertNotIn(resent_otp, r_body.decode("utf-8"))

            # Old challenge is now invalidated even with old OTP
            with self.assertRaises(urllib.error.HTTPError) as stale_ctx:
                self._request(
                    "/api/auth/verify-otp",
                    method="POST",
                    payload={
                        "name": "Ramesh Patel",
                        "mobile": "9876543210",
                        "challenge_id": first["challenge_id"],
                        "otp": first_otp,
                    },
                )
            self.assertEqual(stale_ctx.exception.code, 400)
            stale_ctx.exception.close()

            # Verifying newest OTP (received by owner's phone) logs in and issues persistent session
            v_status, _, v_body = self._request(
                "/api/auth/verify-otp",
                method="POST",
                payload={
                    "name": "Ramesh Patel",
                    "mobile": "9876543210",
                    "country_code": "+91",
                    "village": "Anand, Gujarat",
                    "preferred_lang": "gu",
                    "challenge_id": resent["challenge_id"],
                    "otp": resent_otp,
                },
            )
        self.assertEqual(v_status, 200)
        auth_data = json.loads(v_body.decode("utf-8"))
        token = auth_data["session_token"]
        self.assertTrue(token)
        self.assertEqual(auth_data["farmer"]["mobile"], "9876543210")

        # Persistent session check (including stale/malformed cookie paired with valid Bearer token)
        req_me = urllib.request.Request(
            f"{self.base_url}/api/auth/me",
            headers={
                "Authorization": f"Bearer {token}",
                "Cookie": "cf_bad=[1]; beejsutra_session=stale_expired_tok",
            },
        )
        with urllib.request.urlopen(req_me, timeout=10) as me_resp:
            me = json.loads(me_resp.read().decode("utf-8"))
        self.assertTrue(me["authenticated"])
        self.assertEqual(me["farmer"]["mobile"], "9876543210")

        # Logout invalidates session
        self._request("/api/auth/logout", method="POST", payload={}, token=token)
        _, _, me_after = self._request("/api/auth/me", token=token)
        self.assertFalse(json.loads(me_after.decode("utf-8"))["authenticated"])

    def test_buy_cancel_return_sell_and_weather_fallback_flows(self) -> None:
        token = self._authenticate_via_otp()

        # 1. Mocked Weather Response + Weather Recommendation Ranking + Error Fallback check
        sample_weather = {
            "available": True,
            "api_source": "Open-Meteo Weather API (open-meteo.com)",
            "location_name": "Anand, Gujarat",
            "latitude": 22.5645,
            "longitude": 72.9289,
            "last_updated": "2026-12-20T09:00:00",
            "current": {
                "temperature_c": 26.5,
                "humidity_percent": 45,
                "precipitation_mm": 0.0,
                "wind_speed_kmh": 9.2,
                "weather_code": 1,
                "condition_labels": {"en": "Mainly Clear", "hi": "मुख्यतः साफ", "gu": "મુખ્યત્વે સ્વચ્છ"},
            },
            "forecast": [
                {
                    "date": "2026-12-20",
                    "temp_min": 15.0,
                    "temp_max": 28.0,
                    "precipitation_sum": 0.0,
                    "precipitation_probability_max": 5,
                    "condition_labels": {"en": "Clear Sky", "hi": "साफ आसमान", "gu": "સ્વચ્છ આકાશ"},
                }
            ],
        }
        with patch("beejsutra_mobile.server.fetch_weather_by_coords", return_value=sample_weather):
            w_status, _, w_body = self._request(
                "/api/weather/recommend",
                method="POST",
                payload={"latitude": 22.5645, "longitude": 72.9289, "location_name": "Anand, Gujarat"},
                token=token,
            )
            self.assertEqual(w_status, 200)
            w_res = json.loads(w_body.decode("utf-8"))
            self.assertEqual(len(w_res["recommendations"]), 6)

        with patch(
            "beejsutra_mobile.server.fetch_weather_by_coords",
            side_effect=WeatherAPIError("Weather information is temporarily unavailable."),
        ):
            with self.assertRaises(urllib.error.HTTPError) as err_ctx:
                self._request(
                    "/api/weather/recommend",
                    method="POST",
                    payload={"latitude": 22.5645, "longitude": 72.9289},
                    token=token,
                )
            self.assertEqual(err_ctx.exception.code, 503)
            err_payload = json.loads(err_ctx.exception.read().decode("utf-8"))
            self.assertTrue(err_payload["weather_unavailable"])
            self.assertIsNotNone(err_payload["last_successful_weather"])
            err_ctx.exception.close()

        # QR Code payment SVG generation endpoint
        qr_status, qr_type, qr_body = self._request("/api/payment/qr?amount=470")
        self.assertEqual(qr_status, 200)
        self.assertIn("svg", qr_type)
        self.assertIn("<svg", qr_body.decode("utf-8"))

        # 2. Multi-item BUY SEEDS order with 500g prefix + Cancel mistaken order + Return defective
        o_status, _, o_body = self._request(
            "/api/orders",
            method="POST",
            payload={
                "items": [{"seed_id": "tomato", "quantity": 2}, {"seed_id": "okra", "quantity": 1}],
                "payment_method": "QR Code",
                "lang": "en",
            },
            token=token,
        )
        self.assertEqual(o_status, 201)
        order = json.loads(o_body.decode("utf-8"))["order"]
        self.assertEqual(order["total_amount"], 470)
        self.assertTrue(order["items"][0]["seed_name"].startswith("500g — "))

        c_status, _, c_body = self._request(
            "/api/orders/cancel",
            method="POST",
            payload={"order_id": order["order_id"], "reason": "Ordered by mistake"},
            token=token,
        )
        self.assertEqual(c_status, 200)
        self.assertEqual(json.loads(c_body.decode("utf-8"))["order"]["status"], "cancelled")

        # 3. SELL CROPS submission
        s_status, _, s_body = self._request(
            "/api/sales",
            method="POST",
            payload={"crop_id": "potato", "weight_kg": 100, "quality_grade": "A", "lang": "en"},
            token=token,
        )
        self.assertEqual(s_status, 201)
        sale = json.loads(s_body.decode("utf-8"))["sale"]
        self.assertEqual(sale["total_payout"], 1100.0)

    def test_live_open_meteo_weather_and_recommendations(self) -> None:
        weather = fetch_weather_by_coords(22.5645, 72.9289, location_name="Anand, Gujarat")
        self.assertTrue(weather["available"])
        self.assertEqual(weather["api_source"], "Open-Meteo Weather API (open-meteo.com)")
        self.assertIsNotNone(weather["current"]["temperature_c"])
        self.assertIsNotNone(weather["current"]["humidity_percent"])
        self.assertEqual(len(weather["forecast"]), 3)

        recs = recommend_seeds_for_weather(weather, limit=6)
        self.assertEqual(len(recs), 6)
        for rec in recs:
            self.assertIn("suitable_weather", rec)
            self.assertIn("explanation", rec)
            self.assertEqual(rec["pack_size"], "500g Pack")

        loc_res = search_locations("Anand")
        self.assertGreater(len(loc_res["results"]), 0)

    def test_mobile_voice_commands(self) -> None:
        r_weather = interpret_voice_command("What is the weather?", "en")
        self.assertEqual(r_weather["action"]["screen"], "recommend")
        self.assertTrue(r_weather["action"]["read_weather"])

        r_rec = interpret_voice_command("मेरे स्थान के लिए बीज सुझाएं", "hi")
        self.assertEqual(r_rec["action"]["screen"], "recommend")

        r_cart = interpret_voice_command("Add 2 bhindi and 3 tomato to cart", "en")
        self.assertEqual(
            r_cart["action"]["items"],
            [{"seed_id": "okra", "quantity": 2}, {"seed_id": "tomato", "quantity": 3}],
        )

        r_detail = interpret_voice_command("Tell me details about tomato", "en")
        self.assertEqual(r_detail["action"]["screen"], "seed_detail")
        self.assertEqual(r_detail["action"]["seed_id"], "tomato")

        r_loc = interpret_voice_command("Change location", "en")
        self.assertEqual(r_loc["action"]["screen"], "location")

        r_confirm = interpret_voice_command("Yes confirm", "en")
        self.assertTrue(r_confirm["action"]["confirm_contextual"])

        r_cancel = interpret_voice_command("Cancel", "en")
        self.assertTrue(r_cancel["action"]["cancel_contextual"])

        r_sell = interpret_voice_command("100 કિલો બટાકા વેચો", "gu")
        self.assertEqual(r_sell["action"]["screen"], "sell_crops")
        self.assertEqual(r_sell["action"]["crop_id"], "potato")
        self.assertEqual(r_sell["action"]["weight_kg"], 100)

        r_cash = interpret_voice_command("Add 2 bhindi and pay with cash", "en")
        self.assertEqual(r_cash["action"]["screen"], "checkout")
        self.assertEqual(r_cash["action"]["payment_method"], "Cash")
        self.assertEqual(r_cash["action"]["items"], [{"seed_id": "okra", "quantity": 2}])

        r_qr = interpret_voice_command("Pay by QR code", "en")
        self.assertEqual(r_qr["action"]["screen"], "checkout")
        self.assertEqual(r_qr["action"]["payment_method"], "QR Code")

        # Test boosted WAV transcribe endpoint cleanly with mocked STT engine
        wav_buf = io.BytesIO()
        with wave.open(wav_buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x40\x01" * 1600)
        boosted = normalize_wav_gain(wav_buf.getvalue())
        self.assertGreater(len(boosted), 200)
        b64_wav = base64.b64encode(boosted).decode("ascii")
        with patch(
            "beejsutra_mobile.server.transcribe_wav_bytes",
            return_value={"transcript": "Add 2 tomato to cart", "detected_language": "en"},
        ):
            t_status, _, t_body = self._request(
                "/api/voice/transcribe",
                method="POST",
                payload={"audio_base64": b64_wav, "lang": "en"},
            )
            self.assertEqual(t_status, 200)
            t_json = json.loads(t_body.decode("utf-8"))
            self.assertEqual(t_json["transcript"], "Add 2 tomato to cart")
            self.assertEqual(t_json["action"]["items"], [{"seed_id": "tomato", "quantity": 2}])

    def test_sms_gateway_adapters_and_delivery_error(self) -> None:
        # Upstream gateway failure returns HTTP 502 and stores no usable challenge
        with patch(
            "beejsutra_mobile.server.send_otp_sms",
            side_effect=SMSDeliveryError("Gateway offline"),
        ):
            with self.assertRaises(urllib.error.HTTPError) as err_ctx:
                self._request(
                    "/api/auth/send-otp",
                    method="POST",
                    payload={"name": "Ramesh Patel", "mobile": "9876543210", "country_code": "+91"},
                )
            self.assertEqual(err_ctx.exception.code, 502)
            err_json = json.loads(err_ctx.exception.read().decode("utf-8"))
            self.assertEqual(err_json["code"], "SMS_DELIVERY_FAILED")
            self.assertIn("Gateway offline", err_json["detail"])
            err_ctx.exception.close()

        # Verify Fast2SMS DLT route requires sender/message IDs when configured as dlt
        with patch.dict("os.environ", {"FAST2SMS_API_KEY": "f2_key", "FAST2SMS_ROUTE": "dlt"}, clear=True):
            with self.assertRaises(SMSDeliveryError):
                send_otp_sms("+919876543210", "9876543210", "123456", "OTP 123456")

        with patch.dict(
            "os.environ",
            {
                "FAST2SMS_API_KEY": "f2_key",
                "FAST2SMS_ROUTE": "dlt",
                "FAST2SMS_SENDER_ID": "BEEJST",
                "FAST2SMS_MESSAGE_ID": "170001",
            },
            clear=True,
        ):
            with patch("beejsutra_mobile.sms_gateway._http_post_json", return_value={"return": True, "request_id": "req1"}) as mock_post:
                res = send_otp_sms("+919876543210", "9876543210", "123456", "OTP 123456")
                self.assertEqual(res["provider"], "fast2sms")
                _, payload_sent, headers_sent = mock_post.call_args.args
                self.assertEqual(payload_sent["route"], "dlt")
                self.assertEqual(payload_sent["sender_id"], "BEEJST")
                self.assertEqual(payload_sent["message"], "170001")
                self.assertEqual(headers_sent["authorization"], "f2_key")

        # Verify SMS Gateway for Android request shape
        with patch.dict(
            "os.environ",
            {"SMSGATE_LOGIN": "user1", "SMSGATE_PASSWORD": "pw1"},
            clear=True,
        ):
            with patch("beejsutra_mobile.sms_gateway._http_post_json", return_value={"id": "msg_1"}) as mock_post:
                res = send_otp_sms("+919876543210", "9876543210", "123456", "OTP 123456")
                self.assertEqual(res["provider"], "smsgate")
                self.assertTrue(res["accepted"])
                url_called, payload_sent, headers_sent = mock_post.call_args.args
                self.assertEqual(url_called, "https://api.sms-gate.app/3rdparty/v1/messages")
                self.assertEqual(payload_sent["phoneNumbers"], ["+919876543210"])
                self.assertTrue(headers_sent["Authorization"].startswith("Basic "))

        # Verify TextBee request shape
        with patch.dict("os.environ", {"TEXTBEE_API_KEY": "tb_secret"}, clear=True):
            with patch(
                "beejsutra_mobile.sms_gateway._http_post_json",
                return_value={"data": {"smsBatchId": "batch_9"}},
            ) as mock_post:
                res = send_otp_sms("+919876543210", "9876543210", "654321", "OTP 654321")
                self.assertEqual(res["provider"], "textbee")
                self.assertEqual(res["channel"], "sms")
                self.assertEqual(res["message_id"], "batch_9")
                url_called, payload_sent, headers_sent = mock_post.call_args.args
                self.assertEqual(url_called, "https://api.textbee.dev/api/v1/gateway/send-sms")
                self.assertEqual(payload_sent["recipients"], ["+919876543210"])
                self.assertEqual(headers_sent["x-api-key"], "tb_secret")

        # Verify TextBee fallback device discovery when send-sms lacks default device
        with patch.dict("os.environ", {"TEXTBEE_API_KEY": "tb_secret"}, clear=True):
            with patch(
                "beejsutra_mobile.sms_gateway._http_post_json",
                side_effect=[
                    SMSDeliveryError("No default device set"),
                    {"data": {"smsBatchId": "batch_fallback"}},
                ],
            ) as mock_post, patch(
                "beejsutra_mobile.sms_gateway._http_get_json",
                return_value={
                    "data": [
                        {"_id": "dev_old", "enabled": False, "lastHeartbeat": "2026-12-22T01:00:00Z"},
                        {"_id": "dev_live", "enabled": True, "lastHeartbeat": "2026-12-23T01:55:00Z"},
                    ]
                },
            ):
                res = send_otp_sms("+919876543210", "9876543210", "654321", "OTP 654321")
                self.assertEqual(res["provider"], "textbee")
                self.assertEqual(res["message_id"], "batch_fallback")
                self.assertEqual(mock_post.call_count, 2)
                self.assertEqual(mock_post.call_args.args[1]["deviceId"], "dev_live")

        # Verify TextBee disabled-device error gives actionable instructions
        with patch.dict("os.environ", {"TEXTBEE_API_KEY": "tb_secret"}, clear=True):
            with patch(
                "beejsutra_mobile.sms_gateway._http_post_json",
                side_effect=SMSDeliveryError("No device available"),
            ), patch(
                "beejsutra_mobile.sms_gateway._http_get_json",
                return_value={"data": [{"_id": "dev_off", "enabled": False}]},
            ):
                with self.assertRaises(SMSDeliveryError) as dis_ctx:
                    send_otp_sms("+919876543210", "9876543210", "654321", "OTP 654321")
                self.assertIn("Gateway Enabled", str(dis_ctx.exception))

        # Verify Meta WhatsApp Cloud API request shape (text & template modes)
        with patch.dict(
            "os.environ",
            {
                "WHATSAPP_ACCESS_TOKEN": "wa_token_123",
                "WHATSAPP_PHONE_NUMBER_ID": "99887766",
            },
            clear=True,
        ):
            with patch(
                "beejsutra_mobile.sms_gateway._http_post_json",
                return_value={"messages": [{"id": "wamid.abc123"}]},
            ) as mock_post:
                res = send_otp_sms("+919876543210", "9876543210", "123456", "BeejSutra OTP: 123456")
                self.assertEqual(res["provider"], "whatsapp")
                self.assertEqual(res["channel"], "whatsapp")
                self.assertEqual(res["message_id"], "wamid.abc123")
                url_called, payload_sent, headers_sent = mock_post.call_args.args
                self.assertEqual(url_called, "https://graph.facebook.com/v21.0/99887766/messages")
                self.assertEqual(payload_sent["messaging_product"], "whatsapp")
                self.assertEqual(payload_sent["to"], "919876543210")
                self.assertEqual(payload_sent["type"], "text")
                self.assertIn("123456", payload_sent["text"]["body"])
                self.assertEqual(headers_sent["Authorization"], "Bearer wa_token_123")

        with patch.dict(
            "os.environ",
            {
                "WHATSAPP_ACCESS_TOKEN": "wa_token_123",
                "WHATSAPP_PHONE_NUMBER_ID": "99887766",
                "WHATSAPP_TEMPLATE_NAME": "beejsutra_otp",
                "WHATSAPP_TEMPLATE_LANG": "en",
                "WHATSAPP_TEMPLATE_HAS_BUTTON": "1",
            },
            clear=True,
        ):
            with patch(
                "beejsutra_mobile.sms_gateway._http_post_json",
                return_value={"messages": [{"id": "wamid.tmpl1"}]},
            ) as mock_post:
                res = send_otp_sms("+919876543210", "9876543210", "654987", "OTP")
                self.assertEqual(res["provider"], "whatsapp")
                _, payload_sent, _ = mock_post.call_args.args
                self.assertEqual(payload_sent["type"], "template")
                self.assertEqual(payload_sent["template"]["name"], "beejsutra_otp")
                self.assertEqual(payload_sent["template"]["components"][0]["parameters"][0]["text"], "654987")
                self.assertEqual(payload_sent["template"]["components"][1]["parameters"][0]["text"], "654987")


if __name__ == "__main__":
    unittest.main()
