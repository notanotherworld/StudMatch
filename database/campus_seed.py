"""Стартовый справочник для ревизии 036 и автоматической синхронизации схемы."""

from sqlalchemy import inspect, text

# Короткое название, название для поиска, город, разговорные / старые названия.
# Это не список доверенных доменов: верификация управляется отдельно.
SCHOOLS = (
    ("РУДН", "Российский университет дружбы народов", "Москва", "RUDN, Патриса Лумумбы"),
    (
        "МГУ",
        "Московский государственный университет имени М.В. Ломоносова",
        "Москва",
        "МГУ им. Ломоносова, MSU",
    ),
    (
        "РНИМУ им. Пирогова",
        "Российский национальный исследовательский медицинский университет имени Н.И. Пирогова",
        "Москва",
        "Пироговка, РНИМУ, Пироговский университет, РГМУ, Второй мед, 2 мед, РНИМУ им. Н.И. Пирогова",
    ),
    (
        "Первый МГМУ",
        "Первый Московский государственный медицинский университет имени И.М. Сеченова",
        "Москва",
        "Сеченовка, Сеченовский университет, Первый мед, 1 мед, МГМУ",
    ),
    (
        "НИУ ВШЭ",
        "Национальный исследовательский университет «Высшая школа экономики»",
        "Москва",
        "Вышка, ВШЭ, HSE",
    ),
    (
        "МГТУ им. Баумана",
        "Московский государственный технический университет имени Н.Э. Баумана",
        "Москва",
        "МГТУ, Бауманка, BMSTU",
    ),
    ("МИФИ", "Национальный исследовательский ядерный университет МИФИ", "Москва", "НИЯУ МИФИ, MEPhI"),
    ("МФТИ", "Московский физико-технический институт", "Долгопрудный", "Физтех, MIPT"),
    ("МГИМО", "Московский государственный институт международных отношений", "Москва", "MGIMO"),
    (
        "РАНХиГС",
        "Российская академия народного хозяйства и государственной службы при Президенте РФ",
        "Москва",
        "Президентская академия, РАНХ, RANEPA",
    ),
    (
        "РЭУ им. Плеханова",
        "Российский экономический университет имени Г.В. Плеханова",
        "Москва",
        "РЭУ, Плешка, Плехановка",
    ),
    (
        "Финуниверситет",
        "Финансовый университет при Правительстве Российской Федерации",
        "Москва",
        "Финансовый, Финувер, ФУ",
    ),
    ("МИРЭА", "Российский технологический университет МИРЭА", "Москва", "РТУ МИРЭА, MIREA"),
    ("МАИ", "Московский авиационный институт", "Москва", "MAI"),
    ("СПбГУ", "Санкт-Петербургский государственный университет", "Санкт-Петербург", "SPbU"),
    ("ИТМО", "Университет ИТМО", "Санкт-Петербург", "ITMO, НИУ ИТМО"),
    (
        "СПбПУ",
        "Санкт-Петербургский политехнический университет Петра Великого",
        "Санкт-Петербург",
        "Политех, СПбГПУ",
    ),
    ("КФУ", "Казанский федеральный университет", "Казань", "Казанский университет, KFU"),
    (
        "УрФУ",
        "Уральский федеральный университет имени первого Президента России Б.Н. Ельцина",
        "Екатеринбург",
        "УПИ, УрГУ, UrFU",
    ),
    ("НГУ", "Новосибирский государственный университет", "Новосибирск", "NSU"),
)
MARKER = "campus_directory_036"


def _key(value: str) -> str:
    return "".join(c for c in value.casefold().replace("ё", "е") if c.isalnum())


def seed_schools(conn) -> None:
    """В одной транзакции. Только один из параллельных стартов делает импорт."""
    inserted = conn.execute(
        text(
            "INSERT INTO system_settings (key, value) VALUES (:key, '1') "
            "ON CONFLICT (key) DO NOTHING RETURNING key"
        ),
        {"key": MARKER},
    ).scalar()
    if not inserted:
        return
    existing = (
        conn.execute(text("SELECT id, short_name, name, city, aliases FROM universities ORDER BY id"))
        .mappings()
        .all()
    )
    for short, name, city, aliases in SCHOOLS:
        keys = {_key(s) for s in [short, name, *aliases.split(",")]}
        record = next(
            (
                row
                for row in existing
                if _key(row["city"] or "") == _key(city)
                and (_key(row["short_name"]) in keys or _key(row["name"]) in keys)
            ),
            None,
        )
        if record:
            if not record["aliases"]:
                conn.execute(
                    text("UPDATE universities SET aliases = :aliases WHERE id = :id"),
                    {"id": record["id"], "aliases": aliases},
                )
            continue
        conn.execute(
            text(
                "INSERT INTO universities (name, short_name, city, aliases, email_domains, is_active) "
                "VALUES (:name, :short, :city, :aliases, '', TRUE)"
            ),
            {"short": short, "name": name, "city": city, "aliases": aliases},
        )


def upgrade_campuses(conn) -> None:
    """Одна и та же миграция для Alembic и автоматического запуска обоих сервисов."""
    if conn.dialect.name == "postgresql":
        conn.execute(text("SELECT pg_advisory_xact_lock(360036)"))
    schema = inspect(conn)
    columns = {
        "universities": {"aliases": "TEXT"},
        "profiles": {
            "filter_years": "VARCHAR(11)",
            "filter_university_id": "INTEGER REFERENCES universities(id) ON DELETE SET NULL",
        },
    }
    for table, additions in columns.items():
        found = {c["name"] for c in schema.get_columns(table)}
        for name, kind in additions.items():
            if name not in found:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {kind}"))
    seed_schools(conn)
