"""The daily run: collect, ask the model once, validate, and write.

    collect ──┐
              ├──> select ──> brief ──> ask ──> merge ──> save
    load ─────┘

Each step is a function below. ``STEPS``, at the end, names what each gives,
and ``graph`` runs them and records each one in the run record.

Each run of a day adds to that day's digest. The model sees what is already
published and may drop a story of today's to make room for a stronger one.
"""

import asyncio
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Any

from digest import agent, config, graph, http, memory, runs, signals, sources, stories
from digest.graph import State, Step
from digest.http import Fetcher

MODE = "daily"
MAX_NEW_STORIES = 15
STORY_KEYS = (
    "title",
    "section",
    "category",
    "blurb",
    "summary",
    "why",
    "background",
    "followup",
    "comments",
    "thread",
    "event",
    "major",
    "sources",
)
# What a run takes from outside. Saved after each run, these replay it.
REPLAYED = ("candidates", "inbox", "degraded", "reply", "fetched")


def run(day: str, replay: State) -> runs.Record:
    """Runs the daily routine for ``day`` and returns its run record.

    ``replay`` holds saved values that stand in for the steps that give them.
    """
    fetcher = Fetcher(config.settings()["fetch_max_chars"], config.settings()["transcript_max_chars"])
    given = {"day": day, "started": datetime.now(UTC), "fetcher": fetcher} | replay
    outcome = graph.run(STEPS, given)

    record = summary(outcome.state) | {"steps": outcome.steps}
    runs.append(day, record)
    if "reply" in outcome.state:
        runs.keep(day, MODE, {name: outcome.state[name] for name in REPLAYED})
    if outcome.error:
        raise outcome.error
    return record


def collect(started: datetime) -> State:
    """Gathers candidates from the watchlist and approved story requests from the signals Worker."""
    since = started - timedelta(hours=config.settings()["window_hours"])
    candidates, degraded = sources.collect(config.watchlist(), since)
    inbox: list[dict[str, Any]] = []
    if signals.available():
        try:
            inbox = signals.fetch(1)["requests"]
        except RuntimeError as error:
            degraded["inbox"] = str(error)[:200]
    return {"candidates": candidates, "inbox": inbox, "degraded": degraded}


def load(day: str) -> State:
    return {"digest": stories.load(day), "followups": memory.prune(memory.load(), day)}


def select(day: str, digest: stories.Day, candidates: list[dict[str, Any]]) -> State:
    """Keeps the candidates the archive and today's digest do not cite yet."""
    published = stories.archive_urls(day) | stories.source_urls(digest["stories"])
    return {"fresh": [item for item in candidates if item["url"] not in published]}


def ask(brief: str, fetcher: Fetcher) -> State:
    reply = asyncio.run(agent.ask(agent.load_prompt(MODE), brief, schema(), fetcher))
    return {"reply": reply, "fetched": fetcher.log}


def merge(
    day: str,
    digest: stories.Day,
    reply: dict[str, Any],
    candidates: list[dict[str, Any]],
    fetched: list[dict[str, Any]],
    followups: list[memory.Followup],
) -> State:
    """Applies the reply to a copy of today's digest.

    A proposed story enters only if it passes ``stories.vet``, and it may cite
    only URLs the run saw as a candidate or fetched. A link to a thread that is
    not open is dropped, and the story still enters.
    """
    answer = reply["answer"]
    known = {item["url"] for item in candidates}
    known |= {item["discussion"] for item in candidates if item.get("discussion")}
    known |= {entry["url"] for entry in fetched if entry["ok"]}

    dropped = [s["title"] for s in digest["stories"] if s["title"] in set(answer["drop"])]
    updated: stories.Day = digest | {"stories": [s for s in digest["stories"] if s["title"] not in dropped]}
    published = stories.archive_urls(day) | stories.source_urls(updated["stories"])
    published |= stories.archive_events(day) | stories.events(updated["stories"])
    open_ids = {entry["id"] for entry in followups if memory.is_open(entry)}

    added, rejected = [], []
    for proposal in answer["stories"][:MAX_NEW_STORIES]:
        story = {key: proposal[key] for key in STORY_KEYS if proposal.get(key)}
        if story.get("thread") not in open_ids:
            story.pop("thread", None)
        reason = stories.vet(story, updated, published, known)
        if reason:
            rejected.append({"title": str(proposal.get("title")), "reason": reason})
            continue
        updated["stories"].append(story)
        published |= stories.source_urls([story]) | stories.events([story])
        added.append(story["title"])

    # The model writes the lede before Python vets its stories, so a lede from
    # a run with a rejected story may name a story the digest does not carry.
    if answer.get("lede") and not rejected and not stories.text_issues(answer["lede"]):
        updated["lede"] = answer["lede"]
    updated["updated"] = runs.stamp(datetime.now(UTC))
    updated["stories"] = stories.ordered(updated["stories"])
    return {"updated": updated, "added": added, "dropped": dropped, "rejected": rejected}


def save(day: str, updated: stories.Day, followups: list[memory.Followup], reply: dict[str, Any]) -> State:
    """Writes the digest and the follow-ups, and links each story to the thread it opened.

    A thread opens only for a story in the digest that has no thread yet, so
    every thread page has a story and no story starts a second thread.
    """
    changes = reply["answer"]["followups"]
    unthreaded = {story["title"] for story in updated["stories"] if not story.get("thread")}
    requests = [request for request in changes.get("open", []) if request.get("story") in unthreaded]
    changed, opened = memory.apply(followups, changes | {"open": requests}, day)
    for story in updated["stories"]:
        if story["title"] in opened and not story.get("thread"):
            story["thread"] = opened[story["title"]]
    stories.save({key: updated[key] for key in ("date", "updated", "lede", "stories") if key in updated})
    memory.save(changed)
    return {}


def summary(state: State) -> runs.Record:
    """Returns the run record from whatever the run produced, even a failed run."""
    reply = state.get("reply", {})
    answer = reply.get("answer", {})
    asked = {request["id"] for request in state.get("inbox", [])}
    record = {
        "mode": MODE,
        "started": runs.stamp(state["started"]),
        "finished": runs.stamp(datetime.now(UTC)),
        "candidates": len(state["fresh"]) if "fresh" in state else None,
        "degraded": state.get("degraded"),
        "usage": reply.get("usage"),
        "tools": reply.get("tools"),
        # A failed model call gives no ``fetched``, but its fetches still count.
        "fetched": state.get("fetched", state["fetcher"].log),
        "proxy_bytes": http.proxy_bytes(),
        "added": state.get("added"),
        "dropped": state.get("dropped"),
        "rejected": state.get("rejected"),
        # The requests the run received from the signals Worker, by id, so the
        # record shows what it read even when it covered none of them.
        "requests": [request["id"] for request in state["inbox"]] if "inbox" in state else None,
        "inbox_used": [used for used in answer.get("inbox_used", []) if used in asked],
        "notes": answer.get("notes"),
    }
    return {key: value for key, value in record.items() if value is not None}


def brief(
    day: str,
    digest: stories.Day,
    fresh: list[dict[str, Any]],
    followups: list[memory.Followup],
    inbox: list[dict[str, Any]],
    degraded: dict[str, str],
) -> State:
    """Writes everything the model needs as one message."""
    settings = config.settings()
    lines = [f"Today is {day} (UTC). Now: {runs.stamp(datetime.now(UTC))}.", ""]

    lines.append("## Published today")
    lines += [f"- [{s['section']}] {s['title']} | {s['sources'][0]['url']}" for s in digest["stories"]]
    lines += ["(none yet)"] if not digest["stories"] else []

    # The whole archive window, so the model can tell a new event from one an
    # outlet reports again, and reuse the event key Python checks against.
    lines += ["", "## Published on earlier days"]
    for back in range(1, settings["archive_days"] + 1):
        earlier = (date.fromisoformat(day) - timedelta(days=back)).isoformat()
        for s in stories.load(earlier)["stories"]:
            event = f" (event: {s['event']})" if s.get("event") else ""
            lines.append(f"- {earlier} [{s['section']}] {s['title']}{event}")

    lines += ["", "## Budget"]
    lines.append(
        f"At most {settings['max_stories']} stories a day, {settings['max_section_stories']} per section."
        f" {', '.join(f'{name}: at most {cap}' for name, cap in settings['section_caps'].items())}."
        f" {', '.join(settings['uncapped_sections'])} are outside both caps."
        f" {', '.join(settings['unbudgeted_sections'])} keep the section cap but not the day's."
        f" {', '.join(f'{name}: at most {cap}' for name, cap in settings['category_caps'].items())}"
        " in every section together, except stories marked major."
    )
    counts = Counter(story["section"] for story in digest["stories"])
    lines += [f"- {section}: {count} published" for section, count in counts.items()]

    lines += ["", "## Open follow-ups"]
    for f in filter(memory.is_open, followups):
        last_note = f" | last note: {f['notes'][-1]}" if f.get("notes") else ""
        lines.append(f"- {f['id']}: {f['subject']} | watch for: {f['watch_for']}{last_note}")

    lines += ["", "## Owner story requests"]
    lines += [
        f"- {r['id']} {r['url']}" + (f"\n  {' '.join(r['note'].split())}" if r["note"] else "") for r in inbox
    ] or ["(none)"]

    lines += ["", "## Degraded sources"]
    lines += [f"- {name}: {reason}" for name, reason in degraded.items()] or ["(none)"]

    # Sites such as openai.com and reddit.com refuse the fetcher every time.
    # Without this list each run spends turns fetching the same page again.
    fetched = [entry for record in runs.load(day)["runs"] for entry in record.get("fetched", [])]
    loaded = {entry["url"] for entry in fetched if entry["ok"]}
    failed = dict.fromkeys(entry["url"] for entry in fetched if entry["url"] not in loaded)
    lines += ["", "## Pages that failed to load in earlier runs today"]
    lines += [f"- {url}" for url in failed] or ["(none)"]

    lines += ["", "## Reading profile", config.profile()]

    lines += ["", f"## Candidates ({len(fresh)}), one JSON object per line"]
    lines += [
        json.dumps({k: v for k, v in item.items() if v is not None}, ensure_ascii=False) for item in fresh
    ]
    return {"brief": "\n".join(lines)}


def schema() -> dict[str, Any]:
    """Returns the JSON schema of the model's answer, with today's vocabulary."""
    settings = config.settings()
    text = {"type": "string"}
    # The SDK validates the answer against this schema and asks the model to
    # retry, so a blurb of the wrong length is fixed instead of rejected.
    low, high = settings["blurb_chars"]
    story = {
        "type": "object",
        "additionalProperties": False,
        "required": ["title", "section", "category", "blurb", "summary", "why", "event", "sources"],
        "properties": {
            "title": text,
            "section": {"enum": settings["sections"]},
            "category": {"enum": settings["categories"]},
            "blurb": {"type": "string", "minLength": low, "maxLength": high},
            "summary": text,
            "why": text,
            "background": text,
            "followup": text,
            "comments": text,
            "thread": text,
            "event": {"type": "string", "pattern": f"^{stories.EVENT_KEY.pattern}$"},
            "major": {"enum": list(stories.MAJOR_REASONS)},
            "sources": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["label", "url"],
                    "properties": {"label": text, "url": text},
                },
            },
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["stories", "drop", "lede", "followups", "inbox_used", "notes"],
        "properties": {
            "stories": {"type": "array", "maxItems": MAX_NEW_STORIES, "items": story},
            "drop": {"type": "array", "items": text},
            "lede": text,
            "followups": {
                "type": "object",
                "additionalProperties": False,
                "required": ["open", "note", "close"],
                "properties": {
                    "open": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["subject", "watch_for"],
                            "properties": {"subject": text, "watch_for": text, "story": text},
                        },
                    },
                    "note": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["id", "note"],
                            "properties": {"id": text, "note": text},
                        },
                    },
                    "close": {"type": "array", "items": text},
                },
            },
            "inbox_used": {"type": "array", "items": text},
            "notes": text,
        },
    }


STEPS = (
    Step(collect, gives=("candidates", "inbox", "degraded")),
    Step(load, gives=("digest", "followups")),
    Step(select, gives=("fresh",)),
    Step(brief, gives=("brief",)),
    Step(ask, gives=("reply", "fetched")),
    Step(merge, gives=("updated", "added", "dropped", "rejected")),
    Step(save),
)
