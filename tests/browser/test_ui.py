"""The web UI, end to end in a real browser."""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

import pytest
from api.conftest import grant, make_completed_review, make_repo, make_user
from playwright.sync_api import Page, expect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.db.models.review import Review, ReviewFinding

from .conftest import UI, LiveApp


def seed(app: LiveApp, permission: str = "write", admin: bool = False) -> dict[str, Any]:
    async def work(session: AsyncSession) -> dict[str, Any]:
        user, headers = await make_user(session, app.settings, "dana", admin=admin)
        repo = await make_repo(session)
        await grant(session, user, repo, permission)
        review = await make_completed_review(session, repo)
        return {"headers": headers, "repo": repo.id, "review": review.id}

    result: dict[str, Any] = app.db(work)
    return result


def statuses(app: LiveApp, review_id: UUID) -> dict[str, tuple[str, str | None]]:
    async def work(session: AsyncSession) -> dict[str, tuple[str, str | None]]:
        rows = await session.execute(
            select(ReviewFinding).where(ReviewFinding.review_id == review_id)
        )
        return {f.title: (f.status, f.status_reason) for f in rows.scalars()}

    result: dict[str, tuple[str, str | None]] = app.db(work)
    return result


def cards(page: Page) -> Any:
    return page.locator("article.finding")


def test_sign_in_rejects_a_bad_token_then_accepts_a_good_one_and_signs_out(ui: UI) -> None:
    data = seed(ui.app)
    ui.goto("")
    ui.page.get_by_label("API token").last.fill("prp_wrong")
    ui.page.get_by_role("button", name="Sign in with token").click()
    expect(ui.page.locator("#toast")).to_contain_text("Invalid, expired or revoked API token")
    expect(ui.page.locator("#sidebar")).to_be_hidden()

    ui.sign_in(data["headers"])
    expect(ui.page.locator("#user")).to_contain_text("dana")
    expect(ui.page.get_by_role("link", name="Audit log")).to_have_count(0)  # admins only

    ui.page.get_by_role("button", name="Sign out").click()
    expect(ui.page.get_by_role("button", name="Sign in with token")).to_be_visible()
    ui.goto("#/reviews")
    expect(ui.page.get_by_role("button", name="Sign in with token")).to_be_visible()


def test_every_page_renders_without_leaked_placeholders(ui: UI) -> None:
    data = seed(ui.app, permission="admin", admin=True)
    ui.sign_in(data["headers"])
    pages = {
        "#/": "Welcome back, dana",
        "#/reviews": "Reviews",
        "#/repos": "Repositories",
        f"#/repos/{data['repo']}": "acme/app",
        f"#/repos/{data['repo']}/settings": "settings",
        f"#/reviews/{data['review']}": "#7",
        "#/tokens": "API tokens",
        "#/audit": "Audit log",
    }
    for fragment, heading in pages.items():
        ui.goto(fragment)
        title = ui.page.locator("main h1, main h2").first
        expect(title).to_contain_text(re.compile(re.escape(heading), re.I))
        text = ui.page.locator("main").inner_text()
        assert not re.search(r"\b(undefined|null|NaN)\b|\[object ", text), (fragment, text)
    for tab in ("Summary", "Suggested tests", "Files", "Publish", "Findings"):
        ui.goto(f"#/reviews/{data['review']}")
        ui.page.get_by_role("tab", name=tab).click()
        text = ui.page.locator("main").inner_text()
        assert not re.search(r"\b(undefined|null|NaN)\b|\[object ", text), (tab, text)


def test_finding_text_is_shown_as_text_not_markup(ui: UI) -> None:
    data = seed(ui.app)
    ui.sign_in(data["headers"])
    ui.goto(f"#/reviews/{data['review']}")
    cards(ui.page).first.locator(".f-head").click()
    expect(cards(ui.page).first).to_contain_text("<script>x</script>")
    assert ui.page.locator("main script").count() == 0


def test_filters_and_search_narrow_the_findings(ui: UI) -> None:
    data = seed(ui.app)
    ui.sign_in(data["headers"])
    ui.goto(f"#/reviews/{data['review']}")
    expect(cards(ui.page)).to_have_count(2)
    ui.page.get_by_title("Show only high findings").click()
    expect(cards(ui.page)).to_have_count(1)
    ui.page.get_by_title("Stop filtering by high").click()
    search = ui.page.get_by_label("Search findings")
    search.fill("finding 1")
    expect(cards(ui.page)).to_have_count(1)
    search.fill("no such thing")
    ui.page.get_by_role("button", name="Clear filters").click()
    expect(cards(ui.page)).to_have_count(2)


def test_keyboard_triage_is_saved(ui: UI) -> None:
    data = seed(ui.app)
    ui.sign_in(data["headers"])
    ui.goto(f"#/reviews/{data['review']}")
    expect(cards(ui.page)).to_have_count(2)
    ui.page.keyboard.press("j")
    ui.page.keyboard.press("a")  # accept the first (high) finding; it leaves the Open list
    expect(cards(ui.page)).to_have_count(1)
    ui.page.keyboard.press("d")
    reason = ui.page.get_by_placeholder(re.compile("Why dismiss"))
    reason.fill("covered elsewhere")
    reason.press("Enter")
    expect(cards(ui.page)).to_have_count(0)
    assert statuses(ui.app, data["review"]) == {
        "Finding 0": ("accepted", None),
        "Finding 1": ("dismissed", "covered elsewhere"),
    }
    ui.page.reload()
    expect(ui.page.locator(".triage-bar")).to_contain_text("0 open · 1 accepted · 1 dismissed")


def test_expanded_state_is_announced_however_a_card_is_opened(ui: UI) -> None:
    data = seed(ui.app)
    ui.sign_in(data["headers"])
    ui.goto(f"#/reviews/{data['review']}")
    heads = ui.page.locator(".finding .f-head")
    expect(heads).to_have_count(2)
    ui.page.keyboard.press("j")
    ui.page.keyboard.press("o")
    expect(heads.first).to_have_attribute("aria-expanded", "true")
    ui.page.get_by_role("button", name="Expand / collapse all").click()
    expect(heads.last).to_have_attribute("aria-expanded", "true")
    ui.page.get_by_role("button", name="Expand / collapse all").click()
    expect(heads.first).to_have_attribute("aria-expanded", "false")


def test_enter_activates_the_focused_button_after_keyboard_navigation(ui: UI) -> None:
    data = seed(ui.app)
    ui.sign_in(data["headers"])
    ui.goto(f"#/reviews/{data['review']}")
    expect(cards(ui.page)).to_have_count(2)
    ui.page.keyboard.press("j")  # highlights the first card
    ui.page.locator(".finding .f-head").last.focus()
    ui.page.keyboard.press("Enter")
    heads = ui.page.locator(".finding .f-head")
    expect(heads.last).to_have_attribute("aria-expanded", "true")
    expect(heads.first).to_have_attribute("aria-expanded", "false")


def test_publishing_needs_a_preview_and_a_confirmation(ui: UI) -> None:
    data = seed(ui.app)
    ui.sign_in(data["headers"])
    ui.goto(f"#/reviews/{data['review']}")
    ui.page.get_by_role("tab", name="Publish").click()
    ui.page.get_by_role("button", name="Build preview").click()
    publish = ui.page.get_by_role("button", name="Publish to GitHub")
    expect(publish).to_be_disabled()
    assert ui.app.github.posted_reviews() == []

    ui.page.get_by_label(re.compile("I reviewed this preview")).check()
    publish.click()
    expect(ui.page.locator("#toast")).to_contain_text("Published to GitHub")
    [posted] = ui.app.github.posted_reviews()
    assert posted["event"] == "COMMENT" and len(posted["comments"]) == 2


def test_moved_pull_request_needs_a_second_confirmation(ui: UI) -> None:
    data = seed(ui.app)
    ui.app.github.head_sha = "b" * 40
    ui.sign_in(data["headers"])
    ui.goto(f"#/reviews/{data['review']}")
    ui.page.get_by_role("tab", name="Publish").click()
    ui.page.get_by_role("button", name="Build preview").click()
    publish = ui.page.get_by_role("button", name="Publish to GitHub")
    ui.page.get_by_label(re.compile("I reviewed this preview")).check()
    expect(publish).to_be_disabled()
    ui.page.get_by_label(re.compile("newer commits")).check()
    expect(publish).to_be_enabled()
    assert ui.app.github.posted_reviews() == []


def test_read_only_users_cannot_triage_or_publish(ui: UI) -> None:
    data = seed(ui.app, permission="read")
    ui.sign_in(data["headers"])
    ui.goto(f"#/reviews/{data['review']}")
    cards(ui.page).first.locator(".f-head").click()
    expect(cards(ui.page).first).to_contain_text("Read-only")
    expect(ui.page.get_by_role("button", name="Accept", exact=True)).to_have_count(0)
    ui.page.get_by_role("tab", name="Publish").click()
    expect(ui.page.locator("main")).to_contain_text("You need write access to publish")


def test_a_review_waiting_to_retry_says_why(ui: UI) -> None:
    data = seed(ui.app)

    async def wait(session: AsyncSession) -> None:
        review = await session.get(Review, data["review"])
        assert review is not None
        review.status = "queued"
        review.error = "Will retry automatically: Model unavailable: 503"

    ui.app.db(wait)
    ui.sign_in(data["headers"])
    ui.goto(f"#/reviews/{data['review']}")
    expect(ui.page.locator("main")).to_contain_text("Will retry automatically")


@pytest.mark.parametrize("width", [360, 768])
def test_narrow_screens_do_not_scroll_sideways(ui: UI, width: int) -> None:
    data = seed(ui.app, permission="admin", admin=True)
    ui.page.set_viewport_size({"width": width, "height": 800})
    ui.sign_in(data["headers"])
    for fragment in ("#/", "#/reviews", "#/repos", f"#/reviews/{data['review']}", "#/audit"):
        ui.goto(fragment)
        ui.page.locator("main h1, main h2").first.wait_for()
        overflow = ui.page.evaluate(
            "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        assert overflow <= 0, (fragment, overflow)
