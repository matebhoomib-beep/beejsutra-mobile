"""Multilingual voice command interpreter for BeejSutra Mobile PWA (weather, recommendations, buy, sell, orders)."""

import re
from typing import Dict, List, Optional, Tuple

from .seed_catalog import get_all_seeds

SEED_KEYWORDS: Dict[str, List[str]] = {
    "tomato": ["hybrid tomato", "tomatoes", "tomato", "tometo", "tamatar", "tameta", "टमाटर", "टामाटर", "ટામેટા", "ટામેટું"],
    "potato": ["deshi potato", "potatoes", "potato", "kufri", "aloo", "alu", "batata", "bataka", "आलू", "બટાકા", "બટાટા"],
    "onion": ["nashik red onion", "red onion", "onions", "onion", "pyaj", "pyaz", "pyaaz", "kanda", "dungli", "dungri", "प्याज", "कांदा", "ડુંગળી"],
    "okra": ["green okra", "okra", "lady finger", "ladyfinger", "ladies finger", "bhindi", "bhinda", "bhindo", "bindi", "bhendi", "भिंडी", "ભીંડા"],
    "brinjal": ["purple brinjal", "brinjal", "brinjals", "eggplant", "aubergine", "baingan", "baigan", "ringan", "बैंगन", "રીંગણ"],
    "chili": ["guntur hot chili", "green chili", "green chilli", "hot chili", "chilli", "chilies", "chili", "mirch", "mirchi", "marcha", "मिर्च", "मिर्ची", "મરચાં"],
    "cauliflower": ["snowball cauliflower", "cauliflower", "phool gobhi", "gobhi", "gobi", "fulavar", "फूलगोभी", "गोभी", "ફૂલાવર"],
    "cucumber": ["green cucumber", "cucumber", "kheera", "khira", "kakdi", "खीरा", "ककड़ी", "કાકડી"],
    "spinach": ["deshi spinach", "spinach", "palak", "paalak", "पालक", "પાલક"],
    "watermelon": ["sugar baby watermelon", "watermelon", "water melon", "tarbooj", "tarbuj", "kalingad", "तरबूज", "તરબૂચ"],
    "muskmelon": ["honey muskmelon", "muskmelon", "musk melon", "kharbooja", "kharbuja", "teti", "sakkarteti", "खरबूजा", "ટેટી", "સક્કરટેટી"],
    "papaya": ["red lady papaya", "papaya", "papita", "papeeta", "papaiya", "पपीता", "પપૈયા"],
    "pomegranate": ["bhagwa pomegranate", "pomegranate", "anar", "anaar", "dadam", "अनार", "દાડમ"],
    "guava": ["allahabad safeda guava", "safeda guava", "guava", "amrood", "amrud", "jamfal", "अमरूद", "જામફળ"],
    "strawberry": ["sweet strawberry", "strawberry", "strawberries", "स्ट्रॉबेरी", "સ્ટ્રોબેરી"],
    "marigold": ["african marigold", "marigold", "genda phool", "genda", "galgota", "गेंदा", "ગલગોટા"],
    "rose": ["velvet red rose", "red rose", "velvet rose", "roses", "rose", "gulab", "gulaab", "गुलाब", "ગુલાબ"],
    "sunflower": ["giant sunflower", "sunflower", "surajmukhi", "suryamukhi", "सूरजमुखी", "સૂર્યમુખી"],
    "jasmine": ["white jasmine", "jasmine", "mogra", "mogro", "chameli", "मोगरा", "चमेली", "મોગરો", "ચમેલી"],
    "hibiscus": ["red hibiscus", "hibiscus", "gudhal", "jasood", "jasud", "गुड़हल", "જાસૂદ"],
    "chrysanthemum": ["golden chrysanthemum", "chrysanthemum", "shevanti", "sevanti", "guldaudi", "गुलदाउदी", "सेवंती", "સેવંતી"],
    "cotton": ["bt cotton", "gujarat gold", "cotton", "kapas", "kapaas", "कपास", "કપાસ"],
    "wheat": ["lokwan wheat", "lokwan", "wheat", "gehun", "gehu", "ghau", "गेहूं", "ઘઉં"],
    "groundnut": ["groundnut", "ground nut", "peanut", "peanuts", "moongfali", "magfali", "singdana", "मूंगफली", "મગફળી"],
    "mustard": ["pusa bold mustard", "mustard", "sarson", "sarso", "rai", "सरसों", "રાઈ"],
    "pigeonpea": ["pigeon pea", "pigeonpea", "tur dal", "tuar dal", "toor dal", "tur", "tuar", "tuver", "arhar", "अरहर", "तुअर", "તુવેર"],
}

NUMBER_WORDS = {
    "one": 1, "ek": 1, "एक": 1, "એક": 1,
    "two": 2, "do": 2, "दो": 2, "બે": 2,
    "three": 3, "teen": 3, "तीन": 3, "ત્રણ": 3,
    "four": 4, "char": 4, "चार": 4, "ચાર": 4,
    "five": 5, "paanch": 5, "panch": 5, "पांच": 5, "પાંચ": 5,
    "six": 6, "छह": 6, "છ": 6,
    "seven": 7, "सात": 7, "સાત": 7,
    "eight": 8, "आठ": 8, "આઠ": 8,
    "nine": 9, "नौ": 9, "નવ": 9,
    "ten": 10, "das": 10, "दस": 10, "દસ": 10,
    "twenty": 20, "बीस": 20, "વીસ": 20,
    "twenty five": 25, "twenty-five": 25,
    "fifty": 50, "पचास": 50, "પચાસ": 50,
    "hundred": 100, "सौ": 100, "સો": 100,
    "two hundred": 200, "five hundred": 500,
}


def _strip_pack_units(text: str) -> str:
    return re.sub(r"\b500\s*(?:g|gm|gms|gram|grams|ग्राम|ગ્રામ)\b", " ", text, flags=re.IGNORECASE)


def _normalize_homophones(text_lower: str) -> str:
    out = re.sub(r"\bto card\b", "to cart", text_lower)
    out = re.sub(r"\binto card\b", "into cart", out)
    out = re.sub(r"\bmy card\b", "my cart", out)
    out = re.sub(r"\bclear card\b", "clear cart", out)
    out = re.sub(r"\bopen card\b", "open cart", out)
    return out


def _extract_last_number(text: str) -> Optional[int]:
    cleaned = _strip_pack_units(text)
    candidates: List[Tuple[int, int]] = []
    for m in re.finditer(r"\b(\d+)\b", cleaned):
        val = int(m.group(1))
        if 1 <= val <= 5000:
            candidates.append((m.start(), val))
    for word, val in sorted(NUMBER_WORDS.items(), key=lambda item: -len(item[0])):
        for m in re.finditer(rf"(?<!\w){re.escape(word)}(?!\w)", cleaned):
            candidates.append((m.start(), val))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[-1][1]


def _extract_first_number(text: str) -> Optional[int]:
    cleaned = _strip_pack_units(text)
    candidates: List[Tuple[int, int]] = []
    for m in re.finditer(r"\b(\d+)\b", cleaned):
        val = int(m.group(1))
        if 1 <= val <= 5000:
            candidates.append((m.start(), val))
    for word, val in sorted(NUMBER_WORDS.items(), key=lambda item: -len(item[0])):
        for m in re.finditer(rf"(?<!\w){re.escape(word)}(?!\w)", cleaned):
            candidates.append((m.start(), val))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def _find_seed_mentions(text_lower: str) -> List[Tuple[int, int, str]]:
    patterns: List[Tuple[str, str]] = []
    for seed_id, kws in SEED_KEYWORDS.items():
        for kw in kws:
            patterns.append((kw.lower(), seed_id))
    patterns.sort(key=lambda pair: -len(pair[0]))

    spans: List[Tuple[int, int, str]] = []
    for kw, seed_id in patterns:
        regex = rf"\b{re.escape(kw)}\b" if kw.isascii() else re.escape(kw)
        for m in re.finditer(regex, text_lower):
            start, end = m.span()
            if any(not (end <= s or start >= e) for s, e, _ in spans):
                continue
            spans.append((start, end, seed_id))
    spans.sort(key=lambda item: item[0])
    return spans


def _extract_all_seed_items(text_lower: str) -> List[Dict]:
    mentions = _find_seed_mentions(text_lower)
    if not mentions:
        return []
    merged: Dict[str, int] = {}
    order: List[str] = []
    for idx, (start, end, seed_id) in enumerate(mentions):
        prev_end = mentions[idx - 1][1] if idx > 0 else 0
        next_start = mentions[idx + 1][0] if idx + 1 < len(mentions) else len(text_lower)
        left_parts = re.split(r"(?:,|\band\b|\bthen\b|\balso\b|\bwith\b|\bplus\b|और|અને)", text_lower[prev_end:start])
        near_left = left_parts[-1] if left_parts else text_lower[prev_end:start]
        qty = _extract_last_number(near_left)
        if qty is None:
            right_parts = re.split(r"(?:,|\band\b|\bthen\b|\balso\b|\bwith\b|\bplus\b|और|અને|\.|!|\?)", text_lower[end:next_start])
            qty = _extract_first_number(right_parts[0] if right_parts else text_lower[end:next_start])
        final_qty = max(1, min(100, qty if qty is not None else 1))
        if seed_id not in merged:
            merged[seed_id] = final_qty
            order.append(seed_id)
        else:
            merged[seed_id] += final_qty
    return [{"seed_id": sid, "quantity": merged[sid]} for sid in order]


def _detect_requested_language(text_lower: str) -> Optional[str]:
    switch_cues = ["switch", "change", "language", "speak in", "in ", "बदल", "भाषा", "में", "બદલ", "ભાષા", "માં"]
    has_cue = any(cue in text_lower for cue in switch_cues)
    if any(w in text_lower for w in ["hindi", "हिंदी", "हिन्दी", "હિન્દી"]) and (has_cue or len(text_lower.split()) <= 3):
        return "hi"
    if any(w in text_lower for w in ["gujarati", "ગુજરાતી", "गुजराती"]) and (has_cue or len(text_lower.split()) <= 3):
        return "gu"
    if any(w in text_lower for w in ["english", "अंग्रेजी", "અંગ્રેજી"]) and (has_cue or len(text_lower.split()) <= 3):
        return "en"
    return None


def _detect_category_filter(text_lower: str) -> Optional[str]:
    if any(w in text_lower for w in ["flower", "flowers", "फूल", "ફૂલ"]):
        return "flower"
    if any(w in text_lower for w in ["fruit", "fruits", "फल", "ફળ"]):
        return "fruit"
    if any(w in text_lower for w in ["vegetable", "vegetables", "सब्जी", "सब्जियां", "શાકભાજી"]):
        return "vegetable"
    if any(w in text_lower for w in ["field", "grain", "oilseed", "pulse", "फसल", "ખેતી", "અનાજ"]):
        return "field"
    return None


def interpret_voice_command(utterance: str, current_lang: str = "en") -> Dict:
    """Interpret multilingual farmer voice commands across all BeejSutra Mobile screens."""
    text = (utterance or "").strip()
    text_lower = _normalize_homophones(text.lower())
    lang = current_lang if current_lang in ("en", "hi", "gu") else "en"

    requested_lang = _detect_requested_language(text_lower)
    effective_lang = requested_lang or lang
    action: Dict = {"screen": "stay"}
    if any(w in text_lower for w in ["confirm", "proceed", "yes", "पक्का", "હા", "કન્ફર્મ"]):
        replies = {
            "en": "Confirming the current action.",
            "hi": "वर्तमान कार्य की पुष्टि कर रहे हैं।",
            "gu": "વર્તમાન ક્રિયા કન્ફર્મ કરી રહ્યા છીએ.",
        }
        action["confirm_contextual"] = True
        return {"intent": "confirm_contextual", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["cancel", "close", "nevermind", "stop", "रद्द", "बंद", "રદ", "બંધ"]):
        replies = {
            "en": "Cancelled and returning.",
            "hi": "रद्द कर दिया गया है।",
            "gu": "રદ કરી દીધું છે.",
        }
        action["cancel_contextual"] = True
        return {"intent": "cancel_contextual", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if requested_lang:
        action["language"] = requested_lang

    # 1. Weather / Location / Read-aloud / Location Recommendation commands
    read_aloud = any(w in text_lower for w in ["read", "speak aloud", "tell me", "what is", "पढ़", "सुना", "बताओ", "वांच", "કહો", "બતાવો"])
    weather_words = ["weather", "temperature", "rain", "rainfall", "humidity", "forecast", "wind", "मौसम", "तापमान", "बारिश", "હવામાન", "તાપમાન", "વરસાદ"]
    rec_words = ["recommend", "recommendation", "suitable", "gps", "सिफारिश", "सुझा", "उपयुक्त", "ભલામણ", "યોગ્ય"]

    if any(w in text_lower for w in ["change location", "manual location", "select location", "my location", "location", "स्थान बदल", "સ્થાન બદલ"]):
        if not any(w in text_lower for w in rec_words):
            replies = {
                "en": "Opening location selection so you can use GPS or search your village/district.",
                "hi": "स्थान चयन खोल रहे हैं ताकि आप GPS या अपना गाँव चुन सकें।",
                "gu": "સ્થાન પસંદગી ખોલી રહ્યા છીએ જેથી તમે GPS અથવા તમારું ગામ પસંદ કરી શકો.",
            }
            action["screen"] = "location"
            return {"intent": "change_location", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in weather_words) and not any(w in text_lower for w in ["buy", "sell", "cart", "order"]):
        replies = {
            "en": "Opening your location weather report and reading the live forecast aloud.",
            "hi": "आपके स्थान का मौसम रिपोर्ट खोल रहे हैं और जानकारी पढ़कर सुना रहे हैं।",
            "gu": "તમારા વિસ્તારનું હવામાન રિપોર્ટ ખોલીને માહિતી વાંચી રહ્યા છીએ.",
        }
        action.update({"screen": "recommend", "read_weather": True})
        return {"intent": "weather_info", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in rec_words):
        replies = {
            "en": "Opening location-based seed recommendations tailored to your local weather.",
            "hi": "आपके क्षेत्र के मौसम के अनुसार बीज सुझाव खोल रहे हैं।",
            "gu": "તમારા સ્થાનના હવામાન મુજબ બિયારણ ભલામણો ખોલી રહ્યા છીએ.",
        }
        action.update({"screen": "recommend", "read_recommendations": read_aloud})
        return {"intent": "recommend_seeds", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if read_aloud and not _find_seed_mentions(text_lower):
        replies = {
            "en": "Reading the current screen information aloud.",
            "hi": "इस स्क्रीन की जानकारी पढ़कर सुना रहे हैं।",
            "gu": "આ સ્ક્રીનની માહિતી વાંચી રહ્યા છીએ.",
        }
        action["read_aloud"] = True
        return {"intent": "read_aloud", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    # 2. Order Cancel / Return / Cart Management / Payment Method
    if any(w in text_lower for w in ["pay by cash", "pay with cash", "cash payment", "cash on", "by cash", "in cash", "select cash", "use cash", "cash option", "नकद", "रोकड़", "રોકડ"]):
        extra_items = _extract_all_seed_items(text_lower)
        replies = {
            "en": "Selected Cash payment option for your order." if not extra_items else "Added seeds to cart with Cash payment selected.",
            "hi": "ऑर्डर के लिए नकद भुगतान विकल्प चुना गया है।" if not extra_items else "बीज कार्ट में जोड़ दिए गए हैं और नकद भुगतान चुना गया है।",
            "gu": "ઓર્ડર માટે રોકડ ચુકવણી વિકલ્પ પસંદ કર્યો છે." if not extra_items else "બિયારણ કાર્ટમાં ઉમેર્યા છે અને રોકડ ચુકવણી પસંદ કરી છે.",
        }
        action.update({"screen": "checkout", "payment_method": "Cash"})
        if extra_items:
            action["items"] = extra_items
        return {"intent": "set_payment_cash", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["qr code", "qr payment", "select qr", "use qr", "qr option", "qr", "upi", "scan and pay", "क्यूआर", "ક્યૂઆર"]):
        extra_items = _extract_all_seed_items(text_lower)
        replies = {
            "en": "Selected QR Code (UPI) payment option and opened your checkout QR." if not extra_items else "Added seeds to cart and opened QR Code payment.",
            "hi": "QR कोड (UPI) भुगतान चुना गया है और चेकआउट QR खोला जा रहा है।" if not extra_items else "बीज कार्ट में जोड़ दिए गए हैं और QR कोड भुगतान खोला गया है।",
            "gu": "QR કોડ (UPI) ચુકવણી પસંદ કરી છે અને ચેકઆઉટ QR ખોલી રહ્યા છીએ." if not extra_items else "બિયારણ કાર્ટમાં ઉમેર્યા છે અને QR કોડ ચુકવણી ખોલી છે.",
        }
        action.update({"screen": "checkout", "payment_method": "QR Code"})
        if extra_items:
            action["items"] = extra_items
        return {"intent": "set_payment_qr", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["cancel order", "cancel my order", "mistake", "ऑर्डर रद्द", "गलती से", "ઓર્ડર રદ", "ભૂલથી"]):
        replies = {
            "en": "Opening My Orders so you can cancel the mistaken order.",
            "hi": "गलती से हुआ ऑर्डर रद्द करने के लिए आपके ऑर्डर खोल रहे हैं।",
            "gu": "ભૂલથી થયેલો ઓર્ડર રદ કરવા માટે તમારા ઓર્ડર ખોલી રહ્યા છીએ.",
        }
        action.update({"screen": "orders", "order_action": "cancel"})
        return {"intent": "cancel_order", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["return order", "return my order", "defective", "damaged", "वापस", "खराब", "ખરાબ", "પરત"]):
        replies = {
            "en": "Opening My Orders to return a defective seed packet.",
            "hi": "खराब पैकेट वापस करने के लिए आपके ऑर्डर खोल रहे हैं।",
            "gu": "ખરાબ પેકેટ પરત કરવા માટે તમારા ઓર્ડર ખોલી રહ્યા છીએ.",
        }
        action.update({"screen": "orders", "order_action": "return"})
        return {"intent": "return_order", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["my orders", "show orders", "view orders", "मेरे ऑर्डर", "મારા ઓર્ડર"]):
        replies = {
            "en": "Opening your order history.",
            "hi": "आपके ऑर्डर की सूची खोल रहे हैं।",
            "gu": "તમારા ઓર્ડરની યાદી ખોલી રહ્યા છીએ.",
        }
        action["screen"] = "orders"
        return {"intent": "view_orders", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["clear cart", "empty cart", "कार्ट खाली", "કાર્ટ ખાલી"]):
        replies = {
            "en": "Cleared your seed cart.",
            "hi": "आपकी कार्ट खाली कर दी गई है।",
            "gu": "તમારી કાર્ટ ખાલી કરી દીધી છે.",
        }
        action["clear_cart"] = True
        return {"intent": "clear_cart", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["confirm order", "place order", "complete order", "ऑर्डर पक्का", "ઓર્ડર કન્ફર્મ"]):
        extra_items = _extract_all_seed_items(text_lower)
        replies = {
            "en": "Confirming your seed order now.",
            "hi": "आपका बीज ऑर्डर पक्का किया जा रहा है।",
            "gu": "તમારો બિયારણ ઓર્ડર કન્ફર્મ કરવામાં આવી રહ્યો છે.",
        }
        action.update({"screen": "checkout", "confirm_order": True})
        if extra_items:
            action["items"] = extra_items
        return {"intent": "confirm_order", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["confirm sale", "complete sale", "बिक्री पक्की", "વેચાણ કન્ફર્મ"]):
        replies = {
            "en": "Confirming your harvest sale now.",
            "hi": "आपकी फसल बिक्री पक्की की जा रही है।",
            "gu": "તમારું પાક વેચાણ કન્ફર્મ કરવામાં આવી રહ્યું છે.",
        }
        action.update({"screen": "sell_crops", "confirm_sale": True})
        return {"intent": "confirm_sale", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["open cart", "view cart", "show cart", "my cart", "checkout", "कार्ट", "કાર્ટ"]):
        replies = {
            "en": "Opening your seed cart.",
            "hi": "आपकी बीज कार्ट खोल रहे हैं।",
            "gu": "તમારી બિયારણ કાર્ટ ખોલી રહ્યા છીએ.",
        }
        action["screen"] = "checkout"
        return {"intent": "open_cart", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    # 3. Navigation: Home / Back
    if any(w in text_lower for w in ["home", "main screen", "dashboard", "मुख्य", "હોમ"]):
        replies = {
            "en": "Opening the BeejSutra home screen.",
            "hi": "बीजसूत्र होम स्क्रीन खोल रहे हैं।",
            "gu": "બીજસૂત્ર હોમ સ્ક્રીન ખોલી રહ્યા છીએ.",
        }
        action["screen"] = "home"
        return {"intent": "go_home", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["go back", "previous", "back", "पीछे", "પાછા"]):
        replies = {
            "en": "Going back.",
            "hi": "पीछे जा रहे हैं।",
            "gu": "પાછા જઈ રહ્યા છીએ.",
        }
        action["screen"] = "back"
        return {"intent": "go_back", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    # 4. View Seed Details ("details for tomato" / "tell me about bhindi")
    if any(w in text_lower for w in ["detail", "details", "about", "price of", "info", "जानकारी", "भाव", "વિગત"]):
        mentions = _find_seed_mentions(text_lower)
        if mentions:
            seed_id = mentions[0][2]
            seed_obj = next((s for s in get_all_seeds() if s["id"] == seed_id), None)
            if seed_obj:
                s_name = seed_obj["names"][effective_lang]
                cond = seed_obj["weather_profile"]["conditions"][effective_lang]
                replies = {
                    "en": f"500g — {s_name} costs ₹{seed_obj['price']} (Save ₹{seed_obj['market_organic_price'] - seed_obj['price']}). Ideal weather: {cond}. {seed_obj['stock_qty']} packs available.",
                    "hi": f"500g — {s_name} की कीमत ₹{seed_obj['price']} है (₹{seed_obj['market_organic_price'] - seed_obj['price']} बचत)। उपयुक्त मौसम: {cond}।",
                    "gu": f"500g — {s_name} ની કિંમત ₹{seed_obj['price']} છે (₹{seed_obj['market_organic_price'] - seed_obj['price']} બચત). યોગ્ય હવામાન: {cond}.",
                }
                action.update({"screen": "seed_detail", "seed_id": seed_id})
                return {"intent": "seed_detail", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    # 5. Sell Crops
    sell_words = ["sell", "harvest", "crop", "crops", "kg", "kilo", "बेच", "फसल", "किलो", "વેચ", "પાક", "કિલો"]
    if any(w in text_lower for w in sell_words):
        mentions = _find_seed_mentions(text_lower)
        crop_id = mentions[0][2] if mentions else "potato"
        weight = _extract_first_number(text_lower) or 50
        grade = "B" if any(g in text_lower for g in ["grade b", "standard grade"]) else "A"
        crop_obj = next((s for s in get_all_seeds() if s["id"] == crop_id), None)
        crop_label = crop_obj["names"][effective_lang] if crop_obj else crop_id
        replies = {
            "en": f"Opening Sell Crops for {weight} kg of {crop_label} at ₹{crop_obj['harvest_rate_per_kg']}/kg.",
            "hi": f"{weight} किलो {crop_label} (₹{crop_obj['harvest_rate_per_kg']}/किलो) बेचने के लिए स्क्रीन खोल रहे हैं।",
            "gu": f"{weight} કિલો {crop_label} (₹{crop_obj['harvest_rate_per_kg']}/કિલો) વેચવા માટે સ્ક્રીન ખોલી રહ્યા છીએ.",
        }
        action.update({"screen": "sell_crops", "crop_id": crop_id, "weight_kg": weight, "quality_grade": grade})
        return {"intent": "sell_crops", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    # 6. Multi-item Buy / Add to Cart / Browse Catalog
    items = _extract_all_seed_items(text_lower)
    if items:
        seed_map = {s["id"]: s for s in get_all_seeds()}
        summary = ", ".join(f"{it['quantity']} x 500g {seed_map[it['seed_id']]['names'][effective_lang]}" for it in items if it["seed_id"] in seed_map)
        replies = {
            "en": f"Added {summary} to your cart.",
            "hi": f"आपकी कार्ट में {summary} जोड़ दिए गए हैं।",
            "gu": f"તમારી કાર્ટમાં {summary} ઉમેર્યા છે.",
        }
        action.update({"screen": "checkout", "items": items, "append": True})
        return {"intent": "add_to_cart", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["buy", "seed", "seeds", "catalog", "flower", "fruit", "vegetable", "बीज", "खरीद", "બિયારણ", "ખરીદ"]):
        category = _detect_category_filter(text_lower) or "all"
        replies = {
            "en": "Opening Buy Seeds catalog with affordable 500g packs.",
            "hi": "सस्ते 500g बीज पैकेटों की सूची खोल रहे हैं।",
            "gu": "સસ્તા 500g બિયારણ પેકેટોની યાદી ખોલી રહ્યા છીએ.",
        }
        action.update({"screen": "buy_seeds", "category": category})
        return {"intent": "buy_seeds", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["confirm", "proceed", "yes", "पक्का", "હા", "કન્ફર્મ"]):
        replies = {
            "en": "Confirming the current action.",
            "hi": "वर्तमान कार्य की पुष्टि कर रहे हैं।",
            "gu": "વર્તમાન ક્રિયા કન્ફર્મ કરી રહ્યા છીએ.",
        }
        action["confirm_contextual"] = True
        return {"intent": "confirm_contextual", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if any(w in text_lower for w in ["cancel", "close", "nevermind", "stop", "रद्द", "बंद", "રદ", "બંધ"]):
        replies = {
            "en": "Cancelled and returning.",
            "hi": "रद्द कर दिया गया है।",
            "gu": "રદ કરી દીધું છે.",
        }
        action["cancel_contextual"] = True
        return {"intent": "cancel_contextual", "language": effective_lang, "action": action, "reply": replies[effective_lang]}

    if requested_lang:
        lang_replies = {
            "en": "Language switched to English.",
            "hi": "भाषा हिंदी में बदल दी गई है।",
            "gu": "ભાષા ગુજરાતીમાં બદલાઈ ગઈ છે.",
        }
        return {"intent": "set_language", "language": requested_lang, "action": action, "reply": lang_replies[requested_lang]}

    fallback = {
        "en": "Try saying: 'What is the weather?', 'Recommend seeds for my location', 'Add 2 bhindi and 3 tomato to cart', or 'Sell 100 kg potato'.",
        "hi": "कहें: 'मौसम कैसा है?', 'मेरे स्थान के लिए बीज सुझाएं', '2 भिंडी और 3 टमाटर कार्ट में जोड़ें', या '100 किलो आलू बेचें'।",
        "gu": "બોલો: 'હવામાન કેવું છે?', 'મારા સ્થાન માટે બિયારણ બતાવો', '2 ભીંડા અને 3 ટામેટા કાર્ટમાં ઉમેરો', અથવા '100 કિલો બટાકા વેચો'.",
    }
    return {"intent": "unknown", "language": effective_lang, "action": action, "reply": fallback[effective_lang]}
