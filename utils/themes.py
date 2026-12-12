"""
Темы недели для конкурса «Трек Недели».
Список взят из оригинального Telegram-бота (weekly-tracks-scheduler.ts).
"""

from __future__ import annotations

from datetime import datetime, timezone

WEEK_THEMES: list[str] = [
    "🌊 Песни о море",
    "☀️ Летние треки",
    "🌙 Ночной драйв",
    "🎷 Ретро 80-е и 90-е",
    "💿 Ретро 2000-е",
    "🔮 Мистические песни",
    "❤️ Песни о любви",
    "💔 Песни о разлуке",
    "🪖 Песни о войне",
    "💪 Треки для мотивации",
    "🪩 Танцевальные треки",
    "🛣️ Треки в дорогу",
    "🧸 Ностальгия и детство",
    "🌧️ Грустный русский",
    "🌍 Песни на иностранном языке",
    "❄️ Зимние треки",
    "🌸 Песни о весне",
    "🍂 Песни об осени",
    "🌿 Современный фолк",
    "🎩 Русский шансон",
    "📱 Песни для трендов",
    "🌿 Песни для релакса",
    "🎤 Русский рэп",
    "🎵 Русский поп",
    "🎸 Рок-н-ролл жив",
    "🎻 Баллады о любви",
]


def get_current_week_key(date: datetime | None = None) -> str:
    """ISO week key: YYYY-Www (неделя Пн–Вс)."""
    d = date or datetime.now(timezone.utc)
    return d.strftime("%G-W%V")


def get_week_theme(week_key: str | None = None) -> str:
    """Тема для указанной (или текущей) ISO-недели."""
    week_key = week_key or get_current_week_key()
    try:
        part = week_key.split("W")[-1]
        week_num = int(part)
    except Exception:
        week_num = 1
    return WEEK_THEMES[(week_num - 1) % len(WEEK_THEMES)]


def get_theme_index(week_key: str | None = None) -> int:
    week_key = week_key or get_current_week_key()
    try:
        week_num = int(week_key.split("W")[-1])
    except Exception:
        week_num = 1
    return (week_num - 1) % len(WEEK_THEMES)
