from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator
from typing import List, Dict, Any
from dotenv import load_dotenv

load_dotenv()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    DEBUG: bool = False

    # Bot
    BOT_TOKEN: str
    BOT_USERNAME: str = "edudating_bot"
    EXTRA_BOT_TOKENS: str = ""  # Токены дополнительных зеркал-ботов через запятую/перенос строки

    @property
    def extra_bot_tokens(self) -> List[str]:
        import re
        primary = str(self.BOT_TOKEN or "").strip().strip("\"'").strip()
        raw = str(self.EXTRA_BOT_TOKENS or "")
        tokens: List[str] = []
        seen = set()
        if primary:
            seen.add(primary)
        for part in re.split(r"[,;\r\n]+", raw):
            tok = part.strip().strip("\"'").strip()
            if tok and tok not in seen:
                seen.add(tok)
                tokens.append(tok)
        return tokens

    @property
    def all_bot_tokens(self) -> List[str]:
        primary = str(self.BOT_TOKEN or "").strip().strip("\"'").strip()
        tokens: List[str] = []
        seen = set()
        if primary:
            tokens.append(primary)
            seen.add(primary)
        for tok in self.extra_bot_tokens:
            if tok not in seen:
                seen.add(tok)
                tokens.append(tok)
        return tokens

    @property
    def bot_tokens_by_id(self) -> Dict[int, str]:
        mapping: Dict[int, str] = {}
        for tok in self.all_bot_tokens:
            prefix = tok.split(":", 1)[0].strip()
            if prefix.isdigit():
                mapping[int(prefix)] = tok
        return mapping
    ADMIN_TG_IDS: str = ""  # "123,456"
    MASTER_VERIFY_CODE: str = ""  # Резервный мастер-код для саппорта (например: "777888")
    EMAIL_VERIFICATION_ENABLED: bool = False  # Временное отключение email-верификации (True для включения)

    # Database
    DATABASE_URL: str
    DB_POOL_SIZE: int = Field(default=4, ge=1, le=100)
    DB_MAX_OVERFLOW: int = Field(default=6, ge=0, le=100)

    # Redis
    REDIS_URL: str = "redis://redis:6379/0"

    # MinIO
    MINIO_ENDPOINT: str = "minio:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_BUCKET_DOCUMENTS: str = "documents"
    MINIO_SECURE: bool = False

    # Backups (off-site 3-2-1: PostgreSQL + MinIO + uploads)
    BACKUP_ENABLED: bool = True
    BACKUP_DIR: str = "backups"
    BACKUP_SCHEDULE_HOUR_MSK: int = 3
    BACKUP_SCHEDULE_MINUTE_MSK: int = 0
    BACKUP_RETENTION_DAYS: int = 7
    BACKUP_S3_RETENTION_DAYS: int = 30
    BACKUP_MAX_AGE_HOURS: int = 30
    BACKUP_INCLUDE_MEDIA: bool = True
    BACKUP_ENCRYPTION_KEY: str = ""
    BACKUP_S3_ENDPOINT: str = ""
    BACKUP_S3_BUCKET: str = ""
    BACKUP_S3_ACCESS_KEY: str = ""
    BACKUP_S3_SECRET_KEY: str = ""
    BACKUP_S3_REGION: str = "ru-central1"
    BACKUP_S3_PREFIX: str = "studmatch"
    BACKUP_TG_CHAT_ID: str = ""
    BACKUP_TG_NOTIFY_SUCCESS: bool = False

    @property
    def has_s3_backup_target(self) -> bool:
        return all([
            str(self.BACKUP_S3_ENDPOINT or "").strip(),
            str(self.BACKUP_S3_BUCKET or "").strip(),
            str(self.BACKUP_S3_ACCESS_KEY or "").strip(),
            str(self.BACKUP_S3_SECRET_KEY or "").strip(),
        ])

    @property
    def has_tg_backup_target(self) -> bool:
        return bool(str(self.BACKUP_TG_CHAT_ID or "").strip() and str(self.BOT_TOKEN or "").strip())

    @property
    def has_offsite_backup_target(self) -> bool:
        return self.has_s3_backup_target or self.has_tg_backup_target

    # SMTP (Яндекс Почта по умолчанию)
    SMTP_HOST: str = "smtp.yandex.ru"
    SMTP_PORT: int = 465
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "СтудМэч <no-reply@studmatch.ru>"
    SMTP_USE_SSL: bool = True

    # YooKassa
    YOOKASSA_SHOP_ID: str = ""
    YOOKASSA_SECRET_KEY: str = ""
    YOOKASSA_RETURN_URL: str = "https://yourdomain.com/payment/success"

    @field_validator("YOOKASSA_SHOP_ID", mode="before")
    @classmethod
    def clean_yookassa_shop_id(cls, v: Any) -> str:
        if v is None:
            return ""
        s = str(v).strip().strip("\"'").strip()
        if "#" in s:
            s = s.split("#")[0].strip().strip("\"'").strip()
        return s

    @field_validator("YOOKASSA_SECRET_KEY", mode="before")
    @classmethod
    def clean_yookassa_secret_key(cls, v: Any) -> str:
        if v is None:
            return ""
        s = str(v).strip().strip("\"'").strip()
        if "#" in s:
            s = s.split("#")[0].strip().strip("\"'").strip()
        return s

    @field_validator("YOOKASSA_RETURN_URL", mode="before")
    @classmethod
    def clean_yookassa_return_url(cls, v: Any) -> str:
        if not v:
            return "https://yourdomain.com/payment/success"
        s = str(v).strip().strip("\"'").strip()
        if "#" in s:
            s = s.split("#")[0].strip().strip("\"'").strip()
        return s

    # Web
    SECRET_KEY: str = "change_me"

    @field_validator("SECRET_KEY", mode="before")
    @classmethod
    def ensure_secure_secret_key(cls, v: Any) -> str:
        s = str(v or "").strip().strip("\"'").strip()
        insecure_defaults = {"change_me", "change_this_to_random_secret_64chars", "secret", "default", ""}
        if not s or s in insecure_defaults or len(s) < 32:
            import secrets, os, logging
            new_key = secrets.token_hex(32)
            logging.getLogger(__name__).warning(
                "[SECURITY] Insecure or missing SECRET_KEY detected. Automatically generated a strong 64-character secret key."
            )
            env_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".env"))
            try:
                if os.path.exists(env_path) and os.access(env_path, os.W_OK):
                    with open(env_path, "r", encoding="utf-8") as f:
                        content = f.read()
                    if "SECRET_KEY=" in content:
                        lines = content.splitlines()
                        new_lines = []
                        for line in lines:
                            if line.strip().startswith("SECRET_KEY="):
                                new_lines.append(f"SECRET_KEY={new_key}")
                            else:
                                new_lines.append(line)
                        new_content = "\n".join(new_lines) + ("\n" if content.endswith("\n") else "")
                    else:
                        new_content = content + f"\nSECRET_KEY={new_key}\n"
                    with open(env_path, "w", encoding="utf-8") as f:
                        f.write(new_content)
                    logging.getLogger(__name__).info(f"[SECURITY] Successfully persisted generated SECRET_KEY to {env_path}")
            except Exception as e:
                logging.getLogger(__name__).warning(f"[SECURITY] Could not persist SECRET_KEY to .env: {e}")
            return new_key
        return s
    WEB_HOST: str = "0.0.0.0"
    WEB_PORT: int = 8000
    DOMAIN: str = "https://stud-match.ru"

    @property
    def webapp_url(self) -> str:
        domain = (self.DOMAIN or "").strip()
        if "yourdomain.com" in domain or not domain:
            domain = "stud-match.ru"
        clean = domain.replace("https://", "").replace("http://", "").strip("/")
        return f"https://{clean}/app"

    # Prices (RUB)
    PRICE_SUPERLIKE_3: int = 99
    PRICE_SUPERLIKE_10: int = 249
    PRICE_BOOST_24H: int = 149

    # Юридические реквизиты Оператора ПДн и Исполнителя (Самозанятый / НПД)
    LEGAL_OPERATOR_FULL_NAME: str = "[Фамилия Имя Отчество]"
    LEGAL_OPERATOR_INN: str = "[000000000000]"
    LEGAL_OPERATOR_CITY: str = "г. Москва, Российская Федерация"
    LEGAL_CONTACT_EMAIL: str = "support@stud-match.ru"
    LEGAL_PDN_EMAIL: str = "support@stud-match.ru"
    LEGAL_DOC_EFFECTIVE_DATE: str = "27 ноября 2026 года"
    YANDEX_METRIKA_ID: str = ""

    SUPERADMIN_ID: int = 149620234

    @property
    def admin_ids(self) -> List[int]:
        ids = [self.SUPERADMIN_ID]
        if self.ADMIN_TG_IDS:
            ids.extend([int(x.strip()) for x in self.ADMIN_TG_IDS.split(",") if x.strip() and x.strip().isdigit()])
        return list(set(ids))

    @property
    def ADMIN_IDS(self) -> str:
        return self.ADMIN_TG_IDS or ""



settings = Settings()
