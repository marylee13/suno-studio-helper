"""
Supabase storage for users, subscriptions, payments, weekly tracks and votes.
Audio files are stored in the private Supabase Storage bucket.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4

import streamlit as st
from supabase import Client, create_client

BUCKET = "weekly-tracks"


@st.cache_resource
def _get_client() -> Client:
    url = st.secrets.get("SUPABASE_URL")
    key = st.secrets.get("SUPABASE_KEY")
    if not url or not key:
        raise RuntimeError(
            "Не найдены SUPABASE_URL или SUPABASE_KEY в Streamlit Secrets."
        )
    return create_client(str(url).strip(), str(key).strip())


def _db():
    return _get_client()


def init_db() -> None:
    # Таблицы создаются один раз в Supabase SQL Editor.
    # Здесь проверяем подключение, чтобы ошибка была понятной при запуске.
    _db()


def get_or_create_user(email: str, display_name: str | None = None) -> dict[str, Any]:
    email = email.strip().lower()
    client = _db()
    result = client.table("users").select("*").eq("email", email).limit(1).execute()
    if result.data:
        return result.data[0]

    try:
        client.table("users").insert({
            "email": email,
            "display_name": display_name or email.split("@")[0],
        }).execute()
    except Exception:
        # Возможно, пользователь был создан параллельным запросом.
        pass

    result = client.table("users").select("*").eq("email", email).limit(1).execute()
    if not result.data:
        raise RuntimeError("Не удалось создать или получить пользователя в Supabase.")
    return result.data[0]


def is_premium(email: str) -> bool:
    user = get_or_create_user(email)
    if not user.get("is_premium"):
        return False
    ends = user.get("subscription_ends_at")
    if not ends:
        return True
    try:
        ends_dt = datetime.fromisoformat(ends.replace("Z", "+00:00"))
        return ends_dt > datetime.now(timezone.utc)
    except Exception:
        return False


def save_pending_payment(email: str, payment_id: str, amount: float = 199.0) -> None:
    _db().table("payments").upsert({
        "user_email": email.strip().lower(),
        "yookassa_payment_id": payment_id,
        "amount": amount,
        "status": "pending",
        "type": "subscription",
    }, on_conflict="yookassa_payment_id").execute()


def get_pending_payment(email: str) -> dict[str, Any] | None:
    result = (
        _db().table("payments")
        .select("*")
        .eq("user_email", email.strip().lower())
        .eq("status", "pending")
        .eq("type", "subscription")
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


def update_payment_status(payment_id: str, status: str) -> None:
    _db().table("payments").update({"status": status}).eq(
        "yookassa_payment_id", payment_id
    ).execute()


def activate_subscription(email: str, days: int = 30, payment_id: str | None = None) -> None:
    email = email.strip().lower()
    client = _db()

    if payment_id:
        existing_payment = (
            client.table("payments").select("*")
            .eq("yookassa_payment_id", payment_id)
            .eq("user_email", email)
            .limit(1).execute()
        )
        if existing_payment.data and existing_payment.data[0].get("status") == "succeeded":
            return

    user = get_or_create_user(email)
    now = datetime.now(timezone.utc)
    current_end = user.get("subscription_ends_at")
    start = now
    if current_end:
        try:
            parsed_end = datetime.fromisoformat(current_end.replace("Z", "+00:00"))
            if parsed_end > now:
                start = parsed_end
        except Exception:
            pass
    ends = start + timedelta(days=days)

    client.table("users").update({
        "is_premium": True,
        "subscription_ends_at": ends.isoformat(),
    }).eq("email", email).execute()

    if payment_id:
        client.table("payments").upsert({
            "user_email": email,
            "yookassa_payment_id": payment_id,
            "amount": 199.0,
            "status": "succeeded",
            "type": "subscription",
        }, on_conflict="yookassa_payment_id").execute()



def get_user_account(email: str) -> dict[str, Any] | None:
    result = _db().table("users").select(
        "email,display_name,is_premium,subscription_ends_at,created_at"
    ).eq("email", email.strip().lower()).limit(1).execute()
    return result.data[0] if result.data else None


def list_user_payments(email: str) -> list[dict[str, Any]]:
    result = (
        _db().table("payments")
        .select("yookassa_payment_id,amount,status,type,created_at")
        .eq("user_email", email.strip().lower())
        .order("created_at", desc=True)
        .limit(50)
        .execute()
    )
    return result.data or []


def get_current_week_key() -> str:
    return datetime.now(timezone.utc).strftime("%G-W%V")


def submit_track(
    email: str,
    display_name: str,
    title: str,
    file_name: str,
    file_data: bytes,
) -> int:
    email = email.strip().lower()
    client = _db()
    week_key = get_current_week_key()
    extension = PurePosixPath(file_name).suffix.lower() or ".mp3"
    object_path = f"{week_key}/{uuid4().hex}{extension}"
    content_type = "audio/wav" if extension == ".wav" else "audio/mpeg"

    # Сначала загружаем файл, затем сохраняем ссылку на него в таблице.
    client.storage.from_(BUCKET).upload(
        object_path,
        file_data,
        {"content-type": content_type, "upsert": "true"},
    )

    existing = (
        client.table("weekly_tracks").select("*")
        .eq("user_email", email).eq("week_key", week_key)
        .limit(1).execute()
    )
    if existing.data:
        old = existing.data[0]
        updated = client.table("weekly_tracks").update({
            "title": title,
            "file_name": file_name,
            "file_path": object_path,
            "display_name": display_name,
        }).eq("id", old["id"]).execute()
        old_path = old.get("file_path")
        if old_path and old_path != object_path:
            try:
                client.storage.from_(BUCKET).remove([old_path])
            except Exception:
                pass
        return int(old["id"])

    inserted = client.table("weekly_tracks").insert({
        "user_email": email,
        "display_name": display_name,
        "title": title,
        "week_key": week_key,
        "file_name": file_name,
        "file_path": object_path,
        "votes": 0,
    }).execute()
    if not inserted.data:
        raise RuntimeError("Файл загружен, но запись трека не удалось сохранить.")
    return int(inserted.data[0]["id"])


def download_track_file(object_path: str) -> bytes:
    return _db().storage.from_(BUCKET).download(object_path)


def list_tracks(week_key: str | None = None) -> list[dict]:
    week_key = week_key or get_current_week_key()
    result = (
        _db().table("weekly_tracks").select("*")
        .eq("week_key", week_key)
        .order("votes", desc=True)
        .order("created_at")
        .execute()
    )
    return result.data or []


def vote_for_track(track_id: int, voter_email: str) -> tuple[bool, str]:
    client = _db()
    week_key = get_current_week_key()
    result = client.table("weekly_tracks").select("*").eq("id", track_id).limit(1).execute()
    if not result.data:
        return False, "Трек не найден"
    track = result.data[0]
    voter_email = voter_email.strip().lower()

    if track["user_email"] == voter_email:
        return False, "Нельзя голосовать за свой трек"
    if track["week_key"] != week_key:
        return False, "Голосование только за треки текущей недели"

    try:
        client.table("track_votes").insert({
            "track_id": track_id,
            "voter_email": voter_email,
            "week_key": week_key,
        }).execute()
    except Exception:
        return False, "Вы уже голосовали за этот трек"

    client.table("weekly_tracks").update({
        "votes": int(track.get("votes") or 0) + 1
    }).eq("id", track_id).execute()
    return True, "Голос учтён"


def list_announcements(published_only: bool = False) -> list[dict]:
    query = _db().table("announcements").select("*").order("created_at", desc=True)
    if published_only:
        query = query.eq("is_published", True)
    result = query.execute()
    return result.data or []


def create_announcement(title: str, body: str, is_published: bool = True) -> None:
    _db().table("announcements").insert({
        "title": title.strip(), "body": body.strip(), "is_published": is_published,
    }).execute()


def set_announcement_published(announcement_id: int, published: bool) -> None:
    _db().table("announcements").update({"is_published": published}).eq("id", announcement_id).execute()


def delete_announcement(announcement_id: int) -> None:
    _db().table("announcements").delete().eq("id", announcement_id).execute()


def list_winners(published_only: bool = False) -> list[dict]:
    query = _db().table("weekly_winners").select("*").order("week_key", desc=True).order("place")
    if published_only:
        query = query.eq("is_published", True)
    result = query.execute()
    return result.data or []


def create_winner(week_key: str, place: int, display_name: str, track_title: str, note: str = "") -> None:
    _db().table("weekly_winners").upsert({
        "week_key": week_key.strip(), "place": int(place),
        "display_name": display_name.strip(), "track_title": track_title.strip(),
        "note": note.strip(), "is_published": True,
    }, on_conflict="week_key,place").execute()


def set_winner_published(winner_id: int, published: bool) -> None:
    _db().table("weekly_winners").update({"is_published": published}).eq("id", winner_id).execute()


def delete_winner(winner_id: int) -> None:
    _db().table("weekly_winners").delete().eq("id", winner_id).execute()
