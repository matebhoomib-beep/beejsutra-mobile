"""SQLite persistence layer for BeejSutra Mobile PWA."""

import contextlib
import json
import secrets
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional


class MobileDatabase:
    """Persistent SQLite storage for verified farmers, sessions, weather cache, orders, and sales."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextlib.contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS farmers (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    mobile TEXT UNIQUE NOT NULL,
                    phone_e164 TEXT NOT NULL DEFAULT '',
                    firebase_uid TEXT NOT NULL DEFAULT '',
                    village TEXT NOT NULL DEFAULT '',
                    preferred_lang TEXT NOT NULL DEFAULT 'en',
                    created_at TEXT NOT NULL,
                    last_login_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    farmer_id TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS otp_challenges (
                    id TEXT PRIMARY KEY,
                    phone_e164 TEXT NOT NULL,
                    mobile_10 TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    otp_salt TEXT NOT NULL,
                    otp_hash TEXT NOT NULL,
                    attempts_left INTEGER NOT NULL DEFAULT 5,
                    expires_at TEXT NOT NULL,
                    used_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS weather_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    farmer_id TEXT,
                    location_name TEXT NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    weather_json TEXT NOT NULL,
                    fetched_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS seed_orders (
                    id TEXT PRIMARY KEY,
                    farmer_id TEXT,
                    farmer_name TEXT NOT NULL,
                    seed_id TEXT NOT NULL,
                    seed_name TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    unit_price INTEGER NOT NULL,
                    total_amount INTEGER NOT NULL,
                    items_json TEXT NOT NULL DEFAULT '[]',
                    payment_method TEXT NOT NULL,
                    status TEXT NOT NULL,
                    action_reason TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS crop_sales (
                    id TEXT PRIMARY KEY,
                    farmer_id TEXT,
                    farmer_name TEXT NOT NULL,
                    crop_id TEXT NOT NULL,
                    crop_name TEXT NOT NULL,
                    weight_kg REAL NOT NULL,
                    quality_grade TEXT NOT NULL,
                    rate_per_kg REAL NOT NULL,
                    total_payout REAL NOT NULL,
                    payout_method TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def upsert_verified_farmer(
        self,
        name: str,
        mobile_10: str,
        phone_e164: str,
        firebase_uid: str,
        village: str = "",
        preferred_lang: str = "en",
    ) -> Dict:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Farmer name is required.")

        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM farmers WHERE mobile = ? OR (firebase_uid != '' AND firebase_uid = ?)",
                (mobile_10, firebase_uid),
            ).fetchone()

            if row:
                new_village = (village or "").strip() or row["village"]
                conn.execute(
                    """
                    UPDATE farmers
                    SET name = ?, phone_e164 = ?, firebase_uid = ?, village = ?, preferred_lang = ?, last_login_at = ?
                    WHERE id = ?
                    """,
                    (clean_name, phone_e164, firebase_uid, new_village, preferred_lang, now, row["id"]),
                )
                updated = conn.execute(
                    "SELECT id, name, mobile, phone_e164, village, preferred_lang FROM farmers WHERE id = ?",
                    (row["id"],),
                ).fetchone()
                return dict(updated)

            count = conn.execute("SELECT COUNT(*) FROM farmers").fetchone()[0]
            new_id = f"FRM-{101 + count}"
            conn.execute(
                """
                INSERT INTO farmers (id, name, mobile, phone_e164, firebase_uid, village, preferred_lang, created_at, last_login_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id,
                    clean_name,
                    mobile_10,
                    phone_e164,
                    firebase_uid,
                    (village or "").strip() or "Registered Mobile User",
                    preferred_lang,
                    now,
                    now,
                ),
            )
            return {
                "id": new_id,
                "name": clean_name,
                "mobile": mobile_10,
                "phone_e164": phone_e164,
                "village": (village or "").strip() or "Registered Mobile User",
                "preferred_lang": preferred_lang,
            }

    def create_session(self, farmer_id: str, days_valid: int = 30) -> str:
        token = secrets.token_urlsafe(32)
        now = datetime.now()
        expires = (now + timedelta(days=days_valid)).isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (token, farmer_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
                (token, farmer_id, expires, now.isoformat(timespec="seconds")),
            )
        return token

    def get_farmer_by_session(self, token: str) -> Optional[Dict]:
        if not token:
            return None
        now_iso = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT f.id, f.name, f.mobile, f.phone_e164, f.village, f.preferred_lang, s.expires_at
                FROM sessions s
                JOIN farmers f ON f.id = s.farmer_id
                WHERE s.token = ?
                """,
                (token,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] < now_iso:
                conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                return None
            return {
                "id": row["id"],
                "name": row["name"],
                "mobile": row["mobile"],
                "phone_e164": row["phone_e164"],
                "village": row["village"],
                "preferred_lang": row["preferred_lang"],
            }

    def delete_session(self, token: str) -> None:
        if not token:
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))

    def get_otp_rate_info(self, phone_e164: str, window_cutoff_iso: str) -> Dict:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt, MAX(created_at) AS latest
                FROM otp_challenges
                WHERE phone_e164 = ? AND created_at >= ?
                """,
                (phone_e164, window_cutoff_iso),
            ).fetchone()
            return {
                "count_in_window": int(row["cnt"]) if row else 0,
                "latest_created_at": row["latest"] if row else None,
            }

    def create_otp_challenge(
        self,
        challenge_id: str,
        phone_e164: str,
        mobile_10: str,
        provider: str,
        otp_salt: str,
        otp_hash: str,
        expires_at: str,
        max_attempts: int = 5,
    ) -> None:
        now_iso = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            # Invalidate prior unused challenges for this phone so only the latest OTP is valid
            conn.execute(
                "UPDATE otp_challenges SET used_at = ? WHERE phone_e164 = ? AND used_at = ''",
                (now_iso, phone_e164),
            )
            conn.execute(
                """
                INSERT INTO otp_challenges (
                    id, phone_e164, mobile_10, provider, otp_salt, otp_hash,
                    attempts_left, expires_at, used_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?)
                """,
                (challenge_id, phone_e164, mobile_10, provider, otp_salt, otp_hash, max_attempts, expires_at, now_iso),
            )

    def get_active_otp_challenge(self, phone_e164: str, challenge_id: str = "") -> Optional[Dict]:
        with self._connect() as conn:
            if challenge_id:
                row = conn.execute(
                    "SELECT * FROM otp_challenges WHERE id = ? AND phone_e164 = ? AND used_at = ''",
                    (challenge_id, phone_e164),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM otp_challenges WHERE phone_e164 = ? AND used_at = '' ORDER BY rowid DESC LIMIT 1",
                    (phone_e164,),
                ).fetchone()
            return dict(row) if row else None

    def decrement_otp_attempts(self, challenge_id: str) -> int:
        with self._connect() as conn:
            conn.execute(
                "UPDATE otp_challenges SET attempts_left = MAX(0, attempts_left - 1) WHERE id = ?",
                (challenge_id,),
            )
            row = conn.execute(
                "SELECT attempts_left FROM otp_challenges WHERE id = ?",
                (challenge_id,),
            ).fetchone()
            return int(row["attempts_left"]) if row else 0

    def mark_otp_challenge_used(self, challenge_id: str) -> None:
        now_iso = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                "UPDATE otp_challenges SET used_at = ? WHERE id = ?",
                (now_iso, challenge_id),
            )

    def save_weather_snapshot(self, farmer_id: Optional[str], weather_data: Dict) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO weather_snapshots (farmer_id, location_name, latitude, longitude, weather_json, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    farmer_id,
                    weather_data["location_name"],
                    float(weather_data["latitude"]),
                    float(weather_data["longitude"]),
                    json.dumps(weather_data, ensure_ascii=False),
                    weather_data["last_updated"],
                ),
            )

    def get_latest_weather_snapshot(self, farmer_id: Optional[str] = None) -> Optional[Dict]:
        with self._connect() as conn:
            if farmer_id:
                row = conn.execute(
                    "SELECT weather_json FROM weather_snapshots WHERE farmer_id = ? ORDER BY id DESC LIMIT 1",
                    (farmer_id,),
                ).fetchone()
                if row:
                    return json.loads(row["weather_json"])
            row = conn.execute(
                "SELECT weather_json FROM weather_snapshots ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return json.loads(row["weather_json"]) if row else None

    @staticmethod
    def _format_order_row(row: sqlite3.Row) -> Dict:
        data = dict(row)
        try:
            items = json.loads(data.get("items_json") or "[]")
        except (ValueError, TypeError):
            items = []
        return {
            "order_id": data["id"],
            "farmer_id": data.get("farmer_id"),
            "farmer_name": data["farmer_name"],
            "seed_id": data["seed_id"],
            "seed_name": data["seed_name"],
            "quantity": data["quantity"],
            "unit_price": data["unit_price"],
            "total_amount": data["total_amount"],
            "items": items,
            "payment_method": data["payment_method"],
            "status": data["status"],
            "action_reason": data.get("action_reason") or "",
            "updated_at": data.get("updated_at") or data["created_at"],
            "created_at": data["created_at"],
        }

    def create_seed_order(
        self,
        farmer_id: Optional[str],
        farmer_name: str,
        items: List[Dict],
        payment_method: str,
    ) -> Dict:
        total_qty = sum(int(it["quantity"]) for it in items)
        total_amount = sum(int(it["subtotal"]) for it in items)
        summary_seed_id = items[0]["seed_id"] if len(items) == 1 else "multiple"
        summary_seed_name = (
            items[0]["seed_name"]
            if len(items) == 1
            else ", ".join(f"{it['seed_name']} x{it['quantity']}" for it in items)
        )
        summary_unit_price = items[0]["unit_price"] if len(items) == 1 else total_amount

        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM seed_orders").fetchone()[0]
            order_id = f"BS-ORD-{1001 + count}"
            now = datetime.now().isoformat(timespec="seconds")
            conn.execute(
                """
                INSERT INTO seed_orders (
                    id, farmer_id, farmer_name, seed_id, seed_name,
                    quantity, unit_price, total_amount, items_json, payment_method,
                    status, action_reason, updated_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_id,
                    farmer_id,
                    farmer_name,
                    summary_seed_id,
                    summary_seed_name,
                    total_qty,
                    summary_unit_price,
                    total_amount,
                    json.dumps(items, ensure_ascii=False),
                    payment_method,
                    "confirmed",
                    "",
                    now,
                    now,
                ),
            )
            return {
                "order_id": order_id,
                "farmer_id": farmer_id,
                "farmer_name": farmer_name,
                "seed_id": summary_seed_id,
                "seed_name": summary_seed_name,
                "quantity": total_qty,
                "unit_price": summary_unit_price,
                "total_amount": total_amount,
                "items": items,
                "payment_method": payment_method,
                "status": "confirmed",
                "action_reason": "",
                "updated_at": now,
                "created_at": now,
            }

    def list_orders(self, farmer_id: Optional[str] = None, limit: int = 25) -> List[Dict]:
        with self._connect() as conn:
            if farmer_id:
                rows = conn.execute(
                    "SELECT * FROM seed_orders WHERE farmer_id = ? ORDER BY rowid DESC LIMIT ?",
                    (farmer_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM seed_orders ORDER BY rowid DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._format_order_row(r) for r in rows]

    def cancel_or_return_order(self, order_id: str, action_type: str, reason: str = "") -> Dict:
        clean_id = (order_id or "").strip()
        if not clean_id:
            raise ValueError("Order ID is required.")
        if action_type not in ("cancel", "return"):
            raise ValueError("Invalid order action.")

        with self._connect() as conn:
            row = conn.execute("SELECT * FROM seed_orders WHERE id = ?", (clean_id,)).fetchone()
            if not row:
                raise ValueError(f"Order '{clean_id}' not found.")

            current_status = row["status"]
            if current_status == "cancelled":
                raise ValueError("This order has already been cancelled.")
            if current_status == "returned":
                raise ValueError("A return has already been recorded for this order.")
            if current_status != "confirmed":
                raise ValueError(f"Cannot {action_type} order in status '{current_status}'.")

            new_status = "cancelled" if action_type == "cancel" else "returned"
            default_reason = (
                "Ordered mistakenly" if action_type == "cancel" else "Defective or damaged packet received"
            )
            final_reason = (reason or "").strip() or default_reason
            now = datetime.now().isoformat(timespec="seconds")

            conn.execute(
                "UPDATE seed_orders SET status = ?, action_reason = ?, updated_at = ? WHERE id = ?",
                (new_status, final_reason, now, clean_id),
            )
            updated = conn.execute("SELECT * FROM seed_orders WHERE id = ?", (clean_id,)).fetchone()
            formatted = self._format_order_row(updated)
            formatted["refund_amount"] = formatted["total_amount"]
            return formatted

    def create_crop_sale(
        self,
        farmer_id: Optional[str],
        farmer_name: str,
        crop_id: str,
        crop_name: str,
        weight_kg: float,
        quality_grade: str,
        rate_per_kg: float,
        payout_method: str,
    ) -> Dict:
        total_payout = round(weight_kg * rate_per_kg, 2)
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM crop_sales").fetchone()[0]
            sale_id = f"BS-SELL-{2001 + count}"
            now = datetime.now().isoformat(timespec="seconds")
            conn.execute(
                """
                INSERT INTO crop_sales (
                    id, farmer_id, farmer_name, crop_id, crop_name,
                    weight_kg, quality_grade, rate_per_kg, total_payout, payout_method, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sale_id,
                    farmer_id,
                    farmer_name,
                    crop_id,
                    crop_name,
                    weight_kg,
                    quality_grade,
                    rate_per_kg,
                    total_payout,
                    payout_method,
                    "scheduled",
                    now,
                ),
            )
            return {
                "sale_id": sale_id,
                "farmer_id": farmer_id,
                "farmer_name": farmer_name,
                "crop_id": crop_id,
                "crop_name": crop_name,
                "weight_kg": weight_kg,
                "quality_grade": quality_grade,
                "rate_per_kg": rate_per_kg,
                "total_payout": total_payout,
                "payout_method": payout_method,
                "status": "scheduled",
                "created_at": now,
            }

    def list_sales(self, farmer_id: Optional[str] = None, limit: int = 20) -> List[Dict]:
        with self._connect() as conn:
            if farmer_id:
                rows = conn.execute(
                    "SELECT * FROM crop_sales WHERE farmer_id = ? ORDER BY rowid DESC LIMIT ?",
                    (farmer_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM crop_sales ORDER BY rowid DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]
