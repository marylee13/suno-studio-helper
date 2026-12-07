"""
Интеграция ЮKassa для Streamlit (перенос с Telegram-бота).
"""

from __future__ import annotations

import base64
import os
import uuid
from typing import Any

import requests
import streamlit as st

YOKASSA_BASE = "https://api.yookassa.ru/v3"


def _get_credentials() -> tuple[str, str] | None:
    """Читаем credentials из Streamlit secrets или env."""
    shop_id = None
    secret_key = None

    try:
        shop_id = st.secrets.get("YOKASSA_SHOP_ID") or st.secrets.get("yookassa", {}).get("shop_id")
        secret_key = st.secrets.get("YOKASSA_SECRET_KEY") or st.secrets.get("yookassa", {}).get("secret_key")
    except Exception:
        pass

    if not shop_id:
        shop_id = os.getenv("YOKASSA_SHOP_ID")
    if not secret_key:
        secret_key = os.getenv("YOKASSA_SECRET_KEY")

    if shop_id and secret_key:
        return str(shop_id).strip(), str(secret_key).strip()
    return None


def is_yookassa_configured() -> bool:
    return _get_credentials() is not None


def create_subscription_payment(
    amount: float = 199.0,
    description: str = "Подписка Suno Studio Helper — 1 месяц",
    return_url: str = "https://share.streamlit.io",
    metadata: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Создаёт платёж в ЮKassa и возвращает confirmation_url.
    """
    creds = _get_credentials()
    if not creds:
        return {"ok": False, "error": "not_configured", "message": "ЮKassa не настроена (нет shop_id / secret_key)"}

    shop_id, secret_key = creds
    idempotence_key = str(uuid.uuid4())

    body = {
        "amount": {"value": f"{amount:.2f}", "currency": "RUB"},
        "confirmation": {"type": "redirect", "return_url": return_url},
        "capture": True,
        "description": description,
        "metadata": metadata or {},
    }

    auth = base64.b64encode(f"{shop_id}:{secret_key}".encode()).decode()

    try:
        resp = requests.post(
            f"{YOKASSA_BASE}/payments",
            json=body,
            headers={
                "Content-Type": "application/json",
                "Idempotence-Key": idempotence_key,
                "Authorization": f"Basic {auth}",
            },
            timeout=20,
        )
        data = resp.json()
        if not resp.ok:
            return {"ok": False, "error": "http_error", "status": resp.status_code, "body": data}

        confirmation_url = (data.get("confirmation") or {}).get("confirmation_url")
        return {
            "ok": True,
            "payment_id": data.get("id"),
            "status": data.get("status"),
            "confirmation_url": confirmation_url,
            "raw": data,
        }
    except Exception as e:
        return {"ok": False, "error": "network", "message": str(e)}


def get_payment_status(payment_id: str) -> dict[str, Any] | None:
    creds = _get_credentials()
    if not creds:
        return None
    shop_id, secret_key = creds
    auth = base64.b64encode(f"{shop_id}:{secret_key}".encode()).decode()

    try:
        resp = requests.get(
            f"{YOKASSA_BASE}/payments/{payment_id}",
            headers={"Authorization": f"Basic {auth}"},
            timeout=15,
        )
        if resp.ok:
            return resp.json()
    except Exception:
        pass
    return None
