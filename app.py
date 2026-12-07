"""
Suno Studio Helper
Веб-версия ключевых функций Telegram-бота:
- Конкурс «Трек Недели»
- Мини-студия / мастеринг
- Подписка через ЮKassa
"""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from utils.audio_studio import PROFILE_META, process_studio_effect
from utils.payments import create_subscription_payment, get_payment_status, is_yookassa_configured
from utils.storage import (
    activate_subscription,
    get_current_week_key,
    get_or_create_user,
    init_db,
    is_premium,
    list_tracks,
    submit_track,
    download_track_file,
    save_pending_payment,
    get_pending_payment,
    update_payment_status,
    vote_for_track,
)

st.set_page_config(
    page_title="Suno Studio Helper",
    page_icon="🎵",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------- Session helpers ----------
def ensure_user():
    if "user_email" not in st.session_state:
        st.session_state.user_email = None
    if "display_name" not in st.session_state:
        st.session_state.display_name = None


def login_form():
    st.sidebar.markdown("### Вход")
    email = st.sidebar.text_input("Email (для подписки и конкурса)", key="login_email")
    name = st.sidebar.text_input("Отображаемое имя", key="login_name")
    if st.sidebar.button("Войти / Продолжить"):
        if email and "@" in email:
            st.session_state.user_email = email.strip().lower()
            st.session_state.display_name = (name or email.split("@")[0]).strip()
            get_or_create_user(st.session_state.user_email, st.session_state.display_name)
            st.rerun()
        else:
            st.sidebar.error("Введите корректный email")


# ---------- Pages ----------
def page_home():
    st.title("🎵 Suno Studio Helper")
    st.markdown(
        """
        Веб-версия инструментов для сообщества AI-музыкантов.

        **Что есть сейчас:**
        - **Мини-студия / Мастеринг** — обработка стерео-фрагмента (профили streaming / vocal / dense / natural + эффекты)
        - **Конкурс «Трек Недели»** — загрузка трека, голосование, рейтинг
        - **Подписка** — 199 ₽ / месяц (доступ к студии и участию в конкурсе без ограничений)

        Убраны генерация промптов и паки — оставлено только то, что работает на чистом Python + ffmpeg.
        """
    )

    if st.session_state.user_email:
        premium = is_premium(st.session_state.user_email)
        status = "✅ Pro-подписка активна" if premium else "⚪ Бесплатный доступ (ограничения)"
        st.info(f"Вы вошли как **{st.session_state.display_name}** (`{st.session_state.user_email}`) — {status}")
    else:
        st.warning("Войдите через боковую панель, чтобы участвовать в конкурсе и пользоваться подпиской.")


def page_studio():
    st.header("🎛️ Мини-студия и мастеринг")
    st.caption("Загрузите готовый стерео-фрагмент (mp3 / wav / flac). Обработка через ffmpeg.")

    if not st.session_state.user_email:
        st.warning("Сначала войдите (email в боковой панели).")
        return

    premium = is_premium(st.session_state.user_email)
    if not premium:
        st.info("На бесплатном тарифе доступен только профиль «Естественный мастер». Оформите подписку для всех профилей.")

    uploaded = st.file_uploader("Аудиофайл", type=["mp3", "wav", "flac", "ogg", "m4a"])
    available_effects = list(PROFILE_META.keys()) if premium else ["natural"]
    effect = st.selectbox(
        "Профиль / эффект",
        options=available_effects,
        format_func=lambda k: f"{PROFILE_META[k]['label']} — {PROFILE_META[k]['description']}",
    )

    if not premium:
        st.caption("На бесплатном тарифе доступен только профиль «Естественный мастер».")

    if uploaded and st.button("Обработать", type="primary"):
        with st.spinner("Обрабатываю через ffmpeg..."):
            try:
                data = uploaded.read()
                ext = Path(uploaded.name).suffix.lstrip(".") or "mp3"
                result = process_studio_effect(data, ext, effect)  # type: ignore
                st.success(f"Готово: **{result.effect_label}** ({result.size_kb} КБ)")
                if result.report:
                    st.json(result.report)
                st.audio(result.buffer, format="audio/mp3")
                st.download_button(
                    "Скачать результат",
                    data=result.buffer,
                    file_name=result.filename,
                    mime="audio/mpeg",
                )
            except Exception as e:
                st.error(f"Ошибка обработки: {e}")


def page_track_week():
    st.header("🏆 Конкурс «Трек Недели»")
    week = get_current_week_key()
    st.caption(f"Текущая неделя: **{week}**")

    if not st.session_state.user_email:
        st.warning("Войдите, чтобы загрузить трек или голосовать.")
        return

    premium = is_premium(st.session_state.user_email)
    if not premium:
        st.info("Участие в конкурсе (загрузка своего трека) доступно по подписке. Голосовать можно бесплатно.")

    tab_upload, tab_vote, tab_leaderboard = st.tabs(["Загрузить трек", "Голосовать", "Рейтинг"])

    with tab_upload:
        if not premium:
            st.warning("Нужна активная подписка, чтобы отправить трек.")
        else:
            title = st.text_input("Название трека")
            track_file = st.file_uploader("Файл трека (mp3/wav)", type=["mp3", "wav"], key="contest_upload")
            if st.button("Отправить на конкурс") and title and track_file:
                try:
                    tid = submit_track(
                        email=st.session_state.user_email,
                        display_name=st.session_state.display_name or "Аноним",
                        title=title.strip(),
                        file_name=track_file.name,
                        file_data=track_file.getvalue(),
                    )
                except Exception as e:
                    st.error(f"Не удалось сохранить трек: {e}")
                    return
                st.success(f"Трек «{title}» принят (id={tid}). Можно обновлять до конца недели.")

    with tab_vote:
        tracks = list_tracks(week)
        if not tracks:
            st.info("Пока нет треков на этой неделе.")
        else:
            for t in tracks:
                cols = st.columns([4, 1, 1])
                cols[0].markdown(f"**{t['title']}** — {t['display_name']}  \nГолосов: {t['votes']}")
                if cols[1].button("👍 Голос", key=f"vote_{t['id']}"):
                    ok, msg = vote_for_track(t["id"], st.session_state.user_email)
                    if ok:
                        st.success(msg)
                        st.rerun()
                    else:
                        st.warning(msg)
                try:
                    audio_data = download_track_file(t["file_path"])
                    cols[2].audio(audio_data, format="audio/wav" if t["file_name"].lower().endswith(".wav") else "audio/mpeg")
                except Exception:
                    cols[2].warning("Не удалось загрузить аудиофайл.")

    with tab_leaderboard:
        tracks = list_tracks(week)
        if tracks:
            import pandas as pd
            df = pd.DataFrame(
                [
                    {
                        "Место": i + 1,
                        "Трек": t["title"],
                        "Автор": t["display_name"],
                        "Голоса": t["votes"],
                    }
                    for i, t in enumerate(tracks)
                ]
            )
            st.dataframe(df, use_container_width=True, hide_index=True)
        else:
            st.info("Рейтинг пока пуст.")


def page_subscription():
    st.header("💎 Подписка Pro — 199 ₽ / месяц")
    st.markdown(
        """
        **Что даёт подписка:**
        - Все профили мастеринга и эффекты мини-студии
        - Участие в конкурсе «Трек Недели» (загрузка своего трека)
        - Приоритетная поддержка сообщества
        """
    )

    if not st.session_state.user_email:
        st.warning("Сначала войдите через боковую панель.")
        return

    if is_premium(st.session_state.user_email):
        st.success("У вас уже активна Pro-подписка. Спасибо!")
        return

    if not is_yookassa_configured():
        st.error(
            "ЮKassa ещё не настроена. Добавьте в Streamlit Secrets:\n\n"
            "```toml\nYOKASSA_SHOP_ID = \"...\"\nYOKASSA_SECRET_KEY = \"...\"\n```"
        )
        st.info("После настройки секретов кнопка оплаты заработает.")
        return

    return_url = st.secrets.get("APP_URL", "https://share.streamlit.io")

    if st.button("Оплатить 199 ₽ через ЮKassa", type="primary"):
        result = create_subscription_payment(
            amount=199.0,
            description="Suno Studio Helper — подписка 1 месяц",
            return_url=return_url,
            metadata={
                "user_email": st.session_state.user_email,
                "product": "subscription",
            },
        )
        if result.get("ok") and result.get("confirmation_url"):
            save_pending_payment(
                st.session_state.user_email,
                result["payment_id"],
                amount=199.0,
            )
            st.session_state.last_payment_id = result["payment_id"]
            st.markdown(f"[Перейти к оплате ЮKassa]({result['confirmation_url']})")
            st.info("После успешной оплаты вернитесь на эту страницу и нажмите «Проверить оплату».")
        else:
            st.error(f"Не удалось создать платёж: {result}")

    pending = get_pending_payment(st.session_state.user_email)
    payment_id = st.session_state.get("last_payment_id") or (pending or {}).get("yookassa_payment_id")
    if payment_id:
        if st.button("Проверить оплату"):
            status = get_payment_status(payment_id)
            if status and status.get("status") == "succeeded":
                activate_subscription(st.session_state.user_email, days=30, payment_id=status.get("id"))
                st.session_state.pop("last_payment_id", None)
                st.success("Оплата подтверждена! Подписка активирована на 30 дней.")
                st.rerun()
            elif status and status.get("status") in ("canceled"):
                update_payment_status(payment_id, status["status"])
                st.warning("Платёж отменён. Если деньги списались, обратись в поддержку ЮKassa.")
            else:
                st.warning(f"Статус платежа: {status.get('status') if status else 'не найден'}")


# ---------- Main ----------
def main():
    init_db()
    ensure_user()
    login_form()

    if st.session_state.user_email:
        st.sidebar.success(f"{st.session_state.display_name}")
        if st.sidebar.button("Выйти"):
            st.session_state.user_email = None
            st.session_state.display_name = None
            st.rerun()

    page = st.sidebar.radio(
        "Разделы",
        ["Главная", "Мини-студия", "Трек Недели", "Подписка"],
        label_visibility="collapsed",
    )

    if page == "Главная":
        page_home()
    elif page == "Мини-студия":
        page_studio()
    elif page == "Трек Недели":
        page_track_week()
    elif page == "Подписка":
        page_subscription()


if __name__ == "__main__":
    main()
