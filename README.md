# BeejSutra Mobile PWA (`beejsutra-mobile`)

Installable **Progressive Web App (PWA)** for **BeejSutra — From Seed to Market**, built on Python 3.12 + SQLite + Open-Meteo Weather API + Cloudflare HTTPS Tunnel.

---

## 1. Launching on Smartphone over HTTPS

1. Double-click **`Start_BeejSutra_Mobile.bat`** (or run `python main.py --port 8080`).
2. Wait ~5 seconds for the Cloudflare Quick Tunnel to print your live **`https://....trycloudflare.com`** link.
3. Open that `https://` URL in **Chrome (Android)** or **Safari (iPhone)**:
   - On Android Chrome, tap **Install App** (or Chrome menu `⋮` → **Install app / Add to Home screen**) to install **BeejSutra** on your phone with its launcher icon and standalone mobile screen.
   - Allow **Location** and **Microphone** permissions when prompted.

---

## 2. Features Implemented

- **Real Mobile OTP Sign-In (`10-digit`)**: Sends a 6-digit OTP strictly to the owner's mobile number via **TextBee Android SMS** (`TEXTBEE_API_KEY`), **SMS Gateway for Android** (`SMSGATE_LOGIN` / `SMSGATE_PASSWORD`), **Meta WhatsApp Cloud API** (`WHATSAPP_ACCESS_TOKEN` / `WHATSAPP_PHONE_NUMBER_ID`), **Fast2SMS**, or **Twilio** (with WebOTP / `one-time-code` autofill only when the recipient phone receives the message and 30-day persistent `HttpOnly` sessions). Copy `.env.example` to `.env` for local testing or configure Variables in Railway before deploying.
- **3 Primary Dashboard Actions**:
  1. **BUY SEEDS**: Live search bar + category filter strip, all 26 organic-grade 500g seed varieties (`₹100–₹200`, saving `₹50–₹80` vs market organic prices), `500g — <Seed Name>` format everywhere, inline `− qty +` card steppers, floating sticky checkout bar, seed detail bottom sheet, fast checkout, and **My Orders** (cancel mistaken orders or return defective packets).
  2. **SELL CROPS**: Direct farmer procurement prices above typical wholesaler rates (`Potato`/`Tomato` at `₹11/kg` vs `₹4/kg` wholesaler), weight presets (`25–250 kg` + custom), Grade A/B, guaranteed payout comparison, and voice/touch submission.
  3. **LOCATION-BASED SEED RECOMMENDATION**: Explicit GPS Allow / Deny permission screen, manual village/city/district search via Open-Meteo Geocoding, **live Open-Meteo weather card displayed ABOVE recommendations** (location, dynamic weather icon, temp, condition, humidity, rainfall, wind, 3-day forecast, API source, last updated timestamp), weather-matched seed suggestions with weather suitability & explanation, and clear disclaimer.
- **Multilingual Voice Assistant (`English`, `हिंदी`, `ગુજરાતી`)**: Accessible via the center bottom Mic button for voice navigation, weather read-aloud, recommendations read-aloud, multi-item cart additions, order cancel/return, and crop selling.
