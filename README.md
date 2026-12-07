# Suno Studio Helper

Веб-версия ключевых функций Telegram-бота для сообщества AI-музыкантов.

## Что сохранено

- **Конкурс «Трек Недели»** — загрузка трека, голосование, рейтинг
- **Мини-студия / мастеринг** — профили streaming, vocal, dense, natural + эффекты «воздух» и «церковь»
- **Подписка 199 ₽/мес** через ЮKassa

## Что убрано

- Генерация промптов и lyrics через ИИ
- Паки промптов
- Всё, что зависело от OpenAI / Replit AI Integrations

## Стек

- Streamlit
- ffmpeg (через `packages.txt` на Streamlit Cloud)
- SQLite (MVP-хранилище)
- ЮKassa (Python SDK / REST)

## Быстрый старт локально

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Нужен ffmpeg в системе
# macOS: brew install ffmpeg
# Ubuntu: sudo apt install ffmpeg

streamlit run app.py
```

## Деплой на Streamlit Community Cloud

1. Запушьте этот репозиторий на GitHub.
2. Зайдите на [share.streamlit.io](https://share.streamlit.io) → New app.
3. Выберите репозиторий, ветку `main`, файл `app.py`.
4. В **Advanced settings → Secrets** добавьте:

```toml
YOKASSA_SHOP_ID = "ваш_shop_id"
YOKASSA_SECRET_KEY = "ваш_secret_key"
APP_URL = "https://ваш-апп.streamlit.app"   # после первого деплоя
```

5. Deploy.

## Настройка ЮKassa

1. В личном кабинете ЮKassa создайте магазин (или используйте существующий).
2. Скопируйте `shopId` и секретный ключ.
3. В настройках магазина укажите `return_url` = URL вашего Streamlit-приложения.
4. После оплаты пользователь возвращается на сайт → нажимает «Проверить оплату» → подписка активируется.

## Ограничения текущего MVP

- SQLite на Streamlit Cloud живёт в эфемерном контейнере (данные могут сбрасываться при перезапуске). Для продакшена лучше подключить внешнюю БД (Turso, Neon, Supabase).
- Голосование и рейтинг — упрощённые (один голос на трек, один трек на пользователя в неделю).
- Мастеринг — портированные ffmpeg-фильтры (без полного двухпроходного loudness analysis из оригинала). При желании можно доработать.

## Структура

```
app.py                  # главная точка входа
utils/
  audio_studio.py       # мастеринг и эффекты
  payments.py           # ЮKassa
  storage.py            # SQLite: пользователи, треки, голоса
requirements.txt
packages.txt            # ffmpeg для Streamlit Cloud
```

## Дальнейшие улучшения (предложения)

1. Перенести хранилище на Postgres / Turso.
2. Добавить webhook ЮKassa (отдельный маленький FastAPI/Cloudflare Worker) вместо кнопки «Проверить оплату».
3. Админ-панель (модерация треков, выплата призов).
4. Экспорт рейтинга и автоматическое объявление победителя недели.
5. Возможность скачивать A/B-сравнение «до/после» мастеринга.

---

Сделано на основе логики оригинального Telegram-бота (конкурс, студия, подписка).
