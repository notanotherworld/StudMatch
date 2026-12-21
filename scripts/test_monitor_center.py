import pytest, httpx
from unittest.mock import AsyncMock
from fastapi import FastAPI
from web.routers.admin import health
from bot.services import performance


@pytest.mark.asyncio
async def test_monitor(monkeypatch):
    app = FastAPI()
    app.include_router(health.router, prefix="/admin")
    diag = AsyncMock(
        return_value=dict(
            overall_status="OK",
            services=[dict(name="PostgreSQL", status="OK", latency_ms=1)],
        )
    )
    perf = AsyncMock(return_value=dict(unavailable=True))
    monkeypatch.setattr(health, "run_full_diagnostics", diag)
    monkeypatch.setattr(performance, "snapshot", perf)
    monkeypatch.setattr(health, "host_snapshot", lambda: None)
    monkeypatch.setattr(health, "history", lambda: [])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://test"
    ) as client:
        assert (await client.get("/admin/health")).status_code in (
            302,
            303,
            307,
            401,
            403,
        )
        perf.assert_not_called()
        diag.assert_not_called()
        app.dependency_overrides[health.get_current_admin] = lambda: "admin"
        client.cookies.set("admin_token", "dummy")
        page = await client.get("/admin/health")
        assert "Центр мониторинга" in page.text and 'data-state="WARN"' in page.text
        assert "no-store" in page.headers["cache-control"]
        host = dict(
            stale=False,
            services=[("web", "healthy", "1%", "2%", "OK")],
            cards=[("CPU", "30%", "OK", 80, 95)],
            history=[("12:00", ["30%"], [])],
        )
        monkeypatch.setattr(health, "host_snapshot", lambda: host)
        perf.return_value = dict(
            unavailable=False,
            stale=False,
            latest=dict(state="OK", date="now"),
            total=dict(n=20, pct=[2, 77, 100], failures=0, retries=0),
            commands=[],
            events=[],
            probes=[],
        )
        html = (await client.get("/admin/health")).text
        assert 'data-state="OK"' in html and "77 мс" in html and "data-trend" in html
        from playwright.async_api import async_playwright
        import os

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True, executable_path=os.getenv("CHROMIUM_EXECUTABLE") or None
            )
            view = await browser.new_page()

            async def route(req):
                if req.request.resource_type == "document":
                    await req.fulfill(content_type="text/html", body=html)
                else:
                    await req.abort()

            await view.route("**/*", route)
            await view.goto("https://test/admin/health")
            for width in (360, 1280):
                await view.set_viewport_size(dict(width=width, height=820))
                await view.wait_for_timeout(450)
                assert await view.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                assert await view.locator("#opsAuto").is_visible()
            await view.locator("#opsAuto").check()
            await view.reload()
            assert await view.locator("#opsAuto").is_checked()
            await view.locator('#ops nav a[href="#telegram"]').click()
            assert view.url.endswith("#telegram")
            await browser.close()
        host["services"] = [("web", "exited", "—", "—", "CRIT")]
        assert 'data-state="ERROR"' in (await client.get("/admin/health")).text
        host["stale"] = True
        assert 'data-state="WARN"' in (await client.get("/admin/health")).text
