"""
Suno Studio Helper
Веб-версия ключевых функций Telegram-бота:
- Конкурс «Трек Недели»
- Мини-студия / мастеринг / очистка
- Подписка через ЮKassa
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

# Импорт студии: при устаревшем деплое не роняем всё приложение
try:
    from utils.audio_studio import PROFILE_META, process_studio_effect, clean_track, trim_audio
except ImportError as _imp_err:
    st.error(
        "Не удалось загрузить модуль студии (clean_track). "
        "В Streamlit Cloud: Manage app → Reboot app. "
        f"Детали: {_imp_err}"
    )
    raise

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
from utils.themes import get_week_theme, WEEK_THEMES

st.set_page_config(
    page_title="Suno Studio Helper",
    page_icon="🎵",
    layout="wide",
    initial_sidebar_state="expanded",
)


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


def page_home():
    st.title("🎵 Suno Studio Helper")
    st.markdown(
        """
        Веб-версия инструментов для сообщества AI-музыкантов.

        **Что есть сейчас:**
        - **Мини-студия / Мастеринг / Очистка** — профили, эффекты, адаптивная очистка под −14 LUFS
        - **Темы недели** — ротация тем конкурса из оригинального бота
        - **Конкурс «Трек Недели»** — загрузка трека, голосование, рейтинг
        - **Подписка** — 199 ₽ / месяц
        """
    )

    if st.session_state.user_email:
        premium = is_premium(st.session_state.user_email)
        status = "✅ Pro-подписка активна" if premium else "⚪ Бесплатный доступ (ограничения)"
        st.info(f"Вы вошли как **{st.session_state.display_name}** (`{st.session_state.user_email}`) — {status}")
    else:
        st.warning("Войдите через боковую панель, чтобы участвовать в конкурсе и пользоваться подпиской.")


def page_studio():
    st.header("🎛️ Мини-студия, мастеринг и очистка")
    st.caption("Загрузите готовый стерео-фрагмент (mp3 / wav / flac). Обработка через ffmpeg.")

    if not st.session_state.user_email:
        st.warning("Сначала войдите (email в боковой панели).")
        return

    premium = is_premium(st.session_state.user_email)
    tab_master, tab_clean, tab_trim = st.tabs(["Мастеринг / эффекты", "Очистка трека", "Обрезка"])

    with tab_master:
        if not premium:
            st.info("На бесплатном тарифе доступен только профиль «Естественный мастер».")

        uploaded = st.file_uploader("Аудиофайл", type=["mp3", "wav", "flac", "ogg", "m4a"], key="studio_upload")
        available_effects = list(PROFILE_META.keys()) if premium else ["natural"]
        effect = st.selectbox(
            "Профиль / эффект",
            options=available_effects,
            format_func=lambda k: f"{PROFILE_META[k]['label']} — {PROFILE_META[k]['description']}",
            key="studio_effect",
        )

        if uploaded and st.button("Обработать", type="primary", key="btn_master"):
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
                        key="dl_master",
                    )
                except Exception as e:
                    st.error(f"Ошибка обработки: {e}")

    with tab_clean:
        st.markdown(
            """
            **Очистка трека** — адаптивный мастер в духе оригинального бота:
            - убирает технический субниз
            - смягчает резкость 4–7 кГц
            - контролирует ВЧ-фон
            - нормализует громкость до **−14 LUFS**
            - ставит true-peak limiter
            """
        )
        if not premium:
            st.warning("Очистка трека доступна по подписке.")
        else:
            clean_file = st.file_uploader(
                "Аудио для очистки", type=["mp3", "wav", "flac", "ogg", "m4a"], key="clean_upload"
            )
            out_fmt = st.radio("Формат результата", ["wav", "mp3"], horizontal=True, key="clean_fmt")
            if clean_file and st.button("Очистить трек", type="primary", key="btn_clean"):
                with st.spinner("Анализирую и очищаю (20–60 сек)..."):
                    try:
                        data = clean_file.read()
                        ext = Path(clean_file.name).suffix.lstrip(".") or "mp3"
                        result = clean_track(data, ext, output_format=out_fmt)  # type: ignore
                        st.success(f"Готово: **{result.filename}** ({result.size_kb} КБ)")
                        report = result.report or {}
                        cols = st.columns(3)
                        cols[0].metric(
                            "LUFS до",
                            f"{report.get('before_lufs'):.1f}" if report.get("before_lufs") is not None else "—",
                        )
                        cols[1].metric(
                            "LUFS после",
                            f"{report.get('after_lufs'):.1f}" if report.get("after_lufs") is not None else "—",
                        )
                        cols[2].metric("Цель", f"{report.get('target_lufs', -14)} LUFS")
                        if report.get("corrections"):
                            st.markdown("**Что сделано:**")
                            for c in report["corrections"]:
                                st.write(f"• {c}")
                        mime = "audio/wav" if result.format == "wav" else "audio/mpeg"
                        st.audio(result.buffer, format=mime)
                        st.download_button(
                            "Скачать очищенный трек",
                            data=result.buffer,
                            file_name=result.filename,
                            mime=mime,
                            key="dl_clean",
                        )
                    except Exception as e:
                        st.error(f"Ошибка очистки: {e}")

    with tab_trim:
        st.caption("Обрезать начало/конец перед мастерингом или отправкой на конкурс.")
        trim_file = st.file_uploader("Аудио", type=["mp3", "wav", "flac"], key="trim_upload")
        c1, c2 = st.columns(2)
        start_sec = c1.number_input("Начало (сек)", min_value=0.0, value=0.0, step=0.5, key="trim_start")
        end_sec = c2.number_input("Конец (сек, 0 = до конца)", min_value=0.0, value=0.0, step=0.5, key="trim_end")
        if trim_file and st.button("Обрезать", key="btn_trim"):
            with st.spinner("Обрезаю..."):
                try:
                    data = trim_file.read()
                    ext = Path(trim_file.name).suffix.lstrip(".") or "mp3"
                    end = end_sec if end_sec > start_sec else None
                    out = trim_audio(data, ext, start_sec=start_sec, end_sec=end)
                    st.success(f"Готово ({round(len(out)/1024)} КБ)")
                    st.audio(out, format="audio/mp3")
                    st.download_button(
                        "Скачать", data=out, file_name="trimmed.mp3", mime="audio/mpeg", key="dl_trim"
                    )
                except Exception as e:
                    st.error(f"Ошибка: {e}")


def page_track_week():
    st.header("🏆 Конкурс «Трек Недели»")
    week = get_current_week_key()
    theme = get_week_theme(week)
    st.markdown(f"**Неделя:** `{week}`  \n**🎨 Тема этой недели:** {theme}")
    with st.expander("Все темы (ротация)"):
        st.write(" · ".join(WEEK_THEMES))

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
                    cols[2].audio(
                        audio_data,
                        format="audio/wav" if t["file_name"].lower().endswith(".wav") else "audio/mpeg",
                    )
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
        - Все профили мастеринга, эффекты и **очистка трека**
        - Участие в конкурсе «Трек Недели»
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
        return

    return_url = st.secrets.get("APP_URL", "https://share.streamlit.io")

    if st.button("Оплатить 199 ₽ через ЮKassa", type="primary"):
        result = create_subscription_payment(
            amount=199.0,
            description="Suno Studio Helper — подписка 1 месяц",
            return_url=return_url,
            metadata={"user_email": st.session_state.user_email, "product": "subscription"},
        )
        if result.get("ok") and result.get("confirmation_url"):
            save_pending_payment(st.session_state.user_email, result["payment_id"], amount=199.0)
            st.session_state.last_payment_id = result["payment_id"]
            st.markdown(f"[Перейти к оплате ЮKassa]({result['confirmation_url']})")
            st.info("После успешной оплаты вернитесь и нажмите «Проверить оплату».")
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
            elif status and status.get("status") == "canceled":
                update_payment_status(payment_id, status["status"])
                st.warning("Платёж отменён.")
            else:
                st.warning(f"Статус платежа: {status.get('status') if status else 'не найден'}")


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
