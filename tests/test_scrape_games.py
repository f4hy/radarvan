import asyncio

import pytest

from radarvan import scrape_games


@pytest.fixture(autouse=True)
def _empty_cache() -> None:
    scrape_games._listing_cache.clear()


def test_get_listing_shares_one_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_fetch(url: str) -> str:
        calls.append(url)
        await asyncio.sleep(0)
        return f"<html>{url}</html>"

    monkeypatch.setattr(scrape_games, "_fetch_text", fake_fetch)

    async def run() -> list[str]:
        concurrent = await asyncio.gather(
            scrape_games.get_listing("u"), scrape_games.get_listing("u")
        )
        return [*concurrent, await scrape_games.get_listing("u")]

    assert asyncio.run(run()) == ["<html>u</html>"] * 3
    assert calls == ["u"]


def test_get_listing_retries_after_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    outcomes = iter([RuntimeError("boom"), "ok"])

    async def fake_fetch(url: str) -> str:
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(scrape_games, "_fetch_text", fake_fetch)

    async def run() -> str:
        with pytest.raises(RuntimeError):
            await scrape_games.get_listing("u")
        return await scrape_games.get_listing("u")

    assert asyncio.run(run()) == "ok"
