"""
Сховище даних бота.

* Якщо задані змінні R2_* — дані зберігаються в Cloudflare R2 (переживають
  перезапуски та оновлення контейнера).
* Якщо ні — звичайний локальний JSON-файл (зручно для запуску на своєму ПК).

ВАЖЛИВО: якщо R2 налаштований, але недоступний при старті, ми НЕ стартуємо
з порожніми даними (інакше перший же save затер би базу) — кидаємо помилку.
"""
import json
import os
import time

DATA_KEY = "bot_data.json"
LOCAL_FILE = os.getenv("DATA_FILE", "bot_data.json")

R2_ACCOUNT_ID = os.getenv("R2_ACCOUNT_ID")
R2_ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID")
R2_SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY")
R2_BUCKET = os.getenv("R2_BUCKET")

USE_R2 = all([R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET])

_client = None
_last_backup_hour = None


def _s3():
    global _client
    if _client is None:
        import boto3
        from botocore.config import Config
        _client = boto3.client(
            "s3",
            endpoint_url=f"https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
            aws_access_key_id=R2_ACCESS_KEY_ID,
            aws_secret_access_key=R2_SECRET_ACCESS_KEY,
            region_name="auto",
            config=Config(retries={"max_attempts": 5, "mode": "standard"},
                          connect_timeout=10, read_timeout=30),
        )
    return _client


def backend_name() -> str:
    return f"Cloudflare R2 (bucket '{R2_BUCKET}')" if USE_R2 else f"локальний файл '{LOCAL_FILE}'"


def load() -> dict:
    """Повертає збережені дані або {} якщо їх ще немає."""
    if USE_R2:
        from botocore.exceptions import ClientError
        try:
            obj = _s3().get_object(Bucket=R2_BUCKET, Key=DATA_KEY)
            return json.loads(obj["Body"].read().decode("utf-8"))
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            if code in ("NoSuchKey", "404", "NotFound"):
                return {}
            raise  # будь-яка інша помилка — не стартуємо з порожньою базою
    if not os.path.exists(LOCAL_FILE):
        return {}
    with open(LOCAL_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save(data: dict) -> None:
    """Зберігає дані. Блокуюча функція — викликати через asyncio.to_thread."""
    global _last_backup_hour
    payload = json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
    if USE_R2:
        _s3().put_object(Bucket=R2_BUCKET, Key=DATA_KEY, Body=payload,
                         ContentType="application/json")
        # раз на годину — окрема резервна копія
        hour = time.strftime("%Y%m%d-%H", time.gmtime())
        if hour != _last_backup_hour:
            _s3().put_object(Bucket=R2_BUCKET, Key=f"backups/bot_data-{hour}.json",
                             Body=payload, ContentType="application/json")
            _last_backup_hour = hour
        return
    tmp = LOCAL_FILE + ".tmp"
    with open(tmp, "wb") as f:
        f.write(payload)
    os.replace(tmp, LOCAL_FILE)  # атомарно, файл не буде "половинчастим"
