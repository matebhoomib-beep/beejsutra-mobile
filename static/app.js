/* BeejSutra Mobile PWA Controller (Classic Design + Direct Login + Accurate Live Weather) */

(function () {
  function safeGetStorage(key, fallback = "") {
    try {
      const val = window.localStorage.getItem(key);
      return val !== null ? val : fallback;
    } catch (_) {
      return fallback;
    }
  }

  function safeSetStorage(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch (_) {}
  }

  function safeRemoveStorage(key) {
    try {
      window.localStorage.removeItem(key);
    } catch (_) {}
  }

  let initialCart = [];
  try {
    const parsedCart = JSON.parse(safeGetStorage("beejsutra_mobile_cart", "[]"));
    if (Array.isArray(parsedCart)) initialCart = parsedCart;
  } catch (_) {}

  const initialLang = safeGetStorage("beejsutra_lang", "en");
  const state = {
    lang: initialLang,
    voiceLang: safeGetStorage("beejsutra_voice_lang", "") || initialLang,
    voiceMode: safeGetStorage("beejsutra_voice_mode", "auto"),
    voiceActiveEngine: "live",
    sessionToken: safeGetStorage("beejsutra_mobile_session", ""),
    currentScreen: "screen-auth",
    history: [],
    farmer: null,
    seeds: [],
    selectedCategory: "all",
    detailSeed: null,
    locationState: null, // { latitude, longitude, location_name, source }
    weatherData: null,
    weatherFetchedAt: 0,
    recommendations: [],
    isWeatherCached: false,
    cart: initialCart,
    paymentMethod: "QR Code",
    lastOrder: null,
    ordersList: [],
    pendingOrderAction: null,
    sellCropId: "potato",
    sellWeightKg: 50,
    sellGrade: "A",
    sellPayoutMethod: "Direct UPI / Bank",
    ttsEnabled: true,
    recognition: null,
    isListening: false,
    accumulatedFinal: "",
    latestTranscript: "",
    silenceTimer: null,
    stopFlushTimer: null,
    pendingSubmitOnEnd: false,
    restartAttempts: 0,
    micStream: null,
    audioCtx: null,
    processorNode: null,
    sampleRate: 44100,
    pcmChunks: [],
    speechDetected: false,
    lastLoudTime: 0,
    deferredInstallPrompt: null,
    otpChallengeId: "",
    otpPhone10: "",
    otpCountryCode: "+91",
    otpDeliveryChannel: "sms",
    otpExpiresAtMs: 0,
    otpResendUntilMs: 0,
    otpTimerId: null,
    otpVerifying: false,
    webOtpAbort: null,
  };

  function t(key) {
    const dict = window.BEEJSUTRA_MOBILE_I18N[state.lang] || window.BEEJSUTRA_MOBILE_I18N.en;
    return dict[key] !== undefined ? dict[key] : (window.BEEJSUTRA_MOBILE_I18N.en[key] || key);
  }

  function showToast(msg) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.add("show");
    setTimeout(() => el.classList.remove("show"), 2700);
  }

  function prefix500g(seedObj) {
    const rawName = seedObj.names[state.lang] || seedObj.names.en;
    return `500g — ${rawName}`;
  }

  function saveCart() {
    try {
      const compact = state.cart.map((c) => ({ seed_id: c.seed.id, quantity: c.quantity }));
      safeSetStorage("beejsutra_mobile_cart", JSON.stringify(compact));
    } catch (_) {}
  }

  function restoreCartFromStorage() {
    try {
      const compact = JSON.parse(safeGetStorage("beejsutra_mobile_cart", "[]"));
      const rebuilt = [];
      compact.forEach((it) => {
        const s = state.seeds.find((x) => x.id === it.seed_id);
        if (s && it.quantity > 0) rebuilt.push({ seed: s, quantity: it.quantity });
      });
      state.cart = rebuilt;
    } catch (_) {
      state.cart = [];
    }
  }

  async function parseJsonSafe(res) {
    const raw = await res.text();
    if (!raw) return {};
    try {
      return JSON.parse(raw);
    } catch (_) {
      return { error: `Unexpected server response (${res.status})` };
    }
  }

  async function apiGet(url) {
    const headers = {};
    if (state.sessionToken) headers["Authorization"] = `Bearer ${state.sessionToken}`;
    const res = await fetch(url, { credentials: "same-origin", headers });
    const data = await parseJsonSafe(res);
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  async function apiPost(url, payload) {
    const headers = { "Content-Type": "application/json" };
    if (state.sessionToken) headers["Authorization"] = `Bearer ${state.sessionToken}`;
    const res = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers,
      body: JSON.stringify(payload),
    });
    const data = await parseJsonSafe(res);
    if (!res.ok) {
      const err = new Error(data.error || `Request failed (${res.status})`);
      err.payload = data;
      err.status = res.status;
      throw err;
    }
    return data;
  }

  /* ---- Language & Translations ---- */
  function applyTranslations() {
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.getAttribute("data-i18n"));
    });
    document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      el.setAttribute("placeholder", t(el.getAttribute("data-i18n-placeholder")));
    });
    document.querySelectorAll(".lang-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-lang") === state.lang);
    });
    updateHeaderUI();
    renderVoiceSamples();
    renderVoiceSettings();
    updateTtsButton();
    updateMobileDigitCount();
    updateOtpTimersUI();
    updateOtpChannelNotice();

    if (state.currentScreen === "screen-recommend") renderWeatherAndRecs();
    if (state.currentScreen === "screen-buy-seeds") renderCatalog();
    if (state.currentScreen === "screen-checkout") renderCheckout();
    if (state.currentScreen === "screen-orders") renderOrdersList();
    if (state.currentScreen === "screen-sell-crops") renderSellCrops();
  }

  function setLanguage(lang) {
    if (!["en", "hi", "gu"].includes(lang)) return;
    state.lang = lang;
    state.voiceLang = lang;
    safeSetStorage("beejsutra_lang", lang);
    safeSetStorage("beejsutra_voice_lang", lang);
    applyTranslations();
    renderVoiceSettings();
  }

  /* ---- Navigation ---- */
  function updateHeaderUI() {
    const isLoggedIn = Boolean(state.farmer);
    const isHome = state.currentScreen === "screen-home";
    document.getElementById("bottom-nav").style.display = isLoggedIn ? "grid" : "none";
    document.getElementById("btn-header-orders").style.display = isLoggedIn ? "inline-flex" : "none";
    document.getElementById("btn-logout").style.display = isLoggedIn ? "inline-flex" : "none";
    document.getElementById("btn-back").style.display = isLoggedIn && !isHome ? "inline-flex" : "none";
    document.getElementById("header-farmer-tag").textContent = isLoggedIn ? state.farmer.name : "";

    const greetingEl = document.getElementById("home-greeting");
    if (greetingEl) {
      greetingEl.textContent = isLoggedIn
        ? t("greeting_title").replace("{name}", state.farmer.name)
        : t("greeting_title").replace("{name}", "Kisan Bhai");
    }

    const totalCart = state.cart.reduce((s, i) => s + i.quantity, 0);
    const cartBtn = document.getElementById("btn-header-cart");
    if (isLoggedIn && totalCart > 0) {
      cartBtn.style.display = "inline-flex";
      cartBtn.textContent = `🛒 ${totalCart}`;
    } else {
      cartBtn.style.display = "none";
    }

    document.querySelectorAll(".bnav-item").forEach((btn) => {
      const target = btn.getAttribute("data-nav");
      const active =
        target === state.currentScreen ||
        (target === "screen-recommend" && state.currentScreen === "screen-location") ||
        (target === "screen-buy-seeds" && state.currentScreen === "screen-checkout");
      btn.classList.toggle("active", active);
    });
  }

  function navigateTo(screenId, pushHistory = true) {
    if (!state.farmer && screenId !== "screen-auth") {
      screenId = "screen-auth";
    }
    if (pushHistory && state.currentScreen !== screenId && state.currentScreen !== "screen-auth") {
      state.history.push(state.currentScreen);
    }
    state.currentScreen = screenId;
    document.querySelectorAll(".screen").forEach((s) => s.classList.toggle("active", s.id === screenId));
    window.scrollTo({ top: 0, behavior: "smooth" });
    updateHeaderUI();
  }

  function goBack() {
    const prev = state.history.pop();
    if (prev) navigateTo(prev, false);
    else navigateTo("screen-home", false);
  }

  /* ---- Farmer Registration & Free 10-Digit OTP Verification ---- */
  function showAuthError(msg, showSmsSetupHelp = false) {
    const box = document.getElementById("auth-error-box");
    if (!box) return;
    if (!msg) {
      box.style.display = "none";
      box.textContent = "";
      return;
    }
    box.textContent = msg;
    if (showSmsSetupHelp) {
      const note = document.createElement("div");
      note.className = "sms-setup-notice";
      note.textContent = t("sms_setup_help_body");
      box.appendChild(note);
    }
    box.style.display = "block";
  }

  function extractMobile10(rawInput, countryCode = "+91") {
    const digits = (rawInput || "").replace(/\D/g, "");
    const ccDigits = (countryCode || "+91").replace(/\D/g, "") || "91";
    if (digits.length === 10) return digits === "0000000000" ? "" : digits;
    if (digits.length === 11 && digits.startsWith("0")) {
      const ten = digits.slice(1);
      return ten === "0000000000" ? "" : ten;
    }
    if (digits.length === 10 + ccDigits.length && digits.startsWith(ccDigits)) {
      const ten = digits.slice(ccDigits.length);
      return ten === "0000000000" ? "" : ten;
    }
    return "";
  }

  function updateMobileDigitCount() {
    const mobileEl = document.getElementById("reg-mobile");
    const badgeEl = document.getElementById("mobile-digit-count");
    if (!mobileEl || !badgeEl) return;
    const rawDigits = (mobileEl.value || "").replace(/\D/g, "");
    const cc = (document.getElementById("reg-country-code")?.value || "+91").replace(/\D/g, "") || "91";
    let displayLen = rawDigits.length;
    if (rawDigits.length === 11 && rawDigits.startsWith("0")) displayLen = 10;
    else if (rawDigits.length === 10 + cc.length && rawDigits.startsWith(cc)) displayLen = 10;
    const valid = extractMobile10(mobileEl.value, "+" + cc).length === 10;
    badgeEl.textContent = valid ? `10/10 ✓` : `${displayLen}/10 ${t("digits_suffix")}`;
    badgeEl.classList.toggle("valid", valid);
    badgeEl.classList.toggle("invalid", !valid && displayLen > 10);
  }

  function prefillRememberedFarmer() {
    const savedMobile = safeGetStorage("beejsutra_remembered_mobile", "");
    const savedName = safeGetStorage("beejsutra_remembered_name", "");
    const savedVillage = safeGetStorage("beejsutra_remembered_village", "");
    const savedCc = safeGetStorage("beejsutra_remembered_cc", "+91");
    const nameEl = document.getElementById("reg-name");
    const villageEl = document.getElementById("reg-village");
    const ccEl = document.getElementById("reg-country-code");
    const mobileEl = document.getElementById("reg-mobile");
    if (ccEl && savedCc) ccEl.value = savedCc;
    if (nameEl && !nameEl.value && savedName) nameEl.value = savedName;
    if (villageEl && !villageEl.value && savedVillage) villageEl.value = savedVillage;
    if (mobileEl && !mobileEl.value && savedMobile) mobileEl.value = savedMobile;
    updateMobileDigitCount();
  }

  function getOtpBoxes() {
    return Array.from(document.querySelectorAll("#otp-inputs-row .otp-box"));
  }

  function getEnteredOtp() {
    return getOtpBoxes().map((b) => (b.value || "").replace(/\D/g, "")).join("");
  }

  function setOtpBoxesValue(codeStr) {
    const digits = (codeStr || "").replace(/\D/g, "").slice(0, 6);
    const boxes = getOtpBoxes();
    boxes.forEach((box, idx) => {
      box.value = digits[idx] || "";
    });
  }

  function clearOtpTimers() {
    if (state.otpTimerId) {
      clearInterval(state.otpTimerId);
      state.otpTimerId = null;
    }
  }

  function updateOtpTimersUI() {
    const expEl = document.getElementById("otp-expiry-text");
    const resendBtn = document.getElementById("btn-resend-otp");
    if (!expEl || !resendBtn) return;

    const now = Date.now();
    const expRem = Math.max(0, Math.ceil((state.otpExpiresAtMs - now) / 1000));
    if (state.otpExpiresAtMs > 0) {
      if (expRem > 0) {
        const mm = String(Math.floor(expRem / 60)).padStart(2, "0");
        const ss = String(expRem % 60).padStart(2, "0");
        expEl.textContent = t("otp_valid_label").replace("{time}", `${mm}:${ss}`);
        expEl.style.color = "var(--text-muted)";
      } else {
        expEl.textContent = t("otp_expired_label");
        expEl.style.color = "var(--danger)";
      }
    }

    const resRem = Math.max(0, Math.ceil((state.otpResendUntilMs - now) / 1000));
    if (resRem > 0) {
      resendBtn.disabled = true;
      resendBtn.textContent = t("resend_wait_label").replace("{sec}", resRem);
    } else {
      resendBtn.disabled = false;
      resendBtn.textContent = t("resend_otp_btn");
    }
  }

  function startOtpTimers(expiresSec, cooldownSec) {
    clearOtpTimers();
    const now = Date.now();
    state.otpExpiresAtMs = now + (expiresSec || 180) * 1000;
    state.otpResendUntilMs = now + (cooldownSec || 20) * 1000;
    updateOtpTimersUI();
    state.otpTimerId = setInterval(() => {
      updateOtpTimersUI();
      if (Date.now() > state.otpExpiresAtMs && Date.now() > state.otpResendUntilMs) {
        clearOtpTimers();
      }
    }, 1000);
  }

  function showAuthStep(step) {
    const detailsEl = document.getElementById("auth-step-details");
    const otpEl = document.getElementById("auth-step-otp");
    if (!detailsEl || !otpEl) return;
    if (step === "otp") {
      detailsEl.style.display = "none";
      otpEl.style.display = "block";
    } else {
      otpEl.style.display = "none";
      detailsEl.style.display = "block";
      clearOtpTimers();
      abortWebOtpListener();
    }
  }

  function abortWebOtpListener() {
    if (state.webOtpAbort) {
      try { state.webOtpAbort.abort(); } catch (_) {}
      state.webOtpAbort = null;
    }
  }

  function startWebOtpListener() {
    abortWebOtpListener();
    if (!("OTPCredential" in window) || !navigator.credentials || typeof navigator.credentials.get !== "function") {
      return;
    }
    if (typeof AbortController === "undefined") return;
    const ac = new AbortController();
    state.webOtpAbort = ac;
    navigator.credentials
      .get({ otp: { transport: ["sms"] }, signal: ac.signal })
      .then((credential) => {
        if (!credential || !credential.code) return;
        const code = String(credential.code).replace(/\D/g, "").slice(0, 6);
        if (code.length === 6) {
          setOtpBoxesValue(code);
          verifyOtpCode();
        }
      })
      .catch(() => {
        // Ignored cleanly if aborted, unsupported over non-HTTPS, or user cancels
      });
  }

  function updateOtpChannelNotice() {
    const isWa = state.otpDeliveryChannel === "whatsapp";
    const lblEl = document.getElementById("otp-sent-to-label");
    const titleEl = document.getElementById("sms-inbox-notice-title");
    const descEl = document.getElementById("sms-inbox-notice-desc");
    if (lblEl) lblEl.textContent = t(isWa ? "otp_sent_to_whatsapp_label" : "otp_sent_to_label");
    if (titleEl) titleEl.textContent = t(isWa ? "whatsapp_inbox_notice_title" : "sms_inbox_notice_title");
    if (descEl) descEl.textContent = t(isWa ? "whatsapp_inbox_notice_desc" : "sms_inbox_notice_desc");
  }

  async function sendOtpCode(isResend = false) {
    showAuthError("");
    const nameInput = document.getElementById("reg-name");
    const mobileInput = document.getElementById("reg-mobile");
    const cc = document.getElementById("reg-country-code").value || "+91";

    const nameVal = (nameInput.value || "").trim();
    const mobile10 = extractMobile10(mobileInput.value, cc);

    if (!nameVal) {
      showAuthStep("details");
      showAuthError(t("err_name_required"));
      nameInput.focus();
      return;
    }
    if (mobile10.length !== 10) {
      showAuthStep("details");
      showAuthError(t("err_mobile_invalid"));
      mobileInput.focus();
      return;
    }

    // Normalize input field cleanly to exact 10 digits
    mobileInput.value = mobile10;
    updateMobileDigitCount();

    const btn = document.getElementById("btn-send-otp");
    const resendBtn = document.getElementById("btn-resend-otp");
    btn.disabled = true;
    btn.textContent = t("sending_otp_btn");
    if (isResend && resendBtn) resendBtn.disabled = true;

    try {
      const resp = await apiPost("/api/auth/send-otp", {
        name: nameVal,
        mobile: mobile10,
        country_code: cc,
        preferred_lang: state.lang,
      });

      state.otpChallengeId = resp.challenge_id || "";
      state.otpPhone10 = resp.mobile_10 || mobile10;
      state.otpCountryCode = cc;
      state.otpDeliveryChannel = (resp.delivery && resp.delivery.channel) || "sms";

      document.getElementById("otp-phone-display").textContent = `${cc} ${state.otpPhone10}`;
      setOtpBoxesValue("");
      updateOtpChannelNotice();

      showAuthStep("otp");
      startOtpTimers(resp.expires_in_seconds || 180, resp.resend_cooldown_seconds || 20);
      if (state.otpDeliveryChannel === "whatsapp") {
        abortWebOtpListener();
        showToast(t("whatsapp_sent_toast"));
      } else {
        startWebOtpListener();
        showToast(t("otp_sent_toast"));
      }
      const firstBox = getOtpBoxes()[0];
      if (firstBox) setTimeout(() => firstBox.focus(), 60);
    } catch (err) {
      const payload = err.payload || {};
      const errMsg = err.message || "Unable to send OTP. Please try again.";
      const missingGateway =
        payload.code === "SMS_GATEWAY_NOT_CONFIGURED" || /gateway is not configured/i.test(errMsg);
      const displayMsg =
        !missingGateway && payload.detail ? `${errMsg} (${payload.detail})` : errMsg;
      showAuthError(displayMsg, missingGateway);
      if (isResend) updateOtpTimersUI();
    } finally {
      btn.disabled = false;
      btn.textContent = t("send_otp_btn");
    }
  }

  async function verifyOtpCode() {
    if (state.otpVerifying) return;
    showAuthError("");

    const nameVal = (document.getElementById("reg-name").value || "").trim();
    const villageVal = (document.getElementById("reg-village").value || "").trim();
    const cc = state.otpCountryCode || document.getElementById("reg-country-code").value || "+91";
    const mobile10 = state.otpPhone10 || extractMobile10(document.getElementById("reg-mobile").value, cc);
    const otpCode = getEnteredOtp();

    if (otpCode.length !== 6) {
      showAuthError(t("err_otp_incomplete"));
      const firstEmpty = getOtpBoxes().find((b) => !b.value) || getOtpBoxes()[0];
      if (firstEmpty) firstEmpty.focus();
      return;
    }

    const btn = document.getElementById("btn-verify-otp");
    state.otpVerifying = true;
    btn.disabled = true;
    btn.textContent = t("verifying_otp_btn");

    try {
      const resp = await apiPost("/api/auth/verify-otp", {
        name: nameVal,
        village: villageVal,
        mobile: mobile10,
        country_code: cc,
        preferred_lang: state.lang,
        challenge_id: state.otpChallengeId,
        otp: otpCode,
      });

      clearOtpTimers();
      abortWebOtpListener();
      state.otpChallengeId = "";
      state.farmer = resp.farmer;
      if (resp.session_token) {
        state.sessionToken = resp.session_token;
        safeSetStorage("beejsutra_mobile_session", resp.session_token);
      }
      // Remember the farmer's verified 10-digit number for future sign-ins
      safeSetStorage("beejsutra_remembered_mobile", resp.verified_mobile || mobile10);
      safeSetStorage("beejsutra_remembered_name", nameVal);
      if (villageVal) safeSetStorage("beejsutra_remembered_village", villageVal);
      safeSetStorage("beejsutra_remembered_cc", cc);

      showAuthStep("details");
      navigateTo("screen-home", false);
      checkInitialLocationFlow();
    } catch (err) {
      const rowEl = document.getElementById("otp-inputs-row");
      if (rowEl) {
        rowEl.classList.remove("shake");
        void rowEl.offsetWidth;
        rowEl.classList.add("shake");
      }
      showAuthError(err.message || "OTP verification failed.");
    } finally {
      state.otpVerifying = false;
      btn.disabled = false;
      btn.textContent = t("verify_otp_btn");
    }
  }

  async function logoutFarmer() {
    try { await apiPost("/api/auth/logout", {}); } catch (_) {}
    clearOtpTimers();
    abortWebOtpListener();
    state.farmer = null;
    state.sessionToken = "";
    state.otpChallengeId = "";
    safeRemoveStorage("beejsutra_mobile_session");
    state.history = [];
    showAuthStep("details");
    prefillRememberedFarmer();
    navigateTo("screen-auth", false);
  }

  /* ---- Location Permission & Open-Meteo Weather Recommendations ---- */
  function checkInitialLocationFlow() {
    if (!state.locationState && !safeGetStorage("beejsutra_loc_asked", "")) {
      safeSetStorage("beejsutra_loc_asked", "1");
      openLocationPrompt();
    }
  }

  function openLocationPrompt(showManual = false) {
    document.getElementById("loc-status-banner").style.display = "none";
    document.getElementById("manual-loc-card").style.display = showManual ? "block" : "none";
    const locInput = document.getElementById("manual-loc-input");
    if (
      locInput &&
      !locInput.value.trim() &&
      state.farmer &&
      state.farmer.village &&
      state.farmer.village !== "Registered Mobile User"
    ) {
      locInput.value = state.farmer.village;
    }
    if (showManual) searchManualLocations((locInput && locInput.value) || "");
    navigateTo("screen-location");
  }

  function openRecommendationsScreen() {
    if (!state.locationState) {
      openLocationPrompt(false);
      return;
    }
    navigateTo("screen-recommend");
    const isStale = !state.weatherData || Date.now() - state.weatherFetchedAt > 300000;
    if (isStale) {
      loadWeatherRecommendations(state.locationState);
    } else {
      renderWeatherAndRecs();
    }
  }

  function requestGPSLocation() {
    const banner = document.getElementById("loc-status-banner");
    banner.style.display = "block";
    banner.className = "alert-box alert-info";
    banner.textContent = t("detecting_gps");

    if (!navigator.geolocation) {
      banner.className = "alert-box alert-warn";
      banner.textContent = t("gps_failed_note");
      document.getElementById("manual-loc-card").style.display = "block";
      searchManualLocations("");
      return;
    }

    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const loc = {
          latitude: pos.coords.latitude,
          longitude: pos.coords.longitude,
          location_name: "",
          source: "gps",
        };
        state.locationState = loc;
        safeSetStorage("beejsutra_last_loc", JSON.stringify(loc));
        navigateTo("screen-recommend");
        loadWeatherRecommendations(loc);
      },
      () => {
        banner.className = "alert-box alert-warn";
        banner.textContent = t("gps_failed_note");
        document.getElementById("manual-loc-card").style.display = "block";
        searchManualLocations("");
      },
      { enableHighAccuracy: false, timeout: 6000, maximumAge: 300000 }
    );
  }

  async function searchManualLocations(query) {
    const listEl = document.getElementById("loc-results-list");
    listEl.innerHTML = "...";
    try {
      const res = await apiGet(`/api/locations/search?q=${encodeURIComponent(query || "")}`);
      const results = res.results || [];
      listEl.innerHTML = "";
      if (!results.length) {
        listEl.innerHTML = `<span class="m-sub">No matching village/district found. Try another spelling.</span>`;
        return;
      }
      results.forEach((loc) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "chip-btn";
        btn.textContent = loc.region ? `${loc.name}, ${loc.region}` : loc.name;
        btn.addEventListener("click", () => {
          const picked = {
            latitude: loc.latitude,
            longitude: loc.longitude,
            location_name: loc.region ? `${loc.name}, ${loc.region}, ${loc.country || "India"}` : loc.name,
            source: "manual",
          };
          state.locationState = picked;
          safeSetStorage("beejsutra_last_loc", JSON.stringify(picked));
          navigateTo("screen-recommend");
          loadWeatherRecommendations(picked);
        });
        listEl.appendChild(btn);
      });
    } catch (err) {
      listEl.innerHTML = `<span class="m-sub">${err.message}</span>`;
    }
  }

  async function loadWeatherRecommendations(loc) {
    document.getElementById("weather-loading-card").style.display = "block";
    document.getElementById("weather-error-card").style.display = "none";
    document.getElementById("weather-api-card").style.display = "none";
    document.getElementById("recommendations-section").style.display = "none";

    try {
      const res = await apiPost("/api/weather/recommend", {
        latitude: loc.latitude,
        longitude: loc.longitude,
        location_name: loc.location_name || "",
      });
      state.weatherData = res.weather;
      state.weatherFetchedAt = Date.now();
      state.recommendations = res.recommendations || [];
      state.isWeatherCached = false;
      state.locationState = {
        ...loc,
        location_name: res.weather.location_name,
      };
      renderWeatherAndRecs();
    } catch (err) {
      document.getElementById("weather-loading-card").style.display = "none";
      const payload = err.payload || {};
      if (payload.last_successful_weather) {
        state.weatherData = payload.last_successful_weather;
        state.recommendations = payload.recommendations || [];
        state.isWeatherCached = true;
        renderWeatherAndRecs();
      } else {
        document.getElementById("weather-error-card").style.display = "block";
      }
    }
  }

  function renderWeatherAndRecs() {
    document.getElementById("weather-loading-card").style.display = "none";
    const w = state.weatherData;
    if (!w) {
      document.getElementById("weather-error-card").style.display = "block";
      return;
    }

    document.getElementById("weather-error-card").style.display = "none";
    document.getElementById("weather-api-card").style.display = "block";
    document.getElementById("recommendations-section").style.display = "block";

    const cachedBanner = document.getElementById("weather-cached-banner");
    if (state.isWeatherCached) {
      cachedBanner.style.display = "block";
      cachedBanner.textContent = t("weather_cached_warning").replace("{time}", w.last_updated.replace("T", " "));
    } else {
      cachedBanner.style.display = "none";
    }

    const curr = w.current;
    document.getElementById("w-loc-name").textContent = w.location_name;
    document.getElementById("w-coords").textContent = `${Number(w.latitude).toFixed(3)}°, ${Number(w.longitude).toFixed(3)}°`;
    document.getElementById("w-temp").textContent = `${curr.temperature_c}°C`;
    document.getElementById("w-condition").textContent = curr.condition_labels[state.lang] || curr.condition_labels.en;
    document.getElementById("w-humidity").textContent = `${curr.humidity_percent}%`;
    document.getElementById("w-rain").textContent = `${curr.precipitation_mm} mm`;
    document.getElementById("w-wind").textContent = `${curr.wind_speed_kmh} km/h`;
    document.getElementById("w-source").textContent = w.api_source;
    const stationRow = document.getElementById("w-station-row");
    if (stationRow && w.observation_station) {
      stationRow.style.display = "block";
      document.getElementById("w-station").textContent = w.observation_station;
    } else if (stationRow) {
      stationRow.style.display = "none";
    }
    document.getElementById("w-updated").textContent = w.last_updated.replace("T", " ");

    const forecastGrid = document.getElementById("w-forecast-grid");
    forecastGrid.innerHTML = (w.forecast || [])
      .map((day) => {
        const cond = day.condition_labels[state.lang] || day.condition_labels.en;
        return `
          <div class="forecast-day">
            <div style="font-weight: 800; color: var(--forest);">${day.date.slice(5)}</div>
            <div style="color: var(--text-muted); margin: 2px 0;">${cond}</div>
            <div style="font-weight: 800;">${day.temp_min}°–${day.temp_max}°C</div>
            <div style="color: var(--leaf); font-weight: 700;">${day.precipitation_sum}mm (${day.precipitation_probability_max}%)</div>
          </div>
        `;
      })
      .join("");

    const recList = document.getElementById("rec-list");
    recList.innerHTML = "";
    state.recommendations.forEach((rec) => {
      const card = document.createElement("div");
      card.className = "rec-card";
      const fullName = prefix500g(rec);
      const saveRs = Math.max(0, (rec.market_organic_price || rec.price) - rec.price);
      const saveText = t("save_rs_label").replace("{save}", saveRs);
      const availText = t("packets_avail_label").replace("{qty}", rec.stock_qty);
      const condText = rec.suitable_weather[state.lang] || rec.suitable_weather.en;
      const whyText = rec.explanation[state.lang] || rec.explanation.en;

      card.innerHTML = `
        <div class="rec-card-top">
          <img src="${rec.image}" alt="${fullName}" />
          <div style="flex: 1; min-width: 0;">
            <div class="rec-title">${fullName}</div>
            <div class="rec-price-row">
              <span class="rec-price">₹${rec.price}</span>
              <span class="rec-save-pill">${saveText}</span>
            </div>
            <div class="rec-stock">${availText}</div>
          </div>
        </div>
        <div class="rec-weather-box">
          <div><strong>${t("suitable_weather_label")}</strong> ${condText}</div>
          <div style="margin-top: 4px;"><strong>${t("why_recommended_label")}</strong> ${whyText}</div>
        </div>
        <div class="rec-card-actions">
          <button type="button" class="btn-secondary btn-rec-detail">${t("view_details_btn")}</button>
          <button type="button" class="btn-primary btn-rec-add" style="min-height: 44px;">${t("add_to_cart_btn")}</button>
        </div>
      `;
      card.querySelector(".btn-rec-detail").addEventListener("click", () => openSeedDetail(rec.id));
      card.querySelector(".btn-rec-add").addEventListener("click", () => {
        addItemsToCart([{ seed_id: rec.id, quantity: 1 }]);
        showToast(t("added_to_cart_toast").replace("{item}", fullName));
      });
      recList.appendChild(card);
    });
  }

  function speakWeatherAloud() {
    if (!state.weatherData) return;
    const w = state.weatherData;
    const c = w.current;
    const cond = c.condition_labels[state.lang] || c.condition_labels.en;
    const msg =
      state.lang === "hi"
        ? `${w.location_name} में तापमान ${c.temperature_c} डिग्री, मौसम ${cond}, नमी ${c.humidity_percent} प्रतिशत, और बारिश ${c.precipitation_mm} मिलीमीटर है।`
        : state.lang === "gu"
        ? `${w.location_name} માં તાપમાન ${c.temperature_c} ડિગ્રી, હવામાન ${cond}, ભેજ ${c.humidity_percent} ટકા અને વરસાદ ${c.precipitation_mm} મિલીમીટર છે.`
        : `Weather for ${w.location_name}: ${c.temperature_c} degrees Celsius, ${cond}, humidity ${c.humidity_percent} percent, rainfall ${c.precipitation_mm} millimeters.`;
    speakText(msg, state.lang);
  }

  function speakRecommendationsAloud() {
    if (!state.recommendations.length) return;
    const topNames = state.recommendations.slice(0, 3).map((r) => prefix500g(r)).join(", ");
    const msg =
      state.lang === "hi"
        ? `आपके मौसम के अनुसार शीर्ष बीज हैं: ${topNames}।`
        : state.lang === "gu"
        ? `તમારા હવામાન મુજબ મુખ્ય બિયારણ છે: ${topNames}.`
        : `Top recommended seeds for your local weather are: ${topNames}.`;
    speakText(msg, state.lang);
  }

  /* ---- Buy Seeds & Seed Details ---- */
  function openBuySeeds(category = null) {
    if (category) {
      state.selectedCategory = category;
      document.querySelectorAll("#category-tabs .cat-pill").forEach((c) => {
        c.classList.toggle("active", c.getAttribute("data-cat") === category);
      });
    }
    renderCatalog();
    navigateTo("screen-buy-seeds");
  }

  function renderCatalog() {
    const grid = document.getElementById("catalog-grid");
    grid.innerHTML = "";
    const filtered =
      state.selectedCategory === "all"
        ? state.seeds
        : state.seeds.filter((s) => s.category === state.selectedCategory);

    filtered.forEach((seed) => {
      const fullName = prefix500g(seed);
      const inStock = seed.availability === "in_stock";
      const saveRs = Math.max(0, seed.market_organic_price - seed.price);
      const card = document.createElement("div");
      card.className = "seed-tile";
      card.innerHTML = `
        <img src="${seed.image}" alt="${fullName}" loading="lazy" />
        <span class="stock-badge ${inStock ? "stock-in" : "stock-low"}">${inStock ? t("in_stock") : t("low_stock")} (${seed.stock_qty})</span>
        <div class="seed-tile-name">${fullName}</div>
        <div class="seed-tile-price">₹${seed.price}</div>
        <div class="seed-tile-org"><span style="text-decoration: line-through;">₹${seed.market_organic_price}</span> &bull; <strong style="color: var(--success);">${t("save_rs_label").replace("{save}", saveRs)}</strong></div>
        <button type="button" class="btn-primary btn-tile-add" style="min-height: 40px; font-size: 0.86rem; padding: 8px;">${t("add_to_cart_btn")}</button>
      `;
      card.querySelector("img").addEventListener("click", () => openSeedDetail(seed.id));
      card.querySelector(".seed-tile-name").addEventListener("click", () => openSeedDetail(seed.id));
      card.querySelector(".btn-tile-add").addEventListener("click", () => {
        addItemsToCart([{ seed_id: seed.id, quantity: 1 }]);
        showToast(t("added_to_cart_toast").replace("{item}", fullName));
      });
      grid.appendChild(card);
    });
  }

  function openSeedDetail(seedId) {
    const seed = state.seeds.find((s) => s.id === seedId);
    if (!seed) return;
    state.detailSeed = seed;
    const fullName = prefix500g(seed);
    const saveRs = Math.max(0, seed.market_organic_price - seed.price);

    document.getElementById("detail-title").textContent = fullName;
    document.getElementById("detail-img").src = seed.image;
    document.getElementById("detail-price").textContent = `₹${seed.price}`;
    document.getElementById("detail-org-compare").textContent = `${t("organic_market_label")} ₹${seed.market_organic_price} (${t("save_rs_label").replace("{save}", saveRs)})`;
    document.getElementById("detail-stock").textContent = t("packets_avail_label").replace("{qty}", seed.stock_qty);
    document.getElementById("detail-weather").textContent =
      seed.weather_profile.conditions[state.lang] || seed.weather_profile.conditions.en;
    document.getElementById("detail-harvest").textContent = `₹${seed.harvest_rate_per_kg} ${t("per_kg")} (${t("mandi_ref_label")}: ₹${seed.mandi_reference_rate}${t("per_kg")})`;

    document.getElementById("seed-detail-modal").classList.add("open");
  }

  function closeSeedDetail() {
    document.getElementById("seed-detail-modal").classList.remove("open");
  }

  /* ---- Multi-Item Cart & Checkout ---- */
  function addItemsToCart(itemsList) {
    (itemsList || []).forEach((entry) => {
      const s = state.seeds.find((x) => x.id === entry.seed_id);
      if (!s) return;
      const qty = Math.max(1, Number(entry.quantity) || 1);
      const existing = state.cart.find((c) => c.seed.id === s.id);
      if (existing) existing.quantity = Math.min(100, existing.quantity + qty);
      else state.cart.push({ seed: s, quantity: Math.min(100, qty) });
    });
    saveCart();
    updateHeaderUI();
  }

  function clearCart() {
    state.cart = [];
    saveCart();
    updateHeaderUI();
    if (state.currentScreen === "screen-checkout") renderCheckout();
  }

  function openCheckout() {
    renderCheckout();
    navigateTo("screen-checkout");
  }

  function updateCheckoutPaymentDisplay(grandTotal) {
    document.querySelectorAll("#checkout-pay-grid [data-pay]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-pay") === state.paymentMethod);
    });
    const qrBox = document.getElementById("qr-payment-box");
    const cashBox = document.getElementById("cash-payment-box");
    if (!qrBox || !cashBox) return;

    if (!state.cart.length || grandTotal <= 0) {
      qrBox.style.display = "none";
      cashBox.style.display = "none";
      return;
    }

    if (state.paymentMethod === "QR Code") {
      qrBox.style.display = "flex";
      cashBox.style.display = "none";
      const qrImg = document.getElementById("qr-payment-img");
      if (qrImg) qrImg.src = `/api/payment/qr?amount=${encodeURIComponent(grandTotal)}`;
      const qrAmt = document.getElementById("qr-pay-amount");
      if (qrAmt) qrAmt.textContent = `₹${grandTotal.toLocaleString("en-IN")}`;
      const upiLink = document.getElementById("btn-open-upi");
      if (upiLink) {
        upiLink.href = `upi://pay?pa=beejsutra@upi&pn=BeejSutra%20Seeds&am=${encodeURIComponent(grandTotal)}&cu=INR&tn=BeejSutra%20Seed%20Order`;
      }
    } else {
      qrBox.style.display = "none";
      cashBox.style.display = "block";
      const cashDesc = document.getElementById("cash-pay-desc");
      if (cashDesc) cashDesc.textContent = t("cash_pay_note").replace("{amount}", grandTotal.toLocaleString("en-IN"));
    }
  }

  function renderCheckout() {
    const listEl = document.getElementById("cart-items-list");
    listEl.innerHTML = "";
    let grandTotal = 0;

    if (!state.cart.length) {
      listEl.innerHTML = `<div class="alert-box alert-info" style="text-align: center;">${t("empty_cart_msg")}</div>`;
      document.getElementById("checkout-total").textContent = "₹0";
      document.getElementById("btn-confirm-order").disabled = true;
      updateCheckoutPaymentDisplay(0);
      return;
    }

    document.getElementById("btn-confirm-order").disabled = false;
    state.cart.forEach((entry, idx) => {
      const fullName = prefix500g(entry.seed);
      const sub = entry.seed.price * entry.quantity;
      grandTotal += sub;
      const row = document.createElement("div");
      row.className = "cart-row";
      row.innerHTML = `
        <img src="${entry.seed.image}" alt="${fullName}" />
        <div style="flex: 1; min-width: 0;">
          <div style="font-weight: 800; font-size: 0.9rem; color: var(--forest);">${fullName}</div>
          <div style="font-size: 0.8rem; color: var(--text-muted);">₹${entry.seed.price} &times; ${entry.quantity} = <strong>₹${sub}</strong></div>
        </div>
        <div style="display: flex; align-items: center; gap: 6px;">
          <button type="button" class="qty-mini-btn btn-dec">-</button>
          <span style="font-weight: 800; min-width: 18px; text-align: center;">${entry.quantity}</span>
          <button type="button" class="qty-mini-btn btn-inc">+</button>
        </div>
      `;
      row.querySelector(".btn-dec").addEventListener("click", () => {
        if (entry.quantity > 1) entry.quantity -= 1;
        else state.cart.splice(idx, 1);
        saveCart();
        updateHeaderUI();
        renderCheckout();
      });
      row.querySelector(".btn-inc").addEventListener("click", () => {
        entry.quantity = Math.min(100, entry.quantity + 1);
        saveCart();
        updateHeaderUI();
        renderCheckout();
      });
      listEl.appendChild(row);
    });

    document.getElementById("checkout-total").textContent = `₹${grandTotal.toLocaleString("en-IN")}`;
    updateCheckoutPaymentDisplay(grandTotal);
  }

  async function confirmOrder() {
    if (!state.cart.length) return;
    try {
      const res = await apiPost("/api/orders", {
        items: state.cart.map((c) => ({ seed_id: c.seed.id, quantity: c.quantity })),
        payment_method: state.paymentMethod,
        lang: state.lang,
      });
      const order = res.order;
      state.lastOrder = order;
      const lines = (order.items || [])
        .map((it) => `${it.seed_name} &times; ${it.quantity} = ₹${it.subtotal}`)
        .join("<br/>");

      document.getElementById("order-receipt-rows").innerHTML = `
        <div class="receipt-row"><span>${t("receipt_order_id")}</span><strong>${order.order_id}</strong></div>
        <div class="receipt-row"><span>${t("receipt_farmer")}</span><strong>${order.farmer_name}</strong></div>
        <div class="receipt-row"><span>${t("receipt_items")}</span><strong style="text-align: right;">${lines}</strong></div>
        <div class="receipt-row"><span>${t("receipt_qty")}</span><strong>${order.quantity}</strong></div>
        <div class="receipt-row"><span>${t("receipt_payment")}</span><strong>${order.payment_method}</strong></div>
        <div class="receipt-row"><span>${t("receipt_total")}</span><strong>₹${order.total_amount.toLocaleString("en-IN")}</strong></div>
      `;
      clearCart();
      navigateTo("screen-order-receipt", false);
    } catch (err) {
      showToast(err.message);
    }
  }

  /* ---- Orders & Cancel/Return ---- */
  async function openOrdersScreen(autoAction = null) {
    try {
      const res = await apiGet("/api/orders");
      state.ordersList = res.orders || [];
      renderOrdersList();
      navigateTo("screen-orders");
      if (autoAction === "cancel" || autoAction === "return") {
        const target = state.ordersList.find((o) => o.status === "confirmed");
        if (target) openOrderActionModal(target, autoAction);
      }
    } catch (err) {
      showToast(err.message);
    }
  }

  function renderOrdersList() {
    const listEl = document.getElementById("orders-list");
    listEl.innerHTML = "";
    if (!state.ordersList.length) {
      listEl.innerHTML = `<div class="alert-box alert-info" style="text-align: center;">${t("no_orders_msg")}</div>`;
      return;
    }

    state.ordersList.forEach((order) => {
      const stCls = order.status === "cancelled" ? "status-cancelled" : order.status === "returned" ? "status-returned" : "status-confirmed";
      const stLbl = order.status === "cancelled" ? t("order_status_cancelled") : order.status === "returned" ? t("order_status_returned") : t("order_status_confirmed");
      const itemsLine = (order.items || []).map((i) => `${i.seed_name} × ${i.quantity}`).join(", ") || order.seed_name;
      const card = document.createElement("div");
      card.className = "order-card";
      card.innerHTML = `
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
          <strong style="color: var(--forest);">${order.order_id}</strong>
          <span class="status-pill ${stCls}">${stLbl}</span>
        </div>
        <div style="font-weight: 700; font-size: 0.9rem; margin-bottom: 4px;">${itemsLine}</div>
        <div style="font-size: 0.8rem; color: var(--text-muted);">₹${order.total_amount} • ${order.payment_method} • ${order.created_at.replace("T", " ")}</div>
        ${order.action_reason ? `<div style="font-size: 0.8rem; color: #7D4427; font-weight: 700; margin-top: 4px;">${order.action_reason}</div>` : ""}
        ${
          order.status === "confirmed"
            ? `<div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 10px;">
                 <button type="button" class="btn-danger-outline btn-cancel-ord">${t("cancel_order_btn")}</button>
                 <button type="button" class="btn-warn-outline btn-ret-ord">${t("return_defective_btn")}</button>
               </div>`
            : ""
        }
      `;
      if (order.status === "confirmed") {
        card.querySelector(".btn-cancel-ord").addEventListener("click", () => openOrderActionModal(order, "cancel"));
        card.querySelector(".btn-ret-ord").addEventListener("click", () => openOrderActionModal(order, "return"));
      }
      listEl.appendChild(card);
    });
  }

  function openOrderActionModal(order, actionType) {
    const isCancel = actionType === "cancel";
    const reasons = isCancel ? t("cancel_reasons") : t("return_reasons");
    state.pendingOrderAction = { orderId: order.order_id, actionType, reason: reasons[0] || "" };
    document.getElementById("order-action-title").textContent = isCancel ? t("cancel_modal_title") : t("return_modal_title");
    document.getElementById("order-action-summary").textContent = `${order.order_id} • ${order.seed_name}`;
    document.getElementById("order-refund-value").textContent = `₹${order.total_amount}`;
    document.getElementById("btn-submit-order-action").textContent = isCancel ? t("confirm_cancel_btn") : t("confirm_return_btn");
    document.getElementById("order-reason-input").value = "";

    const wrap = document.getElementById("order-reasons-wrap");
    wrap.innerHTML = "";
    reasons.forEach((r, idx) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = `chip-btn ${idx === 0 ? "active" : ""}`;
      chip.textContent = r;
      chip.addEventListener("click", () => {
        wrap.querySelectorAll(".chip-btn").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        state.pendingOrderAction.reason = r;
      });
      wrap.appendChild(chip);
    });
    document.getElementById("order-action-modal").classList.add("open");
  }

  function closeOrderActionModal() {
    state.pendingOrderAction = null;
    document.getElementById("order-action-modal").classList.remove("open");
  }

  async function submitOrderAction() {
    if (!state.pendingOrderAction) return;
    const { orderId, actionType, reason } = state.pendingOrderAction;
    const custom = document.getElementById("order-reason-input").value.trim();
    const endpoint = actionType === "cancel" ? "/api/orders/cancel" : "/api/orders/return";
    try {
      await apiPost(endpoint, { order_id: orderId, reason: custom || reason });
      closeOrderActionModal();
      showToast(actionType === "cancel" ? t("order_cancelled_toast") : t("order_returned_toast"));
      openOrdersScreen(null);
    } catch (err) {
      showToast(err.message);
    }
  }

  /* ---- Sell Crops ---- */
  function openSellCrops() {
    renderSellCrops();
    navigateTo("screen-sell-crops");
  }

  function getSelectedSellCrop() {
    return state.seeds.find((s) => s.id === state.sellCropId) || state.seeds[0];
  }

  function updateSellPayoutDisplay() {
    const crop = getSelectedSellCrop();
    if (!crop) return;
    const rate = state.sellGrade === "B" ? Math.round(crop.harvest_rate_per_kg * 0.88 * 100) / 100 : crop.harvest_rate_per_kg;
    const total = Math.round(rate * state.sellWeightKg);
    const mandiTotal = Math.round(crop.mandi_reference_rate * state.sellWeightKg);
    const extra = Math.max(0, total - mandiTotal);
    const extraText = extra > 0 ? ` (${t("extra_vs_wholesaler").replace("{extra}", extra.toLocaleString("en-IN"))})` : "";
    document.getElementById("sell-total-payout").textContent = `₹${total.toLocaleString("en-IN")}${extraText}`;
  }

  function renderSellCrops() {
    const grid = document.getElementById("sell-crops-grid");
    grid.innerHTML = "";
    state.seeds.forEach((crop) => {
      const name = crop.names[state.lang] || crop.names.en;
      const card = document.createElement("button");
      card.type = "button";
      card.className = `sell-crop-card ${crop.id === state.sellCropId ? "active" : ""}`;
      card.innerHTML = `
        <img src="${crop.image}" alt="${name}" />
        <div style="font-weight: 800; font-size: 0.82rem; color: var(--forest);">${name}</div>
        <div style="font-size: 0.78rem; font-weight: 800; color: var(--success);">${t("beej_rate_label")}: ₹${crop.harvest_rate_per_kg}${t("per_kg")}</div>
        <div style="font-size: 0.7rem; color: var(--text-muted); text-decoration: line-through;">${t("mandi_ref_label")}: ₹${crop.mandi_reference_rate}${t("per_kg")}</div>
      `;
      card.addEventListener("click", () => {
        state.sellCropId = crop.id;
        renderSellCrops();
      });
      grid.appendChild(card);
    });

    document.getElementById("sell-weight-input").value = state.sellWeightKg;
    document.querySelectorAll(".weight-pill").forEach((p) => {
      p.classList.toggle("active", Number(p.getAttribute("data-weight")) === Number(state.sellWeightKg));
    });
    document.querySelectorAll("[data-grade]").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-grade") === state.sellGrade);
    });
    updateSellPayoutDisplay();
  }

  async function confirmCropSale() {
    const crop = getSelectedSellCrop();
    if (!crop) return;
    try {
      const res = await apiPost("/api/sales", {
        crop_id: crop.id,
        weight_kg: state.sellWeightKg,
        quality_grade: state.sellGrade,
        payout_method: state.sellPayoutMethod,
        lang: state.lang,
      });
      const sale = res.sale;
      document.getElementById("sale-receipt-rows").innerHTML = `
        <div class="receipt-row"><span>${t("receipt_sale_id")}</span><strong>${sale.sale_id}</strong></div>
        <div class="receipt-row"><span>${t("receipt_farmer")}</span><strong>${sale.farmer_name}</strong></div>
        <div class="receipt-row"><span>${t("receipt_crop")}</span><strong>${sale.crop_name} (Grade ${sale.quality_grade})</strong></div>
        <div class="receipt-row"><span>${t("receipt_weight")}</span><strong>${sale.weight_kg} kg</strong></div>
        <div class="receipt-row"><span>${t("receipt_rate")}</span><strong>₹${sale.rate_per_kg} ${t("per_kg")}</strong></div>
        <div class="receipt-row"><span>${t("receipt_payout")}</span><strong>₹${sale.total_payout.toLocaleString("en-IN")}</strong></div>
      `;
      navigateTo("screen-sale-receipt", false);
    } catch (err) {
      showToast(err.message);
    }
  }

  /* ---- Voice Assistant (Smart Auto + 3x Low-Voice Boost + Multilingual STT & TTS) ---- */
  function renderVoiceSettings() {
    document.querySelectorAll("#voice-lang-pills .vset-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-vlang") === state.voiceLang);
    });
    document.querySelectorAll("#voice-mode-pills .vset-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-vmode") === state.voiceMode);
    });
  }

  function setVoiceLanguage(vlang) {
    if (!["en", "hi", "gu"].includes(vlang)) return;
    state.voiceLang = vlang;
    safeSetStorage("beejsutra_voice_lang", vlang);
    renderVoiceSettings();
    if (state.isListening) {
      stopListening(false);
      setTimeout(startListeningFlow, 150);
    }
  }

  function setVoiceModeSetting(vmode) {
    if (!["auto", "boost"].includes(vmode)) return;
    state.voiceMode = vmode;
    safeSetStorage("beejsutra_voice_mode", vmode);
    renderVoiceSettings();
    if (state.isListening) {
      stopListening(false);
      setTimeout(startListeningFlow, 150);
    }
  }

  function openVoiceModal() {
    const toast = document.getElementById("toast");
    if (toast) toast.classList.remove("show");
    document.getElementById("voice-modal").classList.add("open");
    document.getElementById("voice-status-text").textContent = t("voice_ready");
    renderVoiceSamples();
    renderVoiceSettings();
    const boostBtn = document.getElementById("btn-voice-switch-boost");
    if (boostBtn) boostBtn.style.display = "none";
  }

  function closeVoiceModal() {
    stopListening(false);
    document.getElementById("voice-modal").classList.remove("open");
  }

  function updateTtsButton() {
    document.getElementById("btn-toggle-tts").textContent = state.ttsEnabled ? t("voice_sound_on") : t("voice_sound_off");
  }

  function speakText(text, lang) {
    if (!state.ttsEnabled || !("speechSynthesis" in window)) return;
    try {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = lang === "hi" ? "hi-IN" : lang === "gu" ? "gu-IN" : "en-IN";
      window.speechSynthesis.speak(u);
    } catch (_) {}
  }

  function renderVoiceSamples() {
    const wrap = document.getElementById("voice-samples-wrap");
    wrap.innerHTML = "";
    (t("voice_samples") || []).forEach((phrase) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip-btn";
      btn.textContent = `"${phrase}"`;
      btn.addEventListener("click", () => handleVoiceUtterance(phrase));
      wrap.appendChild(btn);
    });
  }

  function speakCurrentScreenAloud() {
    if (state.currentScreen === "screen-recommend" && state.weatherData) {
      speakWeatherAloud();
      return;
    }
    if (state.currentScreen === "screen-home") {
      speakText(`${t("greeting_title").replace("{name}", state.farmer ? state.farmer.name : "")} ${t("action_buy_seeds")}, ${t("action_sell_crops")}, ${t("action_recommend")}`, state.lang);
      return;
    }
    if (state.currentScreen === "screen-buy-seeds") {
      speakText(`${t("buy_seeds_title")}. ${t("buy_seeds_subtitle")}`, state.lang);
      return;
    }
    if (state.currentScreen === "screen-checkout") {
      const total = document.getElementById("checkout-total").textContent;
      speakText(`${t("checkout_title")}. ${t("total_amount_label")}: ${total}`, state.lang);
      return;
    }
    if (state.currentScreen === "screen-sell-crops") {
      const payout = document.getElementById("sell-total-payout").textContent;
      speakText(`${t("sell_crops_title")}. ${t("estimated_payout_label")}: ${payout}`, state.lang);
      return;
    }
    speakText(t("brand_title"), state.lang);
  }

  function handleContextualVoiceConfirm() {
    if (document.getElementById("seed-detail-modal").classList.contains("open")) {
      document.getElementById("btn-detail-add").click();
      return;
    }
    if (document.getElementById("order-action-modal").classList.contains("open")) {
      submitOrderAction();
      return;
    }
    if (state.currentScreen === "screen-checkout" && state.cart.length) {
      confirmOrder();
      return;
    }
    if (state.currentScreen === "screen-sell-crops") {
      confirmCropSale();
      return;
    }
    if (state.currentScreen === "screen-location") {
      requestGPSLocation();
    }
  }

  function handleContextualVoiceCancel() {
    if (document.getElementById("seed-detail-modal").classList.contains("open")) {
      closeSeedDetail();
      return;
    }
    if (document.getElementById("order-action-modal").classList.contains("open")) {
      closeOrderActionModal();
      return;
    }
    if (state.currentScreen === "screen-location") {
      document.getElementById("manual-loc-card").style.display = "block";
      searchManualLocations("");
      return;
    }
    goBack();
  }

  async function handleVoiceUtterance(utterance) {
    const clean = (utterance || "").trim();
    if (!clean) return;
    document.getElementById("voice-text-input").value = clean;
    try {
      const res = await apiPost("/api/voice/interpret", { utterance: clean, lang: state.voiceLang || state.lang });
      await applyInterpretedVoiceResponse(res);
    } catch (err) {
      showToast(err.message);
    }
  }

  async function applyInterpretedVoiceResponse(res) {
    if (!res) return;
    const bubble = document.getElementById("voice-reply-bubble");
    if (res.reply) {
      bubble.textContent = res.reply;
      bubble.style.display = "block";
      speakText(res.reply, res.language || state.voiceLang || state.lang);
    }

    const action = res.action || {};
    if (action.language) setLanguage(action.language);
    if (action.clear_cart) clearCart();
    if (action.payment_method) state.paymentMethod = action.payment_method;
    if (action.items && action.items.length) addItemsToCart(action.items);

    if (action.read_aloud) {
      speakCurrentScreenAloud();
      return;
    }
    if (action.confirm_contextual) {
      setTimeout(() => {
        closeVoiceModal();
        handleContextualVoiceConfirm();
      }, 700);
      return;
    }
    if (action.cancel_contextual) {
      setTimeout(() => {
        closeVoiceModal();
        handleContextualVoiceCancel();
      }, 700);
      return;
    }

    if (!action.screen || action.screen === "stay") {
      if (state.currentScreen === "screen-checkout") renderCheckout();
      return;
    }
    if (!state.farmer) {
      showToast(t("auth_subtitle"));
      return;
    }

    setTimeout(() => {
      closeVoiceModal();
      if (action.screen === "home") navigateTo("screen-home");
      else if (action.screen === "back") goBack();
      else if (action.screen === "location") openLocationPrompt(false);
      else if (action.screen === "recommend") {
        openRecommendationsScreen();
        if (action.read_weather) setTimeout(speakWeatherAloud, 900);
        if (action.read_recommendations) setTimeout(speakRecommendationsAloud, 1200);
      } else if (action.screen === "buy_seeds") {
        openBuySeeds(action.category || "all");
      } else if (action.screen === "seed_detail" && action.seed_id) {
        openBuySeeds("all");
        openSeedDetail(action.seed_id);
      } else if (action.screen === "checkout") {
        openCheckout();
        if (action.confirm_order && state.cart.length) confirmOrder();
      } else if (action.screen === "orders") {
        openOrdersScreen(action.order_action || null);
      } else if (action.screen === "sell_crops") {
        if (action.crop_id) state.sellCropId = action.crop_id;
        if (action.weight_kg) state.sellWeightKg = action.weight_kg;
        if (action.quality_grade) state.sellGrade = action.quality_grade;
        openSellCrops();
        if (action.confirm_sale) confirmCropSale();
      }
    }, 950);
  }

  function setMicLevel(pct) {
    const fill = document.getElementById("mic-level-fill");
    if (fill) fill.style.width = `${Math.max(0, Math.min(100, pct))}%`;
  }

  function downsampleTo16kWavBase64(chunks, inputSampleRate) {
    let totalLen = 0;
    chunks.forEach((c) => { totalLen += c.length; });
    const merged = new Float32Array(totalLen);
    let offset = 0;
    chunks.forEach((c) => {
      merged.set(c, offset);
      offset += c.length;
    });

    const targetRate = 16000;
    const ratio = inputSampleRate / targetRate;
    const outLen = Math.max(1, Math.floor(merged.length / ratio));
    const pcm16 = new Int16Array(outLen);

    for (let i = 0; i < outLen; i++) {
      const start = Math.floor(i * ratio);
      const end = Math.min(merged.length, Math.floor((i + 1) * ratio));
      let sum = 0;
      let count = 0;
      for (let j = start; j < end; j++) {
        sum += merged[j];
        count += 1;
      }
      const sample = Math.max(-1, Math.min(1, count ? sum / count : 0));
      pcm16[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
    }

    const buffer = new ArrayBuffer(44 + pcm16.length * 2);
    const view = new DataView(buffer);
    const writeStr = (pos, str) => {
      for (let i = 0; i < str.length; i++) view.setUint8(pos + i, str.charCodeAt(i));
    };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + pcm16.length * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, targetRate, true);
    view.setUint32(28, targetRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, pcm16.length * 2, true);

    const bytes = new Uint8Array(buffer);
    let byteOffset = 44;
    for (let i = 0; i < pcm16.length; i++) {
      view.setInt16(byteOffset, pcm16[i], true);
      byteOffset += 2;
    }

    let binary = "";
    const chunkSize = 0x8000;
    for (let i = 0; i < bytes.length; i += chunkSize) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunkSize));
    }
    return btoa(binary);
  }

  function cleanupAudioRecorder() {
    if (state.processorNode) {
      try { state.processorNode.disconnect(); } catch (_) {}
      state.processorNode = null;
    }
    if (state.micStream) {
      state.micStream.getTracks().forEach((tr) => tr.stop());
      state.micStream = null;
    }
    if (state.audioCtx) {
      try { state.audioCtx.close(); } catch (_) {}
      state.audioCtx = null;
    }
    setMicLevel(0);
  }

  async function submitBoostedAudio() {
    const chunks = state.pcmChunks.slice();
    const rate = state.sampleRate;
    state.pcmChunks = [];
    if (!chunks.length) {
      document.getElementById("voice-status-text").textContent = t("voice_no_speech_detected");
      return;
    }
    document.getElementById("voice-status-text").textContent = t("voice_processing");
    try {
      const b64 = downsampleTo16kWavBase64(chunks, rate);
      const res = await apiPost("/api/voice/transcribe", {
        audio_base64: b64,
        lang: state.voiceLang || state.lang,
      });
      if (!res.transcript) {
        document.getElementById("voice-status-text").textContent = t("voice_no_speech_detected");
        return;
      }
      document.getElementById("voice-text-input").value = res.transcript;
      document.getElementById("voice-status-text").textContent = t("voice_ready");
      await applyInterpretedVoiceResponse(res);
    } catch (err) {
      document.getElementById("voice-status-text").textContent = t("voice_ready");
      showToast(err.message);
    }
  }

  function finalizeLiveCaptured() {
    if (state.stopFlushTimer) {
      clearTimeout(state.stopFlushTimer);
      state.stopFlushTimer = null;
    }
    state.pendingSubmitOnEnd = false;
    const captured = (document.getElementById("voice-text-input").value || state.latestTranscript || "").trim();
    state.accumulatedFinal = "";
    state.latestTranscript = "";
    if (captured) {
      handleVoiceUtterance(captured);
    } else {
      document.getElementById("voice-status-text").textContent = t("voice_no_speech_detected");
      const boostBtn = document.getElementById("btn-voice-switch-boost");
      if (boostBtn) boostBtn.style.display = "inline-flex";
    }
  }

  function stopListening(submitCaptured = false) {
    if (state.silenceTimer) {
      clearTimeout(state.silenceTimer);
      state.silenceTimer = null;
    }
    if (state.stopFlushTimer) {
      clearTimeout(state.stopFlushTimer);
      state.stopFlushTimer = null;
    }

    const wasListening = state.isListening;
    const activeEngine = state.voiceActiveEngine;
    state.isListening = false;

    document.getElementById("btn-voice-mic").classList.remove("listening");
    document.getElementById("btn-voice-done").style.display = "none";
    document.getElementById("voice-status-text").textContent = t("voice_ready");
    setMicLevel(0);

    if (activeEngine === "boost") {
      cleanupAudioRecorder();
      if (wasListening && submitCaptured) {
        submitBoostedAudio();
      } else {
        state.pcmChunks = [];
      }
      return;
    }

    if (state.recognition && wasListening) {
      if (submitCaptured) {
        state.pendingSubmitOnEnd = true;
        try { state.recognition.stop(); } catch (_) {}
        // Wait briefly for rec.onresult + rec.onend to flush trailing spoken words cleanly
        state.stopFlushTimer = setTimeout(() => {
          if (state.pendingSubmitOnEnd) finalizeLiveCaptured();
        }, 550);
        return;
      }
      state.pendingSubmitOnEnd = false;
      try { state.recognition.abort(); } catch (_) {
        try { state.recognition.stop(); } catch (_) {}
      }
    } else if (submitCaptured) {
      finalizeLiveCaptured();
    }
  }

  async function startBoostedRecorder() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      document.getElementById("voice-status-text").textContent = t("voice_mic_unavailable");
      return;
    }
    state.voiceActiveEngine = "boost";
    const boostBtn = document.getElementById("btn-voice-switch-boost");
    if (boostBtn) boostBtn.style.display = "none";

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: false,
          autoGainControl: true,
          channelCount: 1,
        },
      });
      const AudioContextCls = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioContextCls();
      if (ctx.state === "suspended") await ctx.resume();

      const source = ctx.createMediaStreamSource(stream);
      const gainNode = ctx.createGain();
      gainNode.gain.value = 3.5;

      const processor = ctx.createScriptProcessor(4096, 1, 1);
      state.micStream = stream;
      state.audioCtx = ctx;
      state.processorNode = processor;
      state.sampleRate = ctx.sampleRate || 44100;
      state.pcmChunks = [];
      state.speechDetected = false;
      state.lastLoudTime = Date.now();
      state.isListening = true;
      const startedAt = Date.now();

      document.getElementById("voice-text-input").value = "";
      document.getElementById("btn-voice-mic").classList.add("listening");
      document.getElementById("btn-voice-done").style.display = "inline-flex";
      document.getElementById("voice-status-text").textContent = t("voice_listening");

      processor.onaudioprocess = (e) => {
        if (!state.isListening) return;
        const input = e.inputBuffer.getChannelData(0);
        state.pcmChunks.push(new Float32Array(input));

        let sumSq = 0;
        for (let i = 0; i < input.length; i++) sumSq += input[i] * input[i];
        const rms = Math.sqrt(sumSq / input.length);
        setMicLevel(Math.round(rms * 280));

        const now = Date.now();
        if (now - startedAt > 12000) {
          stopListening(true);
          return;
        }
        if (rms > 0.008) {
          state.speechDetected = true;
          state.lastLoudTime = now;
        } else if (state.speechDetected && now - state.lastLoudTime > 2400) {
          stopListening(true);
        }
      };

      source.connect(gainNode);
      gainNode.connect(processor);
      processor.connect(ctx.destination);
    } catch (err) {
      state.isListening = false;
      cleanupAudioRecorder();
      document.getElementById("btn-voice-mic").classList.remove("listening");
      document.getElementById("btn-voice-done").style.display = "none";
      const errName = (err && err.name) || "";
      document.getElementById("voice-status-text").textContent =
        errName === "NotAllowedError" || errName === "PermissionDeniedError"
          ? t("voice_mic_denied")
          : t("voice_mic_unavailable");
    }
  }

  function spawnRecognition() {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec || !state.isListening) return;

    const isAndroid = /android/i.test(navigator.userAgent || "");
    const rec = new SpeechRec();
    const vLang = state.voiceLang || state.lang;
    rec.lang = vLang === "hi" ? "hi-IN" : vLang === "gu" ? "gu-IN" : "en-IN";
    rec.continuous = !isAndroid;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    state.recognition = rec;

    rec.onaudiostart = () => {
      if (state.recognition !== rec) return;
      if (state.isListening) setMicLevel(28);
    };

    rec.onspeechstart = () => {
      if (state.recognition !== rec) return;
      if (state.isListening) setMicLevel(80);
    };

    rec.onspeechend = () => {
      if (state.recognition !== rec) return;
      if (state.isListening) setMicLevel(22);
    };

    rec.onresult = (event) => {
      if (state.recognition !== rec) return;
      let sFinal = "";
      let sInterim = "";
      for (let i = 0; i < event.results.length; i++) {
        const chunk = ((event.results[i][0] && event.results[i][0].transcript) || "").trim();
        if (!chunk) continue;
        if (event.results[i].isFinal) sFinal += chunk + " ";
        else sInterim += chunk + " ";
      }
      const combined = `${state.accumulatedFinal} ${sFinal}${sInterim}`.replace(/\s+/g, " ").trim();
      if (combined) {
        state.latestTranscript = combined;
        state.restartAttempts = 0;
        document.getElementById("voice-text-input").value = combined;
        setMicLevel(90);
        if (state.silenceTimer) clearTimeout(state.silenceTimer);
        state.silenceTimer = setTimeout(() => { if (state.isListening) stopListening(true); }, 4000);
      }
    };

    rec.onerror = (ev) => {
      if (state.recognition !== rec) return;
      const code = (ev && ev.error) || "";
      if ((code === "no-speech" || code === "aborted") && state.isListening) return;
      if (code === "network" || code === "audio-capture" || code === "service-not-allowed" || code === "language-not-supported") {
        // Automatic fallback to high-sensitivity boosted WAV recorder -> /api/voice/transcribe
        state.recognition = null;
        state.isListening = false;
        try { rec.abort(); } catch (_) {}
        startBoostedRecorder();
        return;
      }
      state.recognition = null;
      stopListening(false);
      document.getElementById("voice-status-text").textContent =
        code === "not-allowed" ? t("voice_mic_denied") : t("voice_mic_unavailable");
      const boostBtn = document.getElementById("btn-voice-switch-boost");
      if (boostBtn && navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
        boostBtn.style.display = "inline-flex";
      }
    };

    rec.onend = () => {
      if (state.recognition !== rec) return;
      state.recognition = null;
      if (!state.isListening) {
        setMicLevel(0);
        if (state.pendingSubmitOnEnd) finalizeLiveCaptured();
        return;
      }
      if (state.latestTranscript) state.accumulatedFinal = state.latestTranscript;
      if (state.restartAttempts < 12) {
        state.restartAttempts += 1;
        setTimeout(() => { if (state.isListening && state.voiceActiveEngine === "live") spawnRecognition(); }, 100);
      } else {
        stopListening(Boolean(state.latestTranscript));
      }
    };

    try {
      rec.start();
    } catch (_) {
      state.recognition = null;
      state.isListening = false;
      startBoostedRecorder();
    }
  }

  function startListeningFlow() {
    if ("speechSynthesis" in window) {
      try { window.speechSynthesis.cancel(); } catch (_) {}
    }
    const boostBtn = document.getElementById("btn-voice-switch-boost");
    if (boostBtn) boostBtn.style.display = "none";

    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (state.voiceMode === "boost" || !SpeechRec) {
      startBoostedRecorder();
      return;
    }

    state.voiceActiveEngine = "live";
    state.isListening = true;
    state.pendingSubmitOnEnd = false;
    state.accumulatedFinal = "";
    state.latestTranscript = "";
    state.restartAttempts = 0;
    document.getElementById("voice-text-input").value = "";
    document.getElementById("btn-voice-mic").classList.add("listening");
    document.getElementById("btn-voice-done").style.display = "inline-flex";
    document.getElementById("voice-status-text").textContent = t("voice_listening");
    spawnRecognition();
  }

  function toggleMicListening() {
    if (state.isListening) {
      stopListening(true);
      return;
    }
    startListeningFlow();
  }

  /* ---- PWA Installation ---- */
  function setupPWA() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      state.deferredInstallPrompt = e;
      document.getElementById("btn-install-top").style.display = "inline-flex";
      document.getElementById("install-banner").style.display = "flex";
    });

    const isIos = /iphone|ipad|ipod/i.test(navigator.userAgent);
    const isStandalone = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone;
    if (isIos && !isStandalone) {
      document.getElementById("install-banner").style.display = "flex";
      document.getElementById("install-banner-sub").textContent = t("ios_install_hint");
      document.getElementById("btn-install-banner").style.display = "none";
    }
  }

  async function triggerInstall() {
    if (!state.deferredInstallPrompt) return;
    state.deferredInstallPrompt.prompt();
    await state.deferredInstallPrompt.userChoice;
    state.deferredInstallPrompt = null;
    document.getElementById("btn-install-top").style.display = "none";
    document.getElementById("install-banner").style.display = "none";
  }

  /* ---- Bind Events & Boot ---- */
  function bindEvents() {
    document.querySelectorAll(".lang-btn").forEach((b) =>
      b.addEventListener("click", () => setLanguage(b.getAttribute("data-lang")))
    );
    document.getElementById("btn-back").addEventListener("click", goBack);
    document.getElementById("btn-logout").addEventListener("click", logoutFarmer);
    document.getElementById("btn-header-orders").addEventListener("click", () => openOrdersScreen(null));
    document.getElementById("btn-header-cart").addEventListener("click", openCheckout);
    document.getElementById("btn-install-top").addEventListener("click", triggerInstall);
    document.getElementById("btn-install-banner").addEventListener("click", triggerInstall);

    // 10-Digit Mobile + Free 6-Digit OTP Auth Events
    const mobileEl = document.getElementById("reg-mobile");
    mobileEl.addEventListener("input", () => {
      const digitsOnly = mobileEl.value.replace(/\D/g, "");
      const ccDigits = (document.getElementById("reg-country-code").value || "+91").replace(/\D/g, "") || "91";
      // Auto-strip pasted +91 / 91 or leading 0 prefix if valid length, keep user typing digits clean
      if (digitsOnly.length === 10 + ccDigits.length && digitsOnly.startsWith(ccDigits)) {
        mobileEl.value = digitsOnly.slice(ccDigits.length);
      } else if (digitsOnly.length === 11 && digitsOnly.startsWith("0")) {
        mobileEl.value = digitsOnly.slice(1);
      } else {
        mobileEl.value = digitsOnly;
      }
      updateMobileDigitCount();
    });
    document.getElementById("reg-country-code").addEventListener("change", updateMobileDigitCount);

    document.getElementById("auth-form").addEventListener("submit", (e) => {
      e.preventDefault();
      sendOtpCode(false);
    });
    document.getElementById("otp-verify-form").addEventListener("submit", (e) => {
      e.preventDefault();
      verifyOtpCode();
    });
    document.getElementById("btn-edit-mobile").addEventListener("click", () => {
      showAuthError("");
      showAuthStep("details");
      document.getElementById("reg-mobile").focus();
    });
    document.getElementById("btn-resend-otp").addEventListener("click", () => sendOtpCode(true));

    const otpBoxes = getOtpBoxes();
    otpBoxes.forEach((box, idx) => {
      box.addEventListener("focus", () => {
        try { box.select(); } catch (_) {}
      });
      box.addEventListener("input", (e) => {
        const clean = (e.target.value || "").replace(/\D/g, "");
        if (clean.length >= 3) {
          setOtpBoxesValue(clean);
          const filled = getEnteredOtp();
          if (filled.length === 6) verifyOtpCode();
          else if (otpBoxes[Math.min(5, clean.length)]) otpBoxes[Math.min(5, clean.length)].focus();
          return;
        }
        const single = clean.length === 2 ? clean.slice(-1) : clean;
        e.target.value = single;
        if (single && idx < 5) {
          otpBoxes[idx + 1].focus();
        }
        if (getEnteredOtp().length === 6) {
          verifyOtpCode();
        }
      });
      box.addEventListener("keydown", (e) => {
        if (e.key === "Backspace" && !box.value && idx > 0) {
          otpBoxes[idx - 1].value = "";
          otpBoxes[idx - 1].focus();
        } else if (e.key === "ArrowLeft" && idx > 0) {
          otpBoxes[idx - 1].focus();
        } else if (e.key === "ArrowRight" && idx < 5) {
          otpBoxes[idx + 1].focus();
        }
      });
      box.addEventListener("paste", (e) => {
        const pasted = (e.clipboardData && e.clipboardData.getData("text")) || "";
        const digits = pasted.replace(/\D/g, "");
        if (digits.length >= 2) {
          e.preventDefault();
          setOtpBoxesValue(digits);
          if (getEnteredOtp().length === 6) verifyOtpCode();
        }
      });
    });

    // Home 3 Primary Actions
    document.getElementById("dash-buy-seeds").addEventListener("click", () => openBuySeeds());
    document.getElementById("dash-sell-crops").addEventListener("click", openSellCrops);
    document.getElementById("dash-recommend").addEventListener("click", openRecommendationsScreen);

    // Bottom Navigation
    document.querySelectorAll(".bnav-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        const dest = btn.getAttribute("data-nav");
        if (dest === "screen-home") navigateTo("screen-home");
        else if (dest === "screen-recommend") openRecommendationsScreen();
        else if (dest === "screen-buy-seeds") openBuySeeds();
        else if (dest === "screen-sell-crops") openSellCrops();
      });
    });

    // Location & Weather
    document.getElementById("btn-allow-gps").addEventListener("click", requestGPSLocation);
    document.getElementById("btn-deny-manual").addEventListener("click", () => {
      document.getElementById("manual-loc-card").style.display = "block";
      searchManualLocations(document.getElementById("manual-loc-input").value || "");
    });
    document.getElementById("manual-loc-form").addEventListener("submit", (e) => {
      e.preventDefault();
      searchManualLocations(document.getElementById("manual-loc-input").value);
    });
    document.getElementById("btn-refresh-weather").addEventListener("click", () => {
      if (state.locationState) loadWeatherRecommendations(state.locationState);
      else openLocationPrompt(false);
    });
    document.getElementById("btn-change-loc").addEventListener("click", () => openLocationPrompt(false));
    document.getElementById("btn-retry-weather").addEventListener("click", () => {
      if (state.locationState) loadWeatherRecommendations(state.locationState);
      else openLocationPrompt(false);
    });
    document.getElementById("btn-error-change-loc").addEventListener("click", () => openLocationPrompt(false));
    document.getElementById("btn-read-weather").addEventListener("click", speakWeatherAloud);
    document.getElementById("btn-read-recs").addEventListener("click", speakRecommendationsAloud);

    // Catalog & Detail
    document.querySelectorAll("#category-tabs .cat-pill").forEach((tab) => {
      tab.addEventListener("click", () => {
        document.querySelectorAll("#category-tabs .cat-pill").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        state.selectedCategory = tab.getAttribute("data-cat");
        renderCatalog();
      });
    });
    document.getElementById("btn-close-detail").addEventListener("click", closeSeedDetail);
    document.getElementById("seed-detail-modal").addEventListener("click", (e) => {
      if (e.target.id === "seed-detail-modal") closeSeedDetail();
    });
    document.getElementById("btn-detail-add").addEventListener("click", () => {
      if (state.detailSeed) {
        addItemsToCart([{ seed_id: state.detailSeed.id, quantity: 1 }]);
        showToast(t("added_to_cart_toast").replace("{item}", prefix500g(state.detailSeed)));
        closeSeedDetail();
      }
    });

    // Cart & Orders
    document.getElementById("btn-clear-cart").addEventListener("click", clearCart);
    document.getElementById("btn-add-more-seeds").addEventListener("click", () => openBuySeeds("all"));
    document.querySelectorAll("#screen-checkout [data-pay]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.paymentMethod = btn.getAttribute("data-pay");
        renderCheckout();
      });
    });
    document.getElementById("btn-confirm-order").addEventListener("click", confirmOrder);
    document.getElementById("btn-order-home").addEventListener("click", () => navigateTo("screen-home", false));
    document.getElementById("btn-cancel-latest-order").addEventListener("click", () => {
      if (state.lastOrder) openOrdersScreen(null).then(() => openOrderActionModal(state.lastOrder, "cancel"));
      else openOrdersScreen("cancel");
    });
    document.getElementById("btn-close-order-action").addEventListener("click", closeOrderActionModal);
    document.getElementById("btn-submit-order-action").addEventListener("click", submitOrderAction);

    // Sell Crops
    document.querySelectorAll(".weight-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        state.sellWeightKg = Number(pill.getAttribute("data-weight"));
        renderSellCrops();
      });
    });
    document.getElementById("sell-weight-input").addEventListener("input", (e) => {
      const val = Number(e.target.value);
      state.sellWeightKg = val > 0 ? val : 1;
      updateSellPayoutDisplay();
    });
    document.querySelectorAll("[data-grade]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.sellGrade = btn.getAttribute("data-grade");
        renderSellCrops();
      });
    });
    document.querySelectorAll("[data-payout]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-payout]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.sellPayoutMethod = btn.getAttribute("data-payout");
      });
    });
    document.getElementById("btn-confirm-sale").addEventListener("click", confirmCropSale);
    document.getElementById("btn-sale-home").addEventListener("click", () => navigateTo("screen-home", false));

    // Voice Assistant
    document.getElementById("btn-open-voice").addEventListener("click", openVoiceModal);
    document.getElementById("btn-close-voice").addEventListener("click", closeVoiceModal);
    document.getElementById("voice-modal").addEventListener("click", (e) => {
      if (e.target.id === "voice-modal") closeVoiceModal();
    });
    document.getElementById("btn-voice-mic").addEventListener("click", toggleMicListening);
    document.getElementById("btn-voice-done").addEventListener("click", () => stopListening(true));
    document.getElementById("btn-voice-switch-boost").addEventListener("click", () => {
      setVoiceModeSetting("boost");
      startListeningFlow();
    });
    document.querySelectorAll("#voice-lang-pills .vset-pill").forEach((pill) => {
      pill.addEventListener("click", () => setVoiceLanguage(pill.getAttribute("data-vlang")));
    });
    document.querySelectorAll("#voice-mode-pills .vset-pill").forEach((pill) => {
      pill.addEventListener("click", () => setVoiceModeSetting(pill.getAttribute("data-vmode")));
    });
    document.getElementById("voice-text-input").addEventListener("input", (e) => {
      state.latestTranscript = e.target.value;
      if (state.silenceTimer) {
        clearTimeout(state.silenceTimer);
        state.silenceTimer = null;
      }
    });
    document.getElementById("btn-toggle-tts").addEventListener("click", () => {
      state.ttsEnabled = !state.ttsEnabled;
      updateTtsButton();
    });
    document.getElementById("voice-text-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const typed = (document.getElementById("voice-text-input").value || "").trim();
      if (state.isListening) {
        if (typed) {
          stopListening(false);
          handleVoiceUtterance(typed);
        } else {
          stopListening(true);
        }
      } else {
        handleVoiceUtterance(typed);
      }
    });
  }

  async function init() {
    setupPWA();
    bindEvents();

    try {
      const savedLoc = safeGetStorage("beejsutra_last_loc", "");
      if (savedLoc) state.locationState = JSON.parse(savedLoc);
    } catch (_) {}

    try {
      const [meRes, seedsRes] = await Promise.all([
        apiGet("/api/auth/me"),
        apiGet("/api/seeds"),
      ]);
      state.seeds = seedsRes.seeds || [];
      restoreCartFromStorage();

      if (meRes.authenticated && meRes.farmer) {
        state.farmer = meRes.farmer;
        navigateTo("screen-home", false);
        checkInitialLocationFlow();
      } else {
        prefillRememberedFarmer();
        showAuthStep("details");
        navigateTo("screen-auth", false);
      }
    } catch (err) {
      showToast("Unable to connect to BeejSutra Mobile server.");
      prefillRememberedFarmer();
      showAuthStep("details");
      navigateTo("screen-auth", false);
    }

    applyTranslations();
    setTimeout(() => {
      const splash = document.getElementById("splash-overlay");
      if (splash) splash.classList.add("hidden");
    }, 550);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
