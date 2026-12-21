"""Real SMS OTP delivery adapters for BeejSutra Mobile PWA.

Supports zero-cost/free SMS delivery using the developer's or operator's own
real Android SIM or standard Indian/global SMS APIs so OTPs arrive strictly in
the target phone's SMS Messages inbox and are never returned to the browser.

Supported providers (configured via environment variables):
  1. SMS Gateway for Android (api.sms-gate.app) - 100% free via Android SIM:
       SMSGATE_LOGIN, SMSGATE_PASSWORD [, SMSGATE_DEVICE_ID, SMSGATE_SIM_NUMBER, SMSGATE_URL]
  2. TextBee (api.textbee.dev) - Free tier (~300 SMS/mo via Android SIM, no card):
       TEXTBEE_API_KEY [, TEXTBEE_DEVICE_ID, TEXTBEE_SIM_SLOT, TEXTBEE_URL]
  3. Fast2SMS (www.fast2sms.com):
       FAST2SMS_API_KEY [, FAST2SMS_ROUTE ("otp" or "q")]
  4. Twilio (api.twilio.com):
       TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional


class SMSGatewayNotConfiguredError(RuntimeError):
    """Raised when no real SMS delivery provider credentials are configured."""


class SMSDeliveryError(RuntimeError):
    """Raised when an upstream SMS gateway rejects or fails to send the OTP."""


def normalize_webotp_host(host_header: str) -> str:
    """Extract a clean hostname (without port) suitable for WebOTP @domain lines."""
    raw = (host_header or "").strip().split(",")[0].strip()
    if not raw:
        return ""
    if raw.startswith("["):
        # IPv6 bracketed host
        end = raw.find("]")
        host = raw[1:end] if end != -1 else raw
    else:
        host = raw.split(":", 1)[0]
    host = re.sub(r"[^a-zA-Z0-9.-]", "", host).lower()
    return host


def format_otp_sms_text(otp_code: str, lang: str = "en", app_host: str = "") -> str:
    """Format an SMS body compatible with Android Chrome / iOS WebOTP auto-fill.

    The @<host> #<otp> suffix on the final line instructs mobile browsers to
    offer one-tap OTP autofill ONLY after the device actually receives the SMS.
    """
    host = normalize_webotp_host(app_host)
    if lang == "hi":
        body = f"BeejSutra लॉगिन OTP: {otp_code} (3 मिनट के लिए वैध)। इसे किसी के साथ साझा न करें।"
    elif lang == "gu":
        body = f"BeejSutra લૉગિન OTP: {otp_code} (3 મિનિટ માટે માન્ય). કોઈને શેર કરશો નહીં."
    else:
        body = f"Your BeejSutra verification OTP is {otp_code}. Valid for 3 minutes. Do not share with anyone."

    if host:
        return f"{body}\n\n@{host} #{otp_code}"
    return body


def active_sms_provider() -> str:
    """Return the identifier of the currently configured SMS provider, or ''."""
    if os.environ.get("SMSGATE_LOGIN", "").strip() and os.environ.get("SMSGATE_PASSWORD", "").strip():
        return "smsgate"
    if os.environ.get("TEXTBEE_API_KEY", "").strip():
        return "textbee"
    if os.environ.get("FAST2SMS_API_KEY", "").strip():
        return "fast2sms"
    if (
        os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
        and os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
        and os.environ.get("TWILIO_FROM_NUMBER", "").strip()
    ):
        return "twilio"
    return ""


def is_sms_gateway_configured() -> bool:
    """Return True if a real SMS provider is configured in environment variables."""
    return bool(active_sms_provider())


def _http_post_json(
    url: str,
    payload: Dict[str, Any],
    headers: Dict[str, str],
    timeout: float,
) -> Dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    merged_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "BeejSutraMobile/2.0",
        **headers,
    }
    req = urllib.request.Request(url, data=body, headers=merged_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            if not raw.strip():
                return {"ok": True}
            try:
                parsed = json.loads(raw)
                return parsed if isinstance(parsed, dict) else {"data": parsed}
            except json.JSONDecodeError:
                return {"raw": raw[:300]}
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:240]
        except Exception:
            pass
        raise SMSDeliveryError(f"SMS gateway HTTP {exc.code}: {err_body or exc.reason}") from exc
    except Exception as exc:
        raise SMSDeliveryError(f"SMS gateway network error: {exc}") from exc


def _send_via_smsgate(phone_e164: str, message: str, timeout: float) -> Dict[str, Any]:
    login = os.environ["SMSGATE_LOGIN"].strip()
    password = os.environ["SMSGATE_PASSWORD"].strip()
    url = os.environ.get("SMSGATE_URL", "").strip() or "https://api.sms-gate.app/3rdparty/v1/messages"
    token = base64.b64encode(f"{login}:{password}".encode("utf-8")).decode("ascii")

    payload: Dict[str, Any] = {
        "textMessage": {"text": message},
        "phoneNumbers": [phone_e164],
        "ttl": 180,
    }
    device_id = os.environ.get("SMSGATE_DEVICE_ID", "").strip()
    if device_id:
        payload["deviceId"] = device_id
    sim_num = os.environ.get("SMSGATE_SIM_NUMBER", "").strip()
    if sim_num.isdigit():
        payload["simNumber"] = int(sim_num)

    res = _http_post_json(url, payload, {"Authorization": f"Basic {token}"}, timeout=timeout)
    return {
        "provider": "smsgate",
        "provider_label": "SMS Gateway for Android",
        "message_id": str(res.get("id", "")),
        "accepted": True,
    }


def _send_via_textbee(phone_e164: str, message: str, timeout: float) -> Dict[str, Any]:
    api_key = os.environ["TEXTBEE_API_KEY"].strip()
    url = os.environ.get("TEXTBEE_URL", "").strip() or "https://api.textbee.dev/api/v1/gateway/send-sms"
    payload: Dict[str, Any] = {
        "recipients": [phone_e164],
        "message": message,
    }
    device_id = os.environ.get("TEXTBEE_DEVICE_ID", "").strip()
    if device_id:
        payload["deviceId"] = device_id
    sim_slot = os.environ.get("TEXTBEE_SIM_SLOT", "").strip()
    if sim_slot.isdigit():
        payload["simSlotIndex"] = int(sim_slot)

    res = _http_post_json(url, payload, {"x-api-key": api_key}, timeout=timeout)
    msg_id = ""
    if isinstance(res.get("data"), dict):
        msg_id = str(res["data"].get("smsBatchId") or res["data"].get("_id") or "")
    return {
        "provider": "textbee",
        "provider_label": "TextBee Android SMS",
        "message_id": msg_id,
        "accepted": True,
    }


def _send_via_fast2sms(mobile_10: str, otp_code: str, message: str, timeout: float) -> Dict[str, Any]:
    api_key = os.environ["FAST2SMS_API_KEY"].strip()
    route = (os.environ.get("FAST2SMS_ROUTE", "otp").strip() or "otp").lower()
    url = "https://www.fast2sms.com/dev/bulkV2"
    if route == "q":
        payload: Dict[str, Any] = {
            "route": "q",
            "message": message,
            "flash": 0,
            "numbers": mobile_10,
        }
    else:
        payload = {
            "route": "otp",
            "variables_values": otp_code,
            "flash": 0,
            "numbers": mobile_10,
        }
    res = _http_post_json(url, payload, {"authorization": api_key}, timeout=timeout)
    if res.get("return") is False:
        raise SMSDeliveryError(str(res.get("message") or "Fast2SMS rejected the OTP request."))
    return {
        "provider": "fast2sms",
        "provider_label": "Fast2SMS",
        "message_id": str(res.get("request_id", "")),
        "accepted": True,
    }


def _send_via_twilio(phone_e164: str, message: str, timeout: float) -> Dict[str, Any]:
    sid = os.environ["TWILIO_ACCOUNT_SID"].strip()
    token = os.environ["TWILIO_AUTH_TOKEN"].strip()
    from_number = os.environ["TWILIO_FROM_NUMBER"].strip()
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    form_data = urllib.parse.urlencode(
        {"To": phone_e164, "From": from_number, "Body": message}
    ).encode("utf-8")
    basic = base64.b64encode(f"{sid}:{token}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(
        url,
        data=form_data,
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": "BeejSutraMobile/2.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            parsed = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
            return {
                "provider": "twilio",
                "provider_label": "Twilio SMS",
                "message_id": str(parsed.get("sid", "")),
                "accepted": True,
            }
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:240]
        except Exception:
            pass
        raise SMSDeliveryError(f"Twilio HTTP {exc.code}: {err_body or exc.reason}") from exc
    except Exception as exc:
        raise SMSDeliveryError(f"Twilio network error: {exc}") from exc


def send_otp_sms(
    phone_e164: str,
    mobile_10: str,
    otp_code: str,
    message: str,
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """Dispatch an OTP SMS exclusively to the recipient mobile number.

    Raises SMSGatewayNotConfiguredError if no real SMS provider is configured.
    Never returns the OTP code to the caller response.
    """
    provider = active_sms_provider()
    if not provider:
        raise SMSGatewayNotConfiguredError(
            "No real SMS gateway is configured on this server. Configure SMSGATE_LOGIN + "
            "SMSGATE_PASSWORD (free via Android SIM), TEXTBEE_API_KEY, FAST2SMS_API_KEY, or Twilio."
        )

    eff_timeout = 12.0 if timeout is None else float(timeout)
    if provider == "smsgate":
        return _send_via_smsgate(phone_e164, message, eff_timeout)
    if provider == "textbee":
        return _send_via_textbee(phone_e164, message, eff_timeout)
    if provider == "fast2sms":
        return _send_via_fast2sms(mobile_10, otp_code, message, eff_timeout)
    if provider == "twilio":
        return _send_via_twilio(phone_e164, message, eff_timeout)
    raise SMSGatewayNotConfiguredError("Unsupported SMS provider configuration.")
