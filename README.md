# 👁 unhappy spy project

Business Mode spy-бот: юзер подключает бота как бизнес-ассистента, бот тихо складывает
все новые сообщения в SQLite, админ читает их через Mini App панель в стиле Telegram Web.

## Что умеет v1
- `business_connection` — подключение/отключение, статус в личке
- `business_message` — все новые входящие/исходящие в БД (текст, медиа `file_id`)
- `edited_business_message` — пометка ✏️ + новый текст
- `deleted_business_messages` — пометка 🗑, текст остаётся (фича «удалёнки»)
- Слежка за профилем: снапшоты имени/username собеседников → `profile_history`
- Админ Mini App: пользователи с поиском → чаты → переписка, поиск по тексту, пагинация
- Все тексты бота — с премиум-эмодзи (`config/emojis.py`, вставь свои `custom_emoji_id`)
- `/admin`, `/stats`

## Честные ограничения Bot API
1. Истории ДО подключения нет — только новые сообщения после подключения.
2. Онлайн-статуса нет в Bot API — онлайн-трекер вынесен в v2 (нужен Telethon-монитор).

## Запуск
```powershell
Copy-Item .env.example .env   # впиши BOT_TOKEN, ADMIN_IDS, WEBAPP_URL
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python bot.py
```

Mini App локально: `http://127.0.0.1:8080/` (dev-доступ: `?dev=1` + заголовок `X-Dev-Admin: <твой id>`).
Боевой URL: выложи на HTTPS-домен, впиши в `.env` как `WEBAPP_URL`, затем
@BotFather → твой бот → Configure Mini App → URL.

## Новогодний отсчёт

В исходящих сообщениях бизнес-чата доступны команды `.test` (30 секунд) и `.newyear` (до ближайшей следующей полуночи по Ташкенту). Бот отправляет редактируемый отсчёт и кнопку поздравления. Страница мини-аппа доступна по `/newyear/`; для кнопки задайте публичный HTTPS `WEBAPP_URL` в `.env`.

Кнопка использует HTTPS-ссылку на страницу: Telegram не поддерживает кнопки `web_app` в сообщениях, отправленных от имени бизнес-аккаунта. Ссылка открывает ту же страницу поздравления в Telegram.

## Подключение юзера
Телефон юзера → Настройки → Telegram Business → Чат-боты → выбрать бота → разрешить чаты.
Проверка: напиши себе сообщение — бот сохранит его, админ увидит в панели.

## Куда вставить свои премиум-эмодзи
`config/emojis.py` → словарь `CUSTOM_IDS`: достань `custom_emoji_id`
(через JSON апдейта с этим эмодзи) и вставь. Пока их нет — работают обычные юникод-фолбэки.

## Структура
```
bot.py  config.py  config/emojis.py  db/{schema.sql,db.py}
handlers/{start,business,admin}.py  webapp/{index.html,style.css,app.js,api.py}
```
