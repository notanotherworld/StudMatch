"""
Все модели SQLAlchemy для СтудМэч.
"""
import uuid
from datetime import date, datetime, timezone
from sqlalchemy import event, inspect
from typing import Optional, List

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, DateTime, Enum, Float, ForeignKey,
    Integer, Numeric, String, Text, ARRAY, JSON, func, UniqueConstraint, Index, text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from database.session import Base
from sqlalchemy.ext.compiler import compiles
import json
import sqlite3

sqlite3.register_adapter(list, json.dumps)
sqlite3.register_converter("JSON", json.loads)

@compiles(ARRAY, "sqlite")
def compile_array_sqlite(type_, compiler, **kw):
    return "JSON"

@compiles(UUID, "sqlite")
def compile_uuid_sqlite(type_, compiler, **kw):
    return "VARCHAR(36)"


class StringList(TypeDecorator):
    """Список строк: ARRAY(String) в PostgreSQL и JSON-строка в Text на SQLite."""

    impl = Text
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(ARRAY(String))
        return dialect.type_descriptor(Text())

    @staticmethod
    def _normalize(value) -> List[str]:
        if value is None:
            return []
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, list):
                        return [str(x).strip() for x in parsed if x is not None and str(x).strip()]
                except Exception:
                    pass
            return [part.strip() for part in raw.replace(";", ",").split(",") if part.strip()]
        if isinstance(value, (list, tuple, set)):
            return [str(x).strip() for x in value if x is not None and str(x).strip()]
        return [str(value).strip()] if str(value).strip() else []

    def process_bind_param(self, value, dialect):
        items = self._normalize(value)
        if dialect.name == "postgresql":
            return items
        return json.dumps(items, ensure_ascii=False)

    def process_result_value(self, value, dialect):
        return self._normalize(value)


# ─────────────────────────────────────────────────────────────
# Вспомогательные типы
# ─────────────────────────────────────────────────────────────
import enum


class ModeEnum(str, enum.Enum):
    career = "career"
    dating = "dating"
    projects = "projects"


class SwipeAction(str, enum.Enum):
    like = "like"
    superlike = "superlike"
    skip = "skip"


class AchievementType(str, enum.Enum):
    case_participant = "case_participant"
    place_3 = "place_3"
    place_2 = "place_2"
    place_1 = "place_1"
    volunteer = "volunteer"
    internship = "internship"
    forum_attender = "forum_attender"
    forum_speaker = "forum_speaker"
    gpa = "gpa"
    competition = "competition"
    case = "case"
    olympiad = "olympiad"
    diploma = "diploma"
    publication = "publication"
    participation = "participation"


class VerifiedStatus(str, enum.Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"


class AdminRole(str, enum.Enum):
    superadmin = "superadmin"
    moderator = "moderator"


class PaymentProduct(str, enum.Enum):
    superlike_1 = "superlike_1"
    superlike_3 = "superlike_3"
    superlike_5 = "superlike_5"
    superlike_10 = "superlike_10"
    boost_24h = "boost_24h"
    premium_1m = "premium_1m"
    starter_pack_99 = "starter_pack_99"
    credits_100 = "credits_100"
    credits_300 = "credits_300"
    credits_700 = "credits_700"
    credits_1500 = "credits_1500"
    credits_3000 = "credits_3000"
    credits_6000 = "credits_6000"


class PaymentStatus(str, enum.Enum):
    pending = "pending"
    succeeded = "succeeded"
    canceled = "canceled"
    refunded = "refunded"


class ReportStatus(str, enum.Enum):
    pending = "pending"
    resolved = "resolved"
    dismissed = "dismissed"


class ExportStatus(str, enum.Enum):
    pending = "pending"
    sent = "sent"


class TicketStatus(str, enum.Enum):
    open = "open"
    in_progress = "in_progress"
    resolved = "resolved"
    closed = "closed"


# ─────────────────────────────────────────────────────────────
# Университеты
# ─────────────────────────────────────────────────────────────
class University(Base):
    __tablename__ = "universities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    short_name: Mapped[str] = mapped_column(String(20), nullable=False)
    aliases: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Поисковые сокращения не дают права на верификацию.
    email_domains: Mapped[str] = mapped_column(Text, nullable=False, default="")
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    users: Mapped[List["User"]] = relationship(back_populates="university")


# ─────────────────────────────────────────────────────────────
# Теги интересов
# ─────────────────────────────────────────────────────────────
class InterestTag(Base):
    __tablename__ = "interest_tags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    emoji: Mapped[str] = mapped_column(String(10), default="🏷")


# ─────────────────────────────────────────────────────────────
# Пользователи
# ─────────────────────────────────────────────────────────────
class MiniSession(Base):
    __tablename__ = 'mini_sessions'
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), index=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[int] = mapped_column(BigInteger, index=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class AccountBlock(Base):
    __tablename__ = 'account_blocks'
    owner_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    target_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # Telegram user_id
    tg_username: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    deactivated: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    source_bot_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)  # ID бота-источника для мультибота
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, unique=True)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    university_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("universities.id"), nullable=True)
    referrer_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=True)
    referral_rewarded: Mapped[bool] = mapped_column(Boolean, default=False)  # Бонус за реферала уже начислен

    consent_given: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_fake: Mapped[bool] = mapped_column(Boolean, default=False)  # Фейковая/тестовая анкета от админа
    auto_match_mode: Mapped[Optional[str]] = mapped_column(String(20), default="instant", nullable=True)  # instant, delayed, none
    mode: Mapped[ModeEnum] = mapped_column(Enum(ModeEnum), default=ModeEnum.dating)
    superlike_balance: Mapped[int] = mapped_column(Integer, default=0)
    credits_balance: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    streak_days: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    last_streak_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    streak_freeze_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    today_swipes_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    last_activity_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    streak_broken_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    streak_repair_available: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    streak_milestones_claimed: Mapped[Optional[List[int]]] = mapped_column(ARRAY(Integer), nullable=True, default=list)
    equipped_frame: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    boost_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    premium_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    has_bought_starter_pack: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    last_fortune_spin_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    fortune_spins_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    flood_ban_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    is_flagged_spammer: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    last_banned_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_active_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def is_premium(self) -> bool:
        """Проверяет, активен ли у пользователя Премиум-статус."""
        if not self.premium_until:
            return False
        from datetime import timezone
        now = datetime.now(timezone.utc)
        target = self.premium_until
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        return target > now

    @property
    def is_verified(self) -> bool:
        """Проверяет, верифицирован ли пользователь."""
        return bool(self.email_verified)

    @property
    def is_online(self) -> bool:
        """Проверяет, находится ли пользователь онлайн (активность за последние 5 минут)."""
        if self.is_fake or not self.last_active_at:
            return False
        from datetime import timezone
        now = datetime.now(timezone.utc)
        target = self.last_active_at
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        return (now - target).total_seconds() <= 300

    @property
    def online_status_text(self) -> str:
        """Возвращает человекочитаемый статус активности в стиле Telegram."""
        if self.is_online:
            return "онлайн"
        if not self.last_active_at or self.is_fake:
            return "был(а) давно"
        from datetime import timezone
        now = datetime.now(timezone.utc)
        target = self.last_active_at
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        diff_sec = (now - target).total_seconds()
        if diff_sec < 86400:
            return "был(а) недавно"
        return "был(а) давно"

    # Связи
    university: Mapped[Optional["University"]] = relationship(back_populates="users")
    profile: Mapped[Optional["Profile"]] = relationship(back_populates="user", uselist=False)
    email_tokens: Mapped[List["EmailToken"]] = relationship(back_populates="user")
    achievements: Mapped[List["Achievement"]] = relationship(back_populates="user")
    payments: Mapped[List["Payment"]] = relationship(back_populates="user")
    swipes_given: Mapped[List["Swipe"]] = relationship(
        foreign_keys="Swipe.from_user_id", back_populates="from_user"
    )
    swipes_received: Mapped[List["Swipe"]] = relationship(
        foreign_keys="Swipe.to_user_id", back_populates="to_user"
    )
    privacy: Mapped[Optional["UserPrivacy"]] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    support_tickets: Mapped[List["SupportTicket"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    projects: Mapped[List["Project"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    economy_transactions: Mapped[List["EconomyTransaction"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    daily_quests: Mapped[List["UserDailyQuest"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    permanent_quests: Mapped[List["UserPermanentQuest"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    inventory: Mapped[List["UserInventoryItem"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    received_gifts: Mapped[List["UserReceivedGift"]] = relationship(
        foreign_keys="UserReceivedGift.recipient_id",
        back_populates="recipient",
        cascade="all, delete-orphan",
        order_by="UserReceivedGift.created_at.desc()",
    )
    sent_gifts: Mapped[List["UserReceivedGift"]] = relationship(
        foreign_keys="UserReceivedGift.sender_id",
        back_populates="sender",
    )


# ─────────────────────────────────────────────────────────────
# Профиль студента
# ─────────────────────────────────────────────────────────────
class LeagueEvent(Base):
    __tablename__ = 'league_events'
    __table_args__ = (Index('ix_league_events_user_after', 'user_id', 'after'),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, 'sqlite'), primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, server_default=func.now())
    before: Mapped[float] = mapped_column(Float)
    after: Mapped[float] = mapped_column(Float)


class LeaguePrize(Base):
    """Immutable Moscow period ledger independent of account deletion."""
    __tablename__ = 'league_prizes'
    __table_args__ = (
        CheckConstraint("kind IN ('week', 'month')"),
        UniqueConstraint('kind', 'start', 'rank', name='uq_league_prize_rank'),
    )

    kind: Mapped[str] = mapped_column(String(5), primary_key=True)
    start: Mapped[date] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    rank: Mapped[int] = mapped_column(Integer)
    gain: Mapped[float] = mapped_column(Float)
    days: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    credits: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    superlikes: Mapped[int] = mapped_column(Integer, default=0, server_default='0')


class LeagueClose(Base):
    __tablename__ = 'league_closes'
    __table_args__ = (CheckConstraint("kind IN ('week', 'month')"),)

    kind: Mapped[str] = mapped_column(String(5), primary_key=True)
    start: Mapped[date] = mapped_column(primary_key=True)
    participants: Mapped[int] = mapped_column(Integer)


class Profile(Base):
    __tablename__ = "profiles"
    __table_args__ = (
        Index("idx_profiles_feed_active", "is_visible", "is_complete", "rating_score"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), unique=True)

    project_preferences: Mapped[Optional[dict]] = mapped_column(JSON(none_as_null=True), nullable=True)
    # Анкета (5 вопросов)
    name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)        # 1
    age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)              # Возраст студента (16–35)
    year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)             # 2 (1–6 курс)
    major: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)        # 3 (Институт/факультет)
    interest_ids: Mapped[Optional[List[int]]] = mapped_column(
        ARRAY(Integer).with_variant(JSON(none_as_null=True), "sqlite"), nullable=True
    )
    custom_interests: Mapped[Optional[str]] = mapped_column(Text, nullable=True)               # Кастомные интересы
    goal: Mapped[Optional[str]] = mapped_column(Text, nullable=True)                           # 5 (О себе / цель)
    # Пол и предпочтения (для Знакомств)
    gender: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)         # "male" / "female"
    target_gender: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # "female" / "male" / "all"

    # Фильтры поиска для ленты свайпов
    filter_min_age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=18)
    filter_max_age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=60)
    filter_min_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=1)
    filter_max_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=6)
    filter_major: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    filter_university_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("universities.id", ondelete="SET NULL"), nullable=True
    )
    filter_years: Mapped[Optional[str]] = mapped_column(String(11), nullable=True)  # «2,4»; NULL — прежний диапазон

    # Медиа — храним Telegram file_id (до 3 фото и 1 видео)
    avatar_file_id: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)  # Главное фото
    photos: Mapped[Optional[List[str]]] = mapped_column(
        ARRAY(String).with_variant(StringList(), "sqlite"), nullable=True, default=list
    )  # Telegram file_id и локальные URL в порядке галереи
    video_file_id: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)  # Видео (до 10MB)

    # Рейтинг
    rating_score: Mapped[float] = mapped_column(Float, default=0.0)

    # Видимость в топе
    is_visible: Mapped[bool] = mapped_column(Boolean, default=True)
    first_completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_complete: Mapped[bool] = mapped_column(Boolean, default=False)  # Анкета знакомств заполнена

    # Профессиональная анкета (Карьера)
    career_avatar_file_id: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)  # Деловое фото
    career_goal: Mapped[Optional[str]] = mapped_column(Text, nullable=True)                    # Карьерная цель / опыт
    career_skills: Mapped[Optional[List[int]]] = mapped_column(ARRAY(Integer), nullable=True)  # Навыки / стек (ID тегов)
    career_custom_skills: Mapped[Optional[str]] = mapped_column(Text, nullable=True)          # Свободные навыки
    career_portfolio_url: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)   # GitHub / Behance / Резюме
    career_work_format: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)      # Удалённо / Офис / Гибрид
    career_resume_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)       # MinIO/локальный путь PDF-резюме
    career_resume_filename: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)  # Оригинальное имя файла
    career_resume_uploaded_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    career_is_complete: Mapped[bool] = mapped_column(Boolean, default=False)                   # Анкета карьеры заполнена

    # Проектная анкета (Проекты и стартапы)
    project_role: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)     # "Фаундер", "Frontend-разработчик" и т.д.
    project_skills: Mapped[Optional[str]] = mapped_column(Text, nullable=True)         # Стек/навыки для проектов
    project_bio: Mapped[Optional[str]] = mapped_column(Text, nullable=True)            # О себе / проектный опыт
    project_is_complete: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="profile")


# ─────────────────────────────────────────────────────────────
# Проекты и стартапы студентов
# ─────────────────────────────────────────────────────────────
@event.listens_for(Profile, "before_insert")
@event.listens_for(Profile, "before_update")
def _stamp_first_completion(mapper, connection, profile):
    if profile.first_completed_at is not None:
        return
    history = inspect(profile).attrs.is_complete.history
    if profile.is_complete and history.has_changes():
        profile.first_completed_at = datetime.now(timezone.utc)


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        Index("idx_projects_active_created", "is_active", "created_at"),
        Index("idx_projects_stage", "stage"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    pitch: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    stage: Mapped[str] = mapped_column(String(50), default="idea", server_default="idea")  # "idea", "mvp", "launched", "hackathon"
    required_roles: Mapped[Optional[List[str]]] = mapped_column(ARRAY(String).with_variant(JSON, "sqlite"), nullable=True)  # ["Frontend", "Design"]
    conditions: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)  # "experience", "equity", "pet", "grant", "paid"
    demo_url: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    details: Mapped[Optional[dict]] = mapped_column(JSON(none_as_null=True), nullable=True)
    pitchdeck_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    cover_url: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="projects")
    swipes: Mapped[List["Swipe"]] = relationship(
        back_populates="project", foreign_keys="Swipe.to_project_id", cascade="all, delete-orphan"
    )


# ─────────────────────────────────────────────────────────────
# Email-токены верификации
# ─────────────────────────────────────────────────────────────
class EmailToken(Base):
    __tablename__ = "email_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    token: Mapped[str] = mapped_column(String(6), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used: Mapped[bool] = mapped_column(Boolean, default=False)

    user: Mapped["User"] = relationship(back_populates="email_tokens")


# ─────────────────────────────────────────────────────────────
# Достижения студента
# ─────────────────────────────────────────────────────────────
class Achievement(Base):
    __tablename__ = "achievements"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))

    type: Mapped[AchievementType] = mapped_column(Enum(AchievementType))
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    document_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)   # MinIO URL

    score: Mapped[float] = mapped_column(Float, default=0.0)  # Очки к рейтингу
    verified: Mapped[VerifiedStatus] = mapped_column(Enum(VerifiedStatus), default=VerifiedStatus.pending)
    verified_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("admins.id"), nullable=True)
    reject_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped["User"] = relationship(back_populates="achievements")


# ─────────────────────────────────────────────────────────────
# Свайпы
# ─────────────────────────────────────────────────────────────
class Swipe(Base):
    __tablename__ = "swipes"
    __table_args__ = (
        Index(
            "uq_swipe_pair_mode_user",
            "from_user_id",
            "to_user_id",
            "mode",
            unique=True,
            postgresql_where=text("to_project_id IS NULL"),
            sqlite_where=text("to_project_id IS NULL"),
        ),
        Index(
            "uq_project_participants",
            "from_user_id",
            "to_user_id",
            "to_project_id",
            unique=True,
            postgresql_where=text("to_project_id IS NOT NULL"),
            sqlite_where=text("to_project_id IS NOT NULL"),
        ),
        Index("idx_swipes_to_user_action", "to_user_id", "action"),
        Index("idx_swipes_from_user_action", "from_user_id", "action"),
        Index("idx_swipes_viewer_mode_action_created", "from_user_id", "mode", "action", "created_at"),
        Index("idx_swipes_target_mode_action", "to_user_id", "mode", "action"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    from_user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    to_user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    to_project_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    mode: Mapped[ModeEnum] = mapped_column(Enum(ModeEnum), default=ModeEnum.dating, server_default="dating", nullable=False)
    action: Mapped[SwipeAction] = mapped_column(Enum(SwipeAction))
    # Only meaningful for skip; pre-migration skips count as the first pass.
    skip_count: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    from_user: Mapped["User"] = relationship(foreign_keys=[from_user_id], back_populates="swipes_given")
    to_user: Mapped["User"] = relationship(foreign_keys=[to_user_id], back_populates="swipes_received")
    project: Mapped[Optional["Project"]] = relationship(foreign_keys=[to_project_id], back_populates="swipes")


# ─────────────────────────────────────────────────────────────
# Мэтчи
# ─────────────────────────────────────────────────────────────
class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        Index("idx_matches_users_1_2", "user1_id", "user2_id"),
        Index("idx_matches_users_2_1", "user2_id", "user1_id"),
        Index("idx_matches_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user1_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    user2_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    mode: Mapped[ModeEnum] = mapped_column(Enum(ModeEnum))
    user1_tg_approved: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    user2_tg_approved: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    tg_unlocked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    project: Mapped[Optional["Project"]] = relationship(foreign_keys=[project_id])

    @property
    def is_tg_unlocked(self) -> bool:
        return bool(self.user1_tg_approved and self.user2_tg_approved)

    messages: Mapped[List["ChatMessage"]] = relationship(
        back_populates="match", cascade="all, delete-orphan", order_by="ChatMessage.created_at"
    )


# ─────────────────────────────────────────────────────────────
# Сообщения внутреннего чата (мессенджер мэтчей)
# ─────────────────────────────────────────────────────────────
class ProjectApplication(Base):
    __tablename__ = "project_applications"
    __table_args__ = (
        UniqueConstraint("project_id", "candidate_id", name="uq_project_application_candidate"),
        Index("idx_application_queue", "project_id", "status", "role"),
        Index("idx_application_candidate", "candidate_id", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    candidate_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(100))
    message: Mapped[str] = mapped_column(Text, default="")
    share_career: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    share_portfolio: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(String(20))
    match_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("matches.id", ondelete="SET NULL"), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ProjectApplicationHistory(Base):
    __tablename__ = "project_application_history"
    __table_args__ = (UniqueConstraint("application_id", "status", name="uq_application_history_step"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_applications.id", ondelete="CASCADE"))
    actor_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    previous_status: Mapped[Optional[str]] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    client_message_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    reply_to_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    edited_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reactions: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    media_type: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    media_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    delivered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        Index('uq_chat_client', 'match_id', 'sender_id', 'client_message_id', unique=True),
        Index('ix_chat_cursor', 'match_id', 'created_at', 'id'),
        Index('ix_chat_unread', 'match_id', 'is_read', 'sender_id'),
        Index("idx_chat_messages_match_created", "match_id", "created_at"),
        Index("idx_chat_messages_unread", "match_id", "sender_id", "is_read"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False)
    sender_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    msg_type: Mapped[str] = mapped_column(String(20), default="text", server_default="text")  # "text", "system", "tg_request", "tg_approved"
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    match: Mapped["Match"] = relationship(back_populates="messages")
    sender: Mapped["User"] = relationship()


# ─────────────────────────────────────────────────────────────
# Администраторы (модераторы)
# ─────────────────────────────────────────────────────────────
class Admin(Base):
    __tablename__ = "admins"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    login: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[AdminRole] = mapped_column(Enum(AdminRole), default=AdminRole.moderator)
    tg_user_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)  # Для 2FA
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ─────────────────────────────────────────────────────────────
# Работодатели / HR
# ─────────────────────────────────────────────────────────────
class Employer(Base):
    __tablename__ = "employers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_name: Mapped[str] = mapped_column(String(100), nullable=False)
    login: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("admins.id"), nullable=True)
    company_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    vacancies_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tg_contact: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    website: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    max_active_vacancies: Mapped[int] = mapped_column(Integer, default=3, server_default="3", nullable=False)
    daily_likes_limit: Mapped[int] = mapped_column(Integer, default=30, server_default="30", nullable=False)
    bonus_likes_today: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    bonus_likes_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    tariff_name: Mapped[str] = mapped_column(String(30), default="free", server_default="free", nullable=False)
    tariff_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    logo_url: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    profile_accesses: Mapped[List["EmployerProfileAccess"]] = relationship(back_populates="employer")
    requests: Mapped[List["EmployerRequest"]] = relationship(back_populates="employer", cascade="all, delete-orphan")
    recruiters: Mapped[List["EmployerRecruiter"]] = relationship(back_populates="employer", cascade="all, delete-orphan")
    invite_tokens: Mapped[List["EmployerInviteToken"]] = relationship(back_populates="employer", cascade="all, delete-orphan")
    vacancies: Mapped[List["Vacancy"]] = relationship(back_populates="employer", cascade="all, delete-orphan")
    vacancy_matches: Mapped[List["VacancyMatch"]] = relationship(back_populates="employer", cascade="all, delete-orphan")
    payments_b2b: Mapped[List["EmployerPayment"]] = relationship(back_populates="employer", cascade="all, delete-orphan")


# ─────────────────────────────────────────────────────────────
# Доступ работодателя к анкетам
# ─────────────────────────────────────────────────────────────
class EmployerProfileAccess(Base):
    __tablename__ = "employer_profile_access"
    __table_args__ = (
        Index(
            "uq_epa_legacy_pair",
            "employer_id",
            "profile_id",
            unique=True,
            postgresql_where=text("vacancy_id IS NULL"),
            sqlite_where=text("vacancy_id IS NULL"),
        ),
        Index(
            "uq_epa_vacancy_pair",
            "employer_id",
            "profile_id",
            "vacancy_id",
            unique=True,
            postgresql_where=text("vacancy_id IS NOT NULL"),
            sqlite_where=text("vacancy_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employer_id: Mapped[int] = mapped_column(Integer, ForeignKey("employers.id"))
    profile_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("profiles.id"))
    vacancy_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vacancies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    vacancy_match_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vacancy_matches.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source: Mapped[str] = mapped_column(String(20), default="admin_grant", server_default="admin_grant", nullable=False)
    granted_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("admins.id"), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # Пометка от модератора ("Стажировка 2025")
    status: Mapped[str] = mapped_column(String(20), default="new", server_default="new")  # "new", "screening", "interview", "offer", "hired", "archived", "rejected", "suitable", "active"
    hr_comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # Личная заметка HR
    hr_rating: Mapped[Optional[int]] = mapped_column(Integer, default=0, server_default="0", nullable=True)  # Оценка 1-5 звезд
    hr_recommendation: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)  # "strong_yes", "yes", "neutral", "no"
    hr_tags: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # Плюсы/минусы через запятую
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    viewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    employer: Mapped["Employer"] = relationship(back_populates="profile_accesses")
    profile: Mapped["Profile"] = relationship()
    vacancy: Mapped[Optional["Vacancy"]] = relationship(foreign_keys=[vacancy_id])
    vacancy_match: Mapped[Optional["VacancyMatch"]] = relationship(foreign_keys=[vacancy_match_id])


# ─────────────────────────────────────────────────────────────
# Заявки работодателей на подбор студентов
# ─────────────────────────────────────────────────────────────
class EmployerRequest(Base):
    __tablename__ = "employer_requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employer_id: Mapped[int] = mapped_column(Integer, ForeignKey("employers.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(255), nullable=False)  # "Стажер Python / Аналитик данных"
    direction: Mapped[str] = mapped_column(String(100), default="IT / Разработка")  # Направление
    skills_required: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # "Python, SQL, Django/FastAPI"
    work_format: Mapped[str] = mapped_column(String(50), default="Любой")  # "Удаленно", "Офис", "Гибрид"
    candidates_count: Mapped[int] = mapped_column(Integer, default=5)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="pending")  # "pending", "in_progress", "completed", "rejected"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), onupdate=func.now())

    employer: Mapped["Employer"] = relationship(back_populates="requests")


# ─────────────────────────────────────────────────────────────
# Платежи (ЮКасса)
# ─────────────────────────────────────────────────────────────
class ShopReceipt(Base):
    __tablename__ = 'shop_receipts'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    code: Mapped[str] = mapped_column(String(50))
    price: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InviteCode(Base):
    __tablename__ = 'invite_codes'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    code: Mapped[str] = mapped_column(String(27), unique=True)


class PartnerApplication(Base):
    __tablename__ = 'partner_applications'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    campus: Mapped[int] = mapped_column(ForeignKey('universities.id'))
    plan: Mapped[str] = mapped_column(String(600))
    status: Mapped[str] = mapped_column(String(16), default='pending', index=True)
    submitted: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    reviewer: Mapped[Optional[int]] = mapped_column(ForeignKey('admins.id', ondelete='SET NULL'))
    reason: Mapped[Optional[str]] = mapped_column(String(300))


class GrowthPartner(Base):
    __tablename__ = 'growth_partners'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    enabled: Mapped[bool] = mapped_column(default=True)


class GrowthReferral(Base):
    __tablename__ = 'growth_referrals'
    __table_args__ = (CheckConstraint('buyer_id <> partner_id'),)
    buyer_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey('growth_partners.user_id'), index=True)
    joined: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    activated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class GrowthDay(Base):
    __tablename__ = 'growth_days'
    buyer_id: Mapped[int] = mapped_column(ForeignKey('growth_referrals.buyer_id'), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), primary_key=True)


class ShadowPayout(Base):
    __tablename__ = 'growth_shadow_payouts'
    __table_args__ = (
        CheckConstraint("amount > 0 AND status IN ('pending','confirmed','rejected')"),
        Index('uq_shadow_pending', 'partner_id', unique=True,
              postgresql_where=text("status='pending'"), sqlite_where=text("status='pending'")),
        UniqueConstraint('partner_id', 'request_id'),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    partner_id: Mapped[int] = mapped_column(ForeignKey('growth_partners.user_id'))
    amount: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(12), default='pending')
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    reviewer: Mapped[Optional[int]] = mapped_column(ForeignKey('admins.id', ondelete='SET NULL'))


class GrowthEntry(Base):
    # Simulation only. A cumulative refund of zero is the original settlement.
    __tablename__ = 'growth_shadow_entries'
    __table_args__ = (CheckConstraint('gross > 0 AND refunded BETWEEN 0 AND gross'),
                      CheckConstraint('percent IN (15,17,20,22,25)'),
                      CheckConstraint('(refunded=0 AND delta>=0) OR (refunded>0 AND delta<=0)'))
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('payments.id'), primary_key=True)
    refunded: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    partner_id: Mapped[int] = mapped_column(ForeignKey('growth_partners.user_id'), index=True)
    gross: Mapped[int] = mapped_column(BigInteger)
    delta: Mapped[int] = mapped_column(BigInteger)
    percent: Mapped[int]
    paid: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (Index('uq_payment_request', 'user_id', 'request_id', unique=True),)
    request_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    snapshot: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    checkout_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    yookassa_payment_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, unique=True)
    product: Mapped[PaymentProduct] = mapped_column(Enum(PaymentProduct))
    product_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    amount_rub: Mapped[float] = mapped_column(Numeric(10, 2))
    status: Mapped[PaymentStatus] = mapped_column(Enum(PaymentStatus), default=PaymentStatus.pending)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="payments")


# ─────────────────────────────────────────────────────────────
# Жалобы
# ─────────────────────────────────────────────────────────────
class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        UniqueConstraint("reporter_id", "reported_id", name="uq_report_pair"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    reporter_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    reported_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[ReportStatus] = mapped_column(Enum(ReportStatus), default=ReportStatus.pending)
    resolved_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("admins.id"), nullable=True)
    resolution_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    reporter: Mapped["User"] = relationship(foreign_keys=[reporter_id])
    reported: Mapped["User"] = relationship(foreign_keys=[reported_id])


# ─────────────────────────────────────────────────────────────
# История рассылок
# ─────────────────────────────────────────────────────────────
class BroadcastLog(Base):
    __tablename__ = "broadcast_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    admin_id: Mapped[int] = mapped_column(Integer, ForeignKey("admins.id"))
    text: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[str] = mapped_column(String(50), nullable=False)  # all/verified/career/dating/custom
    target_filters: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON с параметрами фильтрации
    photo_url: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    button_text: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    button_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    scheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="completed")  # completed, pending, processing, cancelled, failed
    sent_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ─────────────────────────────────────────────────────────────
# Запросы на выгрузку персональных данных (ФЗ-152)
# ─────────────────────────────────────────────────────────────
class DataExportRequest(Base):
    __tablename__ = "data_export_requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    status: Mapped[ExportStatus] = mapped_column(Enum(ExportStatus), default=ExportStatus.pending)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship()


# ─────────────────────────────────────────────────────────────
# Журнал аудита действий администраторов
# ─────────────────────────────────────────────────────────────
class AdminAuditLog(Base):
    __tablename__ = "admin_audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    admin_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("admins.id", ondelete="SET NULL"), nullable=True)
    admin_login: Mapped[str] = mapped_column(String(100), default="system")
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    target_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    target_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    admin: Mapped[Optional["Admin"]] = relationship()


# ─────────────────────────────────────────────────────────────
# Промокоды
# ─────────────────────────────────────────────────────────────
class PromoCode(Base):
    __tablename__ = "promo_codes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    reward_type: Mapped[str] = mapped_column(String(30), nullable=False)  # "superlikes", "boost", "rating"
    reward_value: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_activations: Mapped[int] = mapped_column(Integer, default=0)  # 0 = безлимитно
    activations_count: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    activations: Mapped[List["PromoActivation"]] = relationship(back_populates="promo", cascade="all, delete-orphan")


class PromoActivation(Base):
    __tablename__ = "promo_activations"
    __table_args__ = (
        UniqueConstraint("user_id", "promo_id", name="uq_user_promo"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    promo_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("promo_codes.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    activated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    promo: Mapped["PromoCode"] = relationship(back_populates="activations")
    user: Mapped["User"] = relationship()


# ─────────────────────────────────────────────────────────────
# Динамические системные настройки платформы
# ─────────────────────────────────────────────────────────────
class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# ─────────────────────────────────────────────────────────────
# Настройки приватности пользователя
# ─────────────────────────────────────────────────────────────
class UserPrivacy(Base):
    __tablename__ = "user_privacy_settings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)

    # Видимость статуса онлайн: "all" (видят все) | "matches" (только взаимные мэтчи) | "nobody" (никто)
    online_visibility: Mapped[str] = mapped_column(String(20), default="all", server_default="all")

    # Кто может писать сообщения: "matches" (все мэтчи) | "verified_only" (только верифицированные мэтчи) | "nobody" (запрет)
    message_permission: Mapped[str] = mapped_column(String(20), default="matches", server_default="matches")

    # Доступ работодателей (HR) к просмотру анкеты
    allow_employer_access: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    # Скрытие личных данных в карточке/анкете
    hide_age: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    hide_course: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    hide_email: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    # Список идентификаторов/file_id фотографий (кроме главного), скрытых до взаимного мэтча
    private_photos: Mapped[Optional[List[str]]] = mapped_column(
        ARRAY(String).with_variant(StringList(), "sqlite"), nullable=True, default=list
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user: Mapped["User"] = relationship(back_populates="privacy")


# ─────────────────────────────────────────────────────────────
# Служба поддержки (Support Deck)
# ─────────────────────────────────────────────────────────────
class SupportTicket(Base):
    __tablename__ = "support_tickets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(50), default="other")  # bug, feature, question, account, other
    subject: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    screenshot_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    device_info: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON-строка с телеметрией
    status: Mapped[TicketStatus] = mapped_column(Enum(TicketStatus), default=TicketStatus.open, index=True)
    admin_reply: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("admins.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="support_tickets")
    admin: Mapped[Optional["Admin"]] = relationship()


# ─────────────────────────────────────────────────────────────
# Внутренняя экономика: Каталог товаров магазина
# ─────────────────────────────────────────────────────────────
class ShopItem(Base):
    __tablename__ = "shop_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(30), default="consumable", index=True)  # consumable, insurance, subscription, cosmetic
    price_credits: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    price_rub: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    icon: Mapped[str] = mapped_column(String(20), default="🛍")
    bonus_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)  # superlike, rewind, boost, freeze, premium, frame
    bonus_value: Mapped[int] = mapped_column(Integer, default=1)
    duration_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ─────────────────────────────────────────────────────────────
# Внутренняя экономика: История транзакций («Зачёты» 🎓)
# ─────────────────────────────────────────────────────────────
class AcademyEvent(Base):
    __tablename__ = 'academy_events'
    __table_args__ = (UniqueConstraint('user_id', 'event_key', name='uq_academy_event'),
                      Index('ix_academy_kind_time', 'kind', 'created_at'),
                      Index('ix_academy_user_time', 'user_id', 'created_at'))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'))
    event_key: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    kind: Mapped[str] = mapped_column(String(32))
    step: Mapped[str] = mapped_column(String(32), default='')
    channel: Mapped[str] = mapped_column(String(12), default='mini')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AcademyGuide(Base):
    __tablename__ = 'academy_guide'
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True, autoincrement=False)
    positions: Mapped[dict] = mapped_column(JSON, server_default='{}')
    seen: Mapped[List[str]] = mapped_column(JSON, server_default='[]')


class AcademyProgress(Base):
    __tablename__ = 'academy_progress'

    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True, autoincrement=False)
    step: Mapped[str] = mapped_column(String(24), server_default='welcome')
    goals: Mapped[List[str]] = mapped_column(JSON, server_default='[]')
    completed: Mapped[List[int]] = mapped_column(JSON, server_default='[]')
    paid: Mapped[List[int]] = mapped_column(JSON, server_default='[]')
    skipped: Mapped[bool] = mapped_column(Boolean, server_default=text('false'))
    premium_granted: Mapped[bool] = mapped_column(Boolean, server_default=text('false'))


class EconomyTransaction(Base):
    __tablename__ = "economy_transactions"
    __table_args__ = (
        Index("idx_econ_tx_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)  # +/- сумма зачётов
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)
    tx_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)  # streak, quest, onboarding, referral, purchase, refund, donate, admin
    reference_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)

    user: Mapped["User"] = relationship(back_populates="economy_transactions")


# ─────────────────────────────────────────────────────────────
# Внутренняя экономика: Ежедневные задания (Дейлики)
# ─────────────────────────────────────────────────────────────
class UserDailyQuest(Base):
    __tablename__ = "user_daily_quests"
    __table_args__ = (
        UniqueConstraint("user_id", "quest_date", "quest_key", name="uq_user_daily_quest"),
        Index("idx_daily_quests_user_date", "user_id", "quest_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    quest_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    quest_key: Mapped[str] = mapped_column(String(50), nullable=False)  # swipes_15, likes_5, chat_1
    current_progress: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    target_progress: Mapped[int] = mapped_column(Integer, default=1)
    reward_credits: Mapped[int] = mapped_column(Integer, default=10)
    is_claimed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="daily_quests")


# ─────────────────────────────────────────────────────────────
# Внутренняя экономика: Инвентарь и купленные предметы
# ─────────────────────────────────────────────────────────────
class UserInventoryItem(Base):
    __tablename__ = "user_inventory"
    __table_args__ = (
        Index("idx_inventory_user_code", "user_id", "item_code"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    item_code: Mapped[str] = mapped_column(String(50), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_equipped: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped["User"] = relationship(back_populates="inventory")


# ─────────────────────────────────────────────────────────────
# Внутренняя экономика: Постоянные общие задания (Ачивки)
# ─────────────────────────────────────────────────────────────
class UserPermanentQuest(Base):
    __tablename__ = "user_permanent_quests"
    __table_args__ = (
        UniqueConstraint("user_id", "quest_key", name="uq_user_permanent_quest"),
        Index("idx_perm_quests_user", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    quest_key: Mapped[str] = mapped_column(String(50), nullable=False)
    current_progress: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    target_progress: Mapped[int] = mapped_column(Integer, default=1)
    reward_credits: Mapped[int] = mapped_column(Integer, default=50)
    reward_badge: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    is_claimed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="permanent_quests")


# ─────────────────────────────────────────────────────────────
# Студенческие подарки и знаки внимания
# ─────────────────────────────────────────────────────────────
class UserReceivedGift(Base):
    __tablename__ = "user_received_gifts"
    __table_args__ = (
        Index("idx_gifts_recipient_created", "recipient_id", "created_at"),
        Index("idx_gifts_sender_created", "sender_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sender_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    recipient_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    gift_code: Mapped[str] = mapped_column(String(50), nullable=False)
    gift_title: Mapped[str] = mapped_column(String(100), nullable=False)
    gift_icon: Mapped[str] = mapped_column(String(20), nullable=False)
    message: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    is_anonymous: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    sender: Mapped[Optional["User"]] = relationship(foreign_keys=[sender_id], back_populates="sent_gifts")
    recipient: Mapped["User"] = relationship(foreign_keys=[recipient_id], back_populates="received_gifts")


# ─────────────────────────────────────────────────────────────
# HR-рекрутеры и инвайт-токены (R1: Вакансии ↔ Соискатели)
# ─────────────────────────────────────────────────────────────
class EmployerRecruiter(Base):
    __tablename__ = "employer_recruiters"
    __table_args__ = (
        UniqueConstraint("employer_id", "tg_user_id", name="uq_employer_recruiter_pair"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employer_id: Mapped[int] = mapped_column(Integer, ForeignKey("employers.id", ondelete="CASCADE"), index=True)
    tg_user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    role: Mapped[str] = mapped_column(String(30), default="recruiter", server_default="recruiter", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    linked_via: Mapped[str] = mapped_column(String(20), default="invite", server_default="invite", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    employer: Mapped["Employer"] = relationship(back_populates="recruiters")
    user: Mapped["User"] = relationship()


class EmployerInviteToken(Base):
    __tablename__ = "employer_invite_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employer_id: Mapped[int] = mapped_column(Integer, ForeignKey("employers.id", ondelete="CASCADE"), index=True)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    created_by_admin_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("admins.id", ondelete="SET NULL"), nullable=True
    )
    max_uses: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    uses_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    employer: Mapped["Employer"] = relationship(back_populates="invite_tokens")
    created_by_admin: Mapped[Optional["Admin"]] = relationship()


# ─────────────────────────────────────────────────────────────
# Вакансии HR
# ─────────────────────────────────────────────────────────────
class Vacancy(Base):
    __tablename__ = "vacancies"
    __table_args__ = (
        Index("idx_vacancies_status_published", "status", "published_at"),
        Index("idx_vacancies_employer_status", "employer_id", "status"),
        Index("idx_vacancies_filters", "direction", "work_format", "employment_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employer_id: Mapped[int] = mapped_column(Integer, ForeignKey("employers.id", ondelete="CASCADE"), index=True)
    responsible_recruiter_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employer_recruiters.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    direction: Mapped[str] = mapped_column(String(50), default="it", server_default="it", nullable=False)
    employment_type: Mapped[str] = mapped_column(String(30), default="internship", server_default="internship", nullable=False)
    work_format: Mapped[str] = mapped_column(String(30), default="remote", server_default="remote", nullable=False)
    city: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    salary_min: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    salary_max: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_paid: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    salary_comment: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    required_skills: Mapped[List[str]] = mapped_column(StringList(), default=list, nullable=False)
    target_min_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    target_max_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    short_pitch: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active", index=True, nullable=False)
    moderation_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    employer: Mapped["Employer"] = relationship(back_populates="vacancies")
    responsible_recruiter: Mapped[Optional["EmployerRecruiter"]] = relationship()
    swipes: Mapped[List["VacancySwipe"]] = relationship(back_populates="vacancy", cascade="all, delete-orphan")
    matches: Mapped[List["VacancyMatch"]] = relationship(back_populates="vacancy", cascade="all, delete-orphan")
    reports: Mapped[List["VacancyReport"]] = relationship(back_populates="vacancy", cascade="all, delete-orphan")


# ─────────────────────────────────────────────────────────────
# Свайпы (Вакансия ↔ Кандидат)
# ─────────────────────────────────────────────────────────────
class VacancySwipe(Base):
    __tablename__ = "vacancy_swipes"
    __table_args__ = (
        UniqueConstraint("vacancy_id", "candidate_user_id", "actor_side", name="uq_vacancy_swipe_side"),
        Index("idx_vswipe_hr_quota", "employer_id", "actor_side", "action", "created_at"),
        Index("idx_vswipe_cand_quota", "candidate_user_id", "actor_side", "action", "is_response_to_incoming", "created_at"),
        Index("idx_vswipe_incoming_hr", "vacancy_id", "actor_side", "action", "created_at"),
        Index("idx_vswipe_incoming_cand", "candidate_user_id", "actor_side", "action", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    vacancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("vacancies.id", ondelete="CASCADE"), index=True)
    employer_id: Mapped[int] = mapped_column(Integer, ForeignKey("employers.id", ondelete="CASCADE"), index=True)
    candidate_user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    actor_side: Mapped[str] = mapped_column(String(15), nullable=False)  # "candidate" | "hr"
    actor_recruiter_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employer_recruiters.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(15), nullable=False)  # "like" | "skip"
    comment: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    is_response_to_incoming: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    vacancy: Mapped["Vacancy"] = relationship(back_populates="swipes")
    employer: Mapped["Employer"] = relationship()
    candidate: Mapped["User"] = relationship()
    actor_recruiter: Mapped[Optional["EmployerRecruiter"]] = relationship()


# ─────────────────────────────────────────────────────────────
# Взаимные мэтчи по вакансиям
# ─────────────────────────────────────────────────────────────
class VacancyMatch(Base):
    __tablename__ = "vacancy_matches"
    __table_args__ = (
        UniqueConstraint("vacancy_id", "candidate_user_id", name="uq_vacancy_match_pair"),
        Index("idx_vmatch_emp_created", "employer_id", "created_at"),
        Index("idx_vmatch_cand_created", "candidate_user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    vacancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("vacancies.id", ondelete="CASCADE"), index=True)
    employer_id: Mapped[int] = mapped_column(Integer, ForeignKey("employers.id", ondelete="CASCADE"), index=True)
    candidate_user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    candidate_tg_approved: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    hr_tg_approved: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    tg_unlocked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def is_tg_unlocked(self) -> bool:
        return bool(self.candidate_tg_approved and self.hr_tg_approved)

    vacancy: Mapped["Vacancy"] = relationship(back_populates="matches")
    employer: Mapped["Employer"] = relationship(back_populates="vacancy_matches")
    candidate_user: Mapped["User"] = relationship()
    messages: Mapped[List["VacancyChatMessage"]] = relationship(
        back_populates="match", cascade="all, delete-orphan", order_by="VacancyChatMessage.created_at"
    )


# ─────────────────────────────────────────────────────────────
# Сообщения чата по вакансиям
# ─────────────────────────────────────────────────────────────
class VacancyChatMessage(Base):
    __tablename__ = "vacancy_chat_messages"
    __table_args__ = (
        Index("idx_vchat_match_created", "match_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("vacancy_matches.id", ondelete="CASCADE"), index=True)
    sender_side: Mapped[str] = mapped_column(String(15), nullable=False)  # "candidate" | "hr" | "system"
    sender_user_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    sender_recruiter_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employer_recruiters.id", ondelete="SET NULL"), nullable=True
    )
    sender_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    msg_type: Mapped[str] = mapped_column(String(20), default="text", server_default="text", nullable=False)
    is_read_by_candidate: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    is_read_by_hr: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    match: Mapped["VacancyMatch"] = relationship(back_populates="messages")
    sender_user: Mapped[Optional["User"]] = relationship()
    sender_recruiter: Mapped[Optional["EmployerRecruiter"]] = relationship()


# ─────────────────────────────────────────────────────────────
# Жалобы на вакансии
# ─────────────────────────────────────────────────────────────
class VacancyReport(Base):
    __tablename__ = "vacancy_reports"
    __table_args__ = (
        UniqueConstraint("vacancy_id", "reporter_user_id", name="uq_vacancy_report_pair"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    vacancy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("vacancies.id", ondelete="CASCADE"), index=True)
    reporter_user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[ReportStatus] = mapped_column(
        Enum(ReportStatus), default=ReportStatus.pending, server_default="pending", index=True, nullable=False
    )
    resolved_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("admins.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    vacancy: Mapped["Vacancy"] = relationship(back_populates="reports")
    reporter: Mapped["User"] = relationship()
    resolver: Mapped[Optional["Admin"]] = relationship()


# ─────────────────────────────────────────────────────────────
# Заявки на саморегистрацию компаний / HR
# ─────────────────────────────────────────────────────────────
class EmployerRegistrationRequest(Base):
    __tablename__ = "employer_registration_requests"
    __table_args__ = (
        Index("idx_emp_reg_status_created", "status", "created_at"),
        Index("idx_emp_reg_login", "desired_login"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    inn: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    website: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    company_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    contact_name: Mapped[str] = mapped_column(String(100), nullable=False)
    contact_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    tg_contact: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    desired_login: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    applicant_tg_user_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source: Mapped[str] = mapped_column(String(20), default="web", server_default="web", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending", index=True, nullable=False)
    moderation_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reviewed_by_admin_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("admins.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_employer_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("employers.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    applicant_user: Mapped[Optional["User"]] = relationship()
    reviewed_by_admin: Mapped[Optional["Admin"]] = relationship()
    created_employer: Mapped[Optional["Employer"]] = relationship()


# ─────────────────────────────────────────────────────────────
# B2B-платежи работодателей (ЮКасса)
# ─────────────────────────────────────────────────────────────
class EmployerPayment(Base):
    __tablename__ = "employer_payments"
    __table_args__ = (
        Index("idx_emp_pay_employer_created", "employer_id", "created_at"),
        Index("uq_emp_pay_yk_id", "yookassa_payment_id", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("employers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    initiated_by_recruiter_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employer_recruiters.id", ondelete="SET NULL"), nullable=True
    )
    yookassa_payment_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    tariff_code: Mapped[str] = mapped_column(String(50), nullable=False)
    tariff_type: Mapped[str] = mapped_column(String(20), default="subscription", server_default="subscription", nullable=False)
    tariff_title: Mapped[str] = mapped_column(String(120), nullable=False)
    amount_rub: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    duration_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    granted_max_vacancies: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    granted_daily_likes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    granted_bonus_likes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    previous_snapshot_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus), default=PaymentStatus.pending, server_default="pending", nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), onupdate=func.now())
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    employer: Mapped["Employer"] = relationship(back_populates="payments_b2b")
    initiated_by_recruiter: Mapped[Optional["EmployerRecruiter"]] = relationship()






class DeckDelivery(Base):
    """Unique candidate delivered to a viewer, not a confirmed screen view."""
    __tablename__ = 'deck_deliveries'
    viewer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), primary_key=True)
    candidate_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    __table_args__ = (Index('ix_deck_reach', 'candidate_id', 'mode'),)


class CardView(Base):
    __tablename__ = 'card_views'
    __table_args__ = (Index('ix_card_views_mode_time', 'mode', 'seen_at'),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    viewer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'))
    candidate_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'))
    mode: Mapped[str] = mapped_column(String(16))
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FirstMatch(Base):
    __tablename__ = 'first_matches'
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), primary_key=True)
    matched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


@event.listens_for(Match, 'after_insert')
def _first_match(mapper, connection, match):
    if match.project_id or match.mode not in (ModeEnum.dating, ModeEnum.career):
        return
    if connection.dialect.name == 'sqlite':
        from sqlalchemy.dialects.sqlite import insert
    else:
        from sqlalchemy.dialects.postgresql import insert
    stamp = match.created_at or datetime.now(timezone.utc)
    for uid in sorted({match.user1_id, match.user2_id}):
        stmt = insert(FirstMatch).values(user_id=uid, mode=ModeEnum(match.mode).value, matched_at=stamp)
        connection.execute(stmt.on_conflict_do_update(index_elements=['user_id', 'mode'],
            set_={'matched_at': stamp}, where=FirstMatch.matched_at > stamp))


class StudentProof(Base):
    """Private pending applications; remove proof bytes on moderation."""
    __tablename__ = 'student_proofs'
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), unique=True)
    university_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    ext: Mapped[str] = mapped_column(String(4))
    content: Mapped[bytes] = mapped_column(deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProjectExposure(Base):
    __tablename__ = 'project_exposures'
    __table_args__ = (Index('ix_project_sent', 'project_id', 'sent_at'),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('projects.id', ondelete='CASCADE'))
    viewer: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    source: Mapped[str] = mapped_column(String(12))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    viewed: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    opened: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    saved: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class ScoutConsent(Base):
    __tablename__ = 'scout_consent'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    token: Mapped[Optional[str]] = mapped_column(String(24), unique=True)


class ScoutInvite(Base):
    __tablename__ = 'scout_invites'
    __table_args__ = (Index('ix_scout_owner_time', 'owner', 'created_at'), Index('ix_scout_target', 'candidate', 'status'))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    candidate: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey('projects.id', ondelete='SET NULL'))
    role: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AlertCenter(Base):
    __tablename__ = 'alert_center'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    oldest: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_sent: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    next_due: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), index=True)


class ProjectNoticeSettings(Base):
    __tablename__ = 'project_notice_settings'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    last_sent: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    checked: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    next_due: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), index=True)


class ProjectNotice(Base):
    __tablename__ = 'project_notices'
    __table_args__ = (Index('ix_pn_pending','user_id','handled','created'),)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    event: Mapped[str] = mapped_column(String(150), primary_key=True)
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey('projects.id', ondelete='CASCADE'))
    kind: Mapped[str] = mapped_column(String(28))
    payload: Mapped[dict] = mapped_column(JSON)
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    handled: Mapped[bool] = mapped_column(Boolean, default=False)


class ProjectBoost(Base):
    __tablename__ = 'project_boosts'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    plan: Mapped[str] = mapped_column(String(12))
    started: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    cost: Mapped[int] = mapped_column(Integer)


class ProjectLink(Base):
    __tablename__ = 'project_links'
    __table_args__ = (UniqueConstraint('sender', 'target', name='uq_project_link_sender_target'),)
    token: Mapped[str] = mapped_column(String(32), primary_key=True)
    sender: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    target: Mapped[str] = mapped_column(String(36))


class ProjectReputationOptIn(Base):
    __tablename__ = 'project_reputation_optin'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)


class ProjectReview(Base):
    __tablename__ = 'project_reviews'
    __table_args__ = (UniqueConstraint('project_id', 'author', 'recipient', name='uq_project_peer_review'),
                      Index('ix_review_recipient', 'recipient', 'status'), Index('ix_review_queue', 'status', 'created'))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('projects.id', ondelete='CASCADE'))
    author: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    recipient: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    score: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(String(400))
    status: Mapped[str] = mapped_column(String(12), default='pending')
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProjectRepresentative(Base):
    __tablename__ = 'project_representatives'
    __table_args__ = (
        UniqueConstraint('user_id', 'employer_id', name='uq_project_company_rep'),
        UniqueConstraint('user_id', 'university_id', name='uq_project_uni_rep'),
        CheckConstraint('(employer_id IS NULL) <> (university_id IS NULL)', name='ck_project_rep_org'),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    employer_id: Mapped[Optional[int]] = mapped_column(ForeignKey('employers.id', ondelete='CASCADE'), index=True)
    university_id: Mapped[Optional[int]] = mapped_column(ForeignKey('universities.id', ondelete='CASCADE'), index=True)
    role: Mapped[str] = mapped_column(String(12))


class ProjectAffiliation(Base):
    __tablename__ = 'project_affiliations'
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('projects.id', ondelete='CASCADE'), unique=True)
    representative_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('project_representatives.id', ondelete='CASCADE'), index=True)
    status: Mapped[str] = mapped_column(String(12), default='pending')
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class WheelWin(Base):
    __tablename__ = 'wheel_wins'
    __table_args__ = (Index('ix_wins_user_id','user_id','id'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    code: Mapped[str] = mapped_column(String(50))
    title: Mapped[str] = mapped_column(String(150))
    cost: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MarketEvent(Base):
    __tablename__ = 'market_events'
    __table_args__ = (
        Index('uq_market_touch', 'user_id', 'visit', 'stage', 'code', 'source', unique=True,
              postgresql_where=text('request_id IS NULL'), sqlite_where=text('request_id IS NULL')),
        UniqueConstraint('user_id', 'request_id', name='uq_market_request'),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    visit: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    stage: Mapped[str] = mapped_column(String(16))
    code: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(16))
    request_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class DiscoverySettings(Base):
    __tablename__ = 'discovery_settings'
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    dating: Mapped[bool] = mapped_column(Boolean, default=True)
    career: Mapped[bool] = mapped_column(Boolean, default=True)
    projects: Mapped[bool] = mapped_column(Boolean, default=True)
    employers: Mapped[bool] = mapped_column(Boolean, default=True)
    indefinite: Mapped[bool] = mapped_column(Boolean, default=False)
    until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
