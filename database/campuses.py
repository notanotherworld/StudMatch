"""Единые правила выбора вуза и поиска людей в Telegram и Mini App."""

from collections.abc import Iterable

from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import Profile, University, User, UserPrivacy


def aliases_for(school: University) -> list[str]:
    return [s.strip() for s in (school.aliases or "").split(",") if s.strip()]


def _fold(text: str) -> str:
    return text.lower().replace("ё", "е")


def _compact(text: str) -> str:
    return "".join(c for c in _fold(text) if c.isalnum())


def _city_matches(city: str, term: str) -> bool:
    # По городу ищем с начала слова, иначе «рудн» находится в «Долгопрудный».
    return _compact(city).startswith(term) or any(
        _compact(part).startswith(term) for part in city.replace("-", " ").split()
    )


def _pg_lower(column):
    # LC_CTYPE=C: PostgreSQL lower() может не обрабатывать кириллицу.
    upper = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯё"
    return func.translate(func.lower(column), upper, _fold(upper))


async def search_universities(
    db: AsyncSession, q: str = "", limit: int | None = 10, offset: int = 0
) -> list[University]:
    """Короткий справочник: одинаковое Unicode-сопоставление на SQLite и PostgreSQL.

    Загружаем только активные вузы, никогда не анкеты. Пагинация после ранжирования:
    точное сокращение/псевдоним, затем начало названия, затем подстрока.
    """
    term = _compact(q)
    if q.strip() and not term:
        return []
    active = select(University).where(University.is_active.is_(True))
    start = max(0, offset)
    if not term:
        query = active.order_by(University.short_name, University.id).offset(start)
        if limit is not None:
            query = query.limit(max(0, limit))
        return list((await db.scalars(query)).all())
    if db.get_bind().dialect.name == "postgresql":
        # Сокращаем объём данных из БД, оставляя окончательную проверку псевдонимов в Python.
        full = func.concat_ws(
            " ", University.short_name, University.name, University.aliases, University.city
        )
        compact = func.regexp_replace(_pg_lower(full), "[^а-яa-z0-9]", "", "g")
        if all(c.isascii() or "а" <= c <= "я" for c in term):
            active = active.where(compact.contains(term, autoescape=True))
    ranked = []
    for school in (await db.scalars(active)).all():
        names = [_compact(name) for name in (school.short_name, school.name, *aliases_for(school))]
        if term in names:
            rank = 0
        elif any(name.startswith(term) for name in names):
            rank = 1
        elif any(term in name for name in names) or _city_matches(school.city, term):
            rank = 2
        else:
            continue
        ranked.append((rank, names[0], school.id, school))
    end = None if limit is None else start + max(0, limit)
    return [row[-1] for row in sorted(ranked)[start:end]]


def university_locked(user: User) -> bool:
    return bool(user.email_verified and user.university_id is not None)


async def validate_university(
    db: AsyncSession, university_id: int | None, *, user: User | None = None
) -> University | None:
    if user is not None and university_locked(user) and user.university_id != university_id:
        raise ValueError("Вуз подтверждён почтой. Для смены вуза обратись в поддержку.")
    if university_id is None:
        return None
    if type(university_id) is not int or not 1 <= university_id <= 2147483647:
        raise ValueError("Некорректный вуз.")
    school = await db.scalar(
        select(University).where(University.id == university_id, University.is_active.is_(True))
    )
    if school is None:
        raise ValueError("Вуз больше недоступен. Выбери другой из списка.")
    return school


def encode_years(years: Iterable[int]) -> str | None:
    values = list(years)
    if any(type(n) is not int or not 1 <= n <= 6 for n in values):
        raise ValueError("Выбери курсы от 1 до 6.")
    return ",".join(map(str, sorted(set(values)))) or None


def parse_years(value: str | None) -> list[int]:
    return sorted({int(n) for n in (value or "").split(",") if n in ("1", "2", "3", "4", "5", "6")})


def age_bounds(profile: Profile | None) -> tuple[int, int]:
    """Interpret obsolete default pairs on read; never rewrite saved preferences."""
    if not profile:
        return 18, 60
    low, high = profile.filter_min_age, profile.filter_max_age
    if (low, high) in {(17, 30), (16, 35)}:
        return 18, 60
    low, high = max(18, low or 18), min(60, high or 60)
    return (low, high) if low <= high else (18, 60)


def selected_years(profile: Profile | None) -> list[int]:
    if not profile:
        return []
    exact = parse_years(profile.filter_years)
    low, high = profile.filter_min_year or 1, profile.filter_max_year or 6
    if exact or (low, high) == (1, 6):
        return exact
    return list(range(max(1, low), min(6, high) + 1))


_MAJORS = {
    "Стоматология": ("стом", "стомат", "стоматологический", "стоматологический факультет", "стомфак"),
    "Лечебное дело": ("лечфак", "лечебный", "лечебный факультет"),
    "Педиатрия": ("педиатрический", "педиатрический факультет"),
    "Экономика": ("эконом", "экономфак", "экономический факультет"),
    "Психология": ("психфак", "психологический факультет"),
    "Биология": ("биофак", "биологический факультет"),
}
_MEDICAL = ("мед", "медицин", "медицина", "медицинские направления", "медицинский факультет", "медфак")


def clean_major(value: str) -> str:
    value = " ".join(value.split())
    for name, aliases in _MAJORS.items():
        if _fold(value) in (name.lower(), *aliases):
            return name
    return value


async def _major_column(db: AsyncSession):
    if db.get_bind().dialect.name != "sqlite":
        return _pg_lower(Profile.major)
    # Встроенный SQLite lower() переводит в нижний регистр только ASCII.
    conn = await db.connection()
    if not conn.info.get("campus_fold_registered"):
        await conn.run_sync(
            lambda c: c.connection.dbapi_connection.create_function(
                "campus_fold", 1, lambda s: _fold(s) if s else s
            )
        )
        conn.info["campus_fold_registered"] = True
    return func.campus_fold(Profile.major)


async def education_filters(db: AsyncSession, profile: Profile) -> list:
    """Применять до ранжирования, LIMIT и любого повторного прохода по ленте."""
    filters = []
    if profile.filter_university_id is not None:
        filters.append(User.university_id == profile.filter_university_id)
    years = selected_years(profile)
    if years:
        hidden = exists(
            select(1).where(UserPrivacy.user_id == Profile.user_id, UserPrivacy.hide_course.is_(True))
        )
        filters.extend((Profile.year.in_(years), ~hidden))
    major = clean_major(profile.filter_major or "")
    if major and major != "all":
        col = await _major_column(db)
        if _fold(major) in _MEDICAL:
            # Названия в старых анкетах не нормализованы при регистрации.
            terms = ["медицин", "медфак", "педиатр", "лечебн", "лечфак", "фармац", "мед",
                     *_MAJORS["Стоматология"]]
            filters.append(or_(*(col.contains(t, autoescape=True) if len(t) > 4 else col == t for t in terms)))
        else:
            filters.append(col.in_((_fold(major), *_MAJORS.get(major, ()))))
    return filters
