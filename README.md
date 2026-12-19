# Telegram-бот на Cloudflare

Бот (Python + yt-dlp + ffmpeg) працює в **Cloudflare Containers**, а дані користувачів
(зірки, VIP, промокоди, канали) зберігаються в **Cloudflare R2** і переживають перезапуски.

```
Cloudflare Worker (cron кожні 5 хв тримає контейнер живим)
   └── Container: index.py (polling Telegram) ──► R2: bot_data.json + щогодинні бекапи
```

> Звичайний Cloudflare Worker для цього бота **не підходить**: у ньому не запускаються
> yt-dlp/ffmpeg і немає диска для файлів. Тому використовуємо Containers.

## 0. Спершу — токен

Старий токен був записаний прямо в `index.py`. Якщо цей файл десь був опублікований
(GitHub тощо) — вважайте токен скомпрометованим: у **@BotFather → /revoke** → оберіть бота →
отримайте новий токен. У коді токена тепер немає, він береться зі змінної `BOT_TOKEN`.

## 1. Що потрібно

* Акаунт Cloudflare з планом **Workers Paid** (від $5/міс). Containers на Free недоступні.
* **Docker Desktop** (запущений) — wrangler збирає образ локально.
* **Node.js 20+**.

## 2. Створіть сховище R2

1. Dashboard → **R2 Object Storage** → *Create bucket*, наприклад `tgbot-data`.
2. R2 → **Manage API tokens** → *Create API token* → права *Object Read & Write*
   (можна обмежити цим бакетом). Збережіть **Access Key ID** і **Secret Access Key**.
3. **Account ID** — на головній сторінці R2 / у правій колонці дашборду.

## 3. Секрети й деплой

```bash
npm install
npx wrangler login

npx wrangler secret put BOT_TOKEN              # новий токен від BotFather
npx wrangler secret put R2_ACCOUNT_ID
npx wrangler secret put R2_ACCESS_KEY_ID
npx wrangler secret put R2_SECRET_ACCESS_KEY
npx wrangler secret put R2_BUCKET              # tgbot-data
npx wrangler secret put ADMIN_IDS              # необов'язково: ваші Telegram ID через кому

npx wrangler deploy
```

Перший деплой збирає Docker-образ — це може тривати кілька хвилин.
Контейнер стартує сам (за першим cron-запитом або відкриттям URL Worker-а).

Перевірка: відкрийте URL Worker-а — має показати `ok`; напишіть боту `/ping`.
Логи: `npx wrangler tail` або Dashboard → Workers & Pages → ваш Worker → Observability.

**Оновлення коду:** змініть `index.py` → `npx wrangler deploy`.

> Перед запуском зупиніть бота на старому хостингу: один токен можна слухати
> лише з одного місця, інакше буде помилка `Conflict`.

## 4. Локальний запуск (для перевірки)

```bash
pip install -r requirements.txt
BOT_TOKEN=... python index.py        # дані пишуться в bot_data.json
```
(потрібні встановлені `ffmpeg` і `deno`)

## Змінні середовища

| Змінна | Призначення |
|---|---|
| `BOT_TOKEN` | токен бота (обов'язково) |
| `ADMIN_IDS` | ID адмінів через кому (за замовчуванням `1813590984`) |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` | сховище R2; без них — локальний файл |
| `YT_PLAYER_CLIENT` | необов'язково, напр. `ios` (раніше було жорстко зашито в коді) |
| `MAX_DURATION` | макс. тривалість медіа в секундах (за замовчуванням 3600) |
| `COOKIES_FILE` | cookies YouTube, якщо YouTube просить «Sign in to confirm you're not a bot» |

## Що варто знати

* **YouTube може блокувати IP дата-центрів**, зокрема Cloudflare. Якщо завантаження
  падає з «Sign in to confirm you're not a bot» — покладіть `cookies.txt` (експорт із браузера)
  поруч з `index.py` і задеплойте знову. Гарантувати роботу YouTube ззовні неможливо.
* **Один екземпляр.** `max_instances: 1` — це свідомо: дані зберігаються знімком,
  два екземпляри затирали б дані один одного.
* **Що губиться при перезапуску контейнера:** черга завантажень, що виконуються зараз,
  відкриті діалоги (`/start`-меню, дуелі). Дані користувачів — не губляться
  (записуються в R2 за ~2 с після зміни).
* **Вартість (орієнтовно):** $5 план + пам'ять/диск контейнера, що працює 24/7 — приблизно
  $10–15/міс на `basic`. Актуальні ціни: developers.cloudflare.com/containers/pricing
* Файли понад 50 МБ Telegram не приймає — бот повідомляє про це й повертає зірки.
* Англійська мова зараз — копія української (`LANGUAGES["en"]` не перекладено).
