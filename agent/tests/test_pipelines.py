import pytest

pytest.importorskip("claude_agent_sdk")

from datetime import UTC, date, datetime, timedelta

from digest import config, daily, graph, improve, memory, runs, stories
from digest.http import Fetcher

DAY = "2026-10-09"
BLURB = (
    "A blurb sentence that is long enough to sit inside the configured band of characters"
    " for every story card."
)
STORY = {
    "title": "Tool 2.0 released",
    "section": "Developer tools",
    "category": "Dev tools",
    "blurb": BLURB,
    "summary": "Tool 2.0 is out.",
    "why": "Upgrades change defaults.",
    "sources": [{"label": "primary", "url": "https://tool.dev/2.0"}],
}


def saved_reply(*proposed, opened=()):
    answer = {
        "stories": list(proposed),
        "drop": [],
        "lede": "",
        "followups": {"open": list(opened), "note": [], "close": []},
        "inbox_used": [],
        "notes": "n",
    }
    return {
        "candidates": [],
        "inbox": [],
        "degraded": {},
        "reply": {"answer": answer, "usage": {}, "tools": {}},
        "fetched": [{"url": "https://tool.dev/2.0", "ok": True}],
    }


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DIGESTS", tmp_path / "digests")
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "FOLLOWUPS", tmp_path / "followups.yaml")
    monkeypatch.setattr(runs, "REPLIES", tmp_path / "replies")
    (tmp_path / "digests").mkdir()


@pytest.mark.parametrize("module", [daily, improve])
def test_steps_form_a_graph(module):
    assert graph.order(module.STEPS, ["day", "started", "fetcher"])


def test_replay_skips_collection_and_the_model(data, monkeypatch):
    monkeypatch.setattr(daily.sources, "collect", lambda *a: pytest.fail("collected"))
    monkeypatch.setattr(daily.agent, "ask", lambda *a: pytest.fail("asked the model"))

    unseen = STORY | {"title": "Unseen", "sources": [{"label": "primary", "url": "https://x.dev/"}]}
    record = daily.run(DAY, saved_reply(STORY, unseen))

    assert [s["title"] for s in stories.load(DAY)["stories"]] == ["Tool 2.0 released"]
    assert record["added"] == ["Tool 2.0 released"]
    assert record["rejected"][0]["reason"].startswith("source never seen")
    assert {s["step"]: s["status"] for s in record["steps"]} == {
        "collect": "given",
        "load": "ok",
        "select": "ok",
        "brief": "ok",
        "ask": "given",
        "merge": "ok",
        "save": "ok",
    }
    assert runs.load(DAY)["runs"] == [record]
    assert runs.replay(DAY, "daily")["reply"]["answer"]["notes"] == "n"
    assert memory.load() == []


def test_stories_link_only_to_open_threads(data):
    memory.save(
        [{"id": "f-0001", "subject": "s", "watch_for": "w", "opened": DAY, "last_seen": DAY, "notes": []}]
    )
    second = STORY | {
        "title": "Tool 2.1 released",
        "thread": "f-0099",
        "sources": [{"label": "primary", "url": "https://tool.dev/2.0#2.1"}],
    }
    reply = saved_reply(STORY | {"thread": "f-0001"}, second)
    reply["fetched"].append({"url": "https://tool.dev/2.0#2.1", "ok": True})

    daily.run(DAY, reply)

    assert [s.get("thread") for s in stories.load(DAY)["stories"]] == ["f-0001", None]


def test_a_story_keeps_its_background(data):
    daily.run(DAY, saved_reply(STORY | {"background": "Tool replaced its 1.x config format."}))

    assert stories.load(DAY)["stories"][0]["background"] == "Tool replaced its 1.x config format."
    assert "background" in daily.schema()["properties"]["stories"]["items"]["properties"]


def test_an_opened_thread_links_its_story(data):
    opened = {"subject": "Tool 2.0 rollout", "watch_for": "2.1", "story": STORY["title"]}

    daily.run(DAY, saved_reply(STORY, opened=[opened]))

    [story] = stories.load(DAY)["stories"]
    assert story["thread"] == "f-0001"
    assert memory.load()[0]["subject"] == "Tool 2.0 rollout"


def test_a_thread_opens_only_for_an_unthreaded_story_in_the_digest(data):
    memory.save(
        [{"id": "f-0001", "subject": "s", "watch_for": "w", "opened": DAY, "last_seen": DAY, "notes": []}]
    )
    absent = {"subject": "Absent", "watch_for": "w", "story": "Tool 2.0 is released"}
    nameless = {"subject": "Nameless", "watch_for": "w"}
    duplicate = {"subject": "Duplicate", "watch_for": "w", "story": STORY["title"]}

    daily.run(DAY, saved_reply(STORY | {"thread": "f-0001"}, opened=[absent, nameless, duplicate]))

    assert [entry["id"] for entry in memory.load()] == ["f-0001"]
    assert stories.load(DAY)["stories"][0]["thread"] == "f-0001"


def test_brief_shows_each_open_thread_with_its_last_note():
    open_thread = {
        "id": "f-0001",
        "subject": "s",
        "watch_for": "w",
        "notes": ["2026-10-08: old", "2026-10-09: new"],
    }
    closed = {"id": "f-0002", "subject": "gone", "watch_for": "w", "notes": [], "closed": DAY}
    text = daily.brief(DAY, {"stories": []}, [], [open_thread, closed], [], {})["brief"]
    assert "- f-0001: s | watch for: w | last note: 2026-10-09: new" in text
    assert "f-0002" not in text


def test_brief_lists_stories_and_events_of_the_archive_window(data):
    window = config.settings()["archive_days"]
    first = date.fromisoformat(DAY) - timedelta(days=window)
    for earlier in (first - timedelta(days=1), first, date.fromisoformat(DAY) - timedelta(days=1)):
        stories.save(
            {
                "date": earlier.isoformat(),
                "stories": [STORY | {"title": f"Story of {earlier}", "event": "tool-2-0"}],
            }
        )

    text = daily.brief(DAY, {"stories": []}, [], [], [], {})["brief"]

    assert "- 2026-10-08 [Developer tools] Story of 2026-10-08 (event: tool-2-0)" in text
    assert f"Story of {first}" in text
    assert f"Story of {first - timedelta(days=1)}" not in text


def test_merge_refuses_an_event_published_on_an_earlier_day(data):
    stories.save({"date": "2026-10-08", "stories": [STORY | {"event": "tool-2-0"}]})
    again = STORY | {"title": "Tool 2.0 lands in distros", "event": "tool-2-0"}
    again["sources"] = [{"label": "primary", "url": "https://tool.dev/distros"}]
    replay = saved_reply(again) | {"fetched": [{"url": "https://tool.dev/distros", "ok": True}]}

    record = daily.run(DAY, replay)

    assert record["rejected"] == [{"title": again["title"], "reason": "event already published"}]


def test_merge_keeps_the_lede_when_a_story_is_rejected(data):
    stories.save({"date": DAY, "lede": "Old lede.", "stories": [STORY]})
    replay = saved_reply(STORY)
    replay["reply"]["answer"]["lede"] = "A new lede that names the rejected story."

    record = daily.run(DAY, replay)

    assert record["rejected"]
    assert stories.load(DAY)["lede"] == "Old lede."


def test_brief_lists_pages_that_failed_in_earlier_runs_today(data):
    failed = "https://openai.com/index/post/"
    runs.append(
        DAY,
        {
            "mode": "daily",
            "fetched": [{"url": failed, "ok": False}, {"url": STORY["sources"][0]["url"], "ok": True}],
        },
    )
    runs.append(DAY, {"mode": "daily", "fetched": [{"url": failed, "ok": False}]})

    text = daily.brief(DAY, {"stories": []}, [], [], [], {})["brief"]

    assert text.count(failed) == 1
    assert STORY["sources"][0]["url"] not in text


def test_improve_brief_shows_hand_added_stories_and_failure_counts(data):
    hand = STORY | {"title": "Hand added", "sources": [{"label": "primary", "url": "https://x.dev/post"}]}
    stories.save({"date": DAY, "stories": [STORY, hand]})
    runs.append(DAY, {"mode": "daily", "added": [STORY["title"]], "degraded": {"Feed A": "404"}})
    runs.append(DAY, {"mode": "daily", "added": [], "degraded": {}})

    text = improve.brief([DAY], [], [])["brief"]

    assert "- 2026-10-09 Hand added | https://x.dev/post" in text
    assert "- 2026-10-09 Tool 2.0 released |" not in text
    assert "- Feed A: failed 1 of 2 runs" in text


def test_schema_bounds_blurb():
    low, high = config.settings()["blurb_chars"]
    blurb = daily.schema()["properties"]["stories"]["items"]["properties"]["blurb"]
    assert (blurb["minLength"], blurb["maxLength"]) == (low, high)


def disk_full(digest):
    raise OSError("disk full")


def test_failed_step_still_writes_the_run_record(data, monkeypatch):
    monkeypatch.setattr(daily.stories, "save", disk_full)

    with pytest.raises(OSError):
        daily.run(DAY, saved_reply(STORY))

    [record] = runs.load(DAY)["runs"]
    assert record["steps"][-1]["step"] == "save"
    assert record["steps"][-1]["error"] == "OSError: disk full"
    assert record["added"] == ["Tool 2.0 released"]


REQUEST = {"id": "0f6c1c5e-0000-4000-8000-000000000001", "url": "https://x.dev/post", "note": "worth it"}


def test_collect_reads_requests_only_inside_github_actions(monkeypatch):
    monkeypatch.setattr(daily.sources, "collect", lambda *a: ([], {}))
    monkeypatch.setattr(daily.signals, "available", lambda: False)
    monkeypatch.setattr(daily.signals, "fetch", lambda days: pytest.fail("fetched signals"))

    assert daily.collect(datetime.now(UTC))["inbox"] == []


def test_collect_records_a_signals_failure_as_degraded(monkeypatch):
    def fail(days):
        raise RuntimeError("signals: 503")

    monkeypatch.setattr(daily.sources, "collect", lambda *a: ([], {}))
    monkeypatch.setattr(daily.signals, "available", lambda: True)
    monkeypatch.setattr(daily.signals, "fetch", fail)

    collected = daily.collect(datetime.now(UTC))

    assert collected["inbox"] == []
    assert collected["degraded"] == {"inbox": "signals: 503"}


def test_brief_lists_story_requests_with_their_notes():
    text = daily.brief(DAY, {"stories": []}, [], [], [REQUEST], {})["brief"]

    assert f"- {REQUEST['id']} https://x.dev/post\n  worth it" in text


def test_summary_keeps_only_requests_the_run_was_given():
    state = {
        "started": datetime.now(UTC),
        "fetcher": Fetcher(100, 100),
        "inbox": [REQUEST],
        "reply": {"answer": {"inbox_used": [REQUEST["id"], "forged-id"]}},
    }

    assert daily.summary(state)["inbox_used"] == [REQUEST["id"]]


def test_improve_brief_lists_feedback_totals_and_owner_notes(data):
    tally = {
        "story": "2026-10-09/tool-2-0",
        "more": 2,
        "less": 0,
        "knew": 1,
        "follow": 0,
        "notes": ["more of this"],
    }

    text = improve.brief([DAY], [tally], [])["brief"]

    assert "- 2026-10-09/tool-2-0 | more 2, knew 1\n  owner note: more of this" in text


def test_daily_record_lists_the_requests_it_received():
    state = {"started": datetime.now(UTC), "fetcher": Fetcher(100, 100), "inbox": [REQUEST]}

    assert daily.summary(state)["requests"] == [REQUEST["id"]]


def test_improve_record_counts_notes_without_their_text():
    tally = {
        "story": "2026-10-09/tool-2-0",
        "more": 1,
        "less": 0,
        "knew": 0,
        "follow": 0,
        "notes": ["private"],
    }
    state = {"started": datetime.now(UTC), "fetcher": Fetcher(100, 100), "feedback": [tally]}

    assert improve.summary(state)["feedback"] == [tally | {"notes": 1}]
