"""
Автотесты для 5 юридических документов StudMatch (Самозанятый / НПД),
интерактивного модуля «Управление cookies», централизованных реквизитов и ссылок в боте/Mini App.
"""
import os
import re
import sys

os.environ.setdefault("BOT_TOKEN", "123456:TEST_TOKEN_LEGAL_SUITE")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("TESTING", "true")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
import pytest_asyncio
from unittest.mock import patch
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from database.models import Base, SystemSetting
from bot.utils import dynamic_settings
from web.main import app
from web.dependencies import get_db
from web.utils.legal import get_legal_context, get_legal_urls


@pytest_asyncio.fixture
async def async_db_and_client():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    TestSession = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def _override_get_db():
        async with TestSession() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with patch.object(dynamic_settings, "AsyncSessionLocal", TestSession):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://stud-match.ru") as client:
                yield TestSession, client
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


@pytest.mark.asyncio
async def test_all_five_legal_pages_render_and_include_cookie_widget(async_db_and_client):
    _, client = async_db_and_client
    expected_pages = {
        "/refund": ["Политика возврата денежных средств", "ст. 32", "ЮKassa", "422-ФЗ"],
        "/privacy": ["Политика в отношении обработки персональных данных", "152-ФЗ", 'id="cookies"', "Российской Федерации"],
        "/terms": ["Условия использования платформы", "18", "Знакомства", "Карьера", "Проекты"],
        "/offer": ["Публичная оферта", "437", "422-ФЗ", "ЮKassa", "Зачёты"],
        "/consent": ["Согласие на обработку персональных данных", "самостоятельного документа", "ст. 9", "30"],
    }

    for path, snippets in expected_pages.items():
        resp = await client.get(path)
        assert resp.status_code == 200, f"{path} returned {resp.status_code}"
        html = resp.text
        for snippet in snippets:
            assert snippet in html, f"Expected '{snippet}' in {path}"

        # На каждой правовой странице присутствуют все 5 ссылок + кнопка управления cookies
        for nav_href in ("/refund", "/privacy", "/terms", "/offer", "/consent"):
            assert f'href="{nav_href}"' in html, f"Missing nav link {nav_href} on {path}"
        assert "data-open-cookie-settings" in html, f"Missing cookie settings trigger on {path}"
        assert 'id="smCookieBanner"' in html
        assert 'id="smCookieModal"' in html
        assert "/static/js/cookie_consent.js" in html

        # Privacy by default: аналитика выключена по умолчанию, обязательные — checked disabled
        assert re.search(r'<input[^>]*id="smCookieNecessary"[^>]*checked[^>]*disabled', html)
        analytics_input = re.search(r'<input[^>]*id="smCookieAnalytics"[^>]*>', html)
        assert analytics_input is not None
        assert "checked" not in analytics_input.group(0).lower()


@pytest.mark.asyncio
async def test_legal_redirect_aliases(async_db_and_client):
    _, client = async_db_and_client
    r1 = await client.get("/refunds", follow_redirects=False)
    assert r1.status_code == 301 and r1.headers["location"] == "/refund"

    r2 = await client.get("/pdn", follow_redirects=False)
    assert r2.status_code == 301 and r2.headers["location"] == "/consent"

    r3 = await client.get("/cookies", follow_redirects=False)
    assert r3.status_code == 302 and r3.headers["location"] == "/privacy#cookies"


@pytest.mark.asyncio
async def test_public_pages_and_static_cookie_assets(async_db_and_client):
    _, client = async_db_and_client

    for page_path in ("/", "/landing", "/brand", "/employer/login"):
        resp = await client.get(page_path)
        assert resp.status_code == 200, f"{page_path} failed with {resp.status_code}"
        html = resp.text
        for href in ("/refund", "/privacy", "/terms", "/offer", "/consent"):
            assert f'href="{href}"' in html, f"Missing {href} on {page_path}"
        assert "Управление cookies" in html, f"Missing cookie button on {page_path}"
        assert "data-open-cookie-settings" in html
        assert 'id="smCookieModal"' in html

    # WebApp Mini App включает модалку правовых документов и ссылки на оферту/возвраты
    app_resp = await client.get("/app")
    assert app_resp.status_code == 200
    assert 'id="legalDocsModal"' in app_resp.text
    for doc_path in ("/refund", "/privacy", "/terms", "/offer", "/consent"):
        assert f'data-legal-link="{doc_path}"' in app_resp.text
    assert 'id="btnLegalCookieSettings"' in app_resp.text

    # Статика cookie-виджета отдаётся корректно
    js_resp = await client.get("/static/js/cookie_consent.js")
    css_resp = await client.get("/static/css/cookie_consent.css")
    assert js_resp.status_code == 200 and "StudMatchCookies" in js_resp.text
    assert css_resp.status_code == 200 and ".sm-cookie-modal" in css_resp.text

    # robots.txt разрешает индексацию всех 5 правовых страниц
    robots = await client.get("/robots.txt")
    assert robots.status_code == 200
    for route in ("/refund", "/privacy", "/terms", "/offer", "/consent"):
        assert f"Allow: {route}" in robots.text


@pytest.mark.asyncio
async def test_dynamic_self_employed_requisites_override_and_sanitization(async_db_and_client):
    TestSession, client = async_db_and_client

    async with TestSession() as db:
        db.add_all([
            SystemSetting(key="legal_operator_full_name", value='Петров Пётр <script>alert(1)</script>'),
            SystemSetting(key="legal_operator_inn", value="771234567890"),
            SystemSetting(key="legal_operator_city", value="г. Казань, Республика Татарстан"),
            SystemSetting(key="legal_contact_email", value="legal@stud-match.ru"),
            SystemSetting(key="legal_pdn_email", value="pdn@stud-match.ru"),
            SystemSetting(key="legal_doc_effective_date", value="01 декабря 2026 года"),
            SystemSetting(key="yandex_metrika_id", value='98765432";alert(1)//'),
        ])
        await db.commit()

        ctx = await get_legal_context(db)
        assert ctx["operator_inn"] == "771234567890"
        assert ctx["yandex_metrika_id"] == "987654321"  # Только цифры
        assert ctx["has_placeholders"] is False

    resp = await client.get("/offer")
    assert resp.status_code == 200
    html = resp.text
    assert "771234567890" in html
    assert "г. Казань, Республика Татарстан" in html
    assert "legal@stud-match.ru" in html
    assert "01 декабря 2026 года" in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert 'data-ym-id="987654321"' in html


def test_bot_consent_text_contains_all_legal_links():
    from bot.handlers.start import CONSENT_TEXT

    urls = get_legal_urls()
    assert "18+" in CONSENT_TEXT
    assert urls["consent_url"] in CONSENT_TEXT
    assert urls["privacy_url"] in CONSENT_TEXT
    assert urls["terms_url"] in CONSENT_TEXT
    assert urls["offer_url"] in CONSENT_TEXT
    assert urls["refund_url"] in CONSENT_TEXT
