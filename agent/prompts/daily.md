# Task: update today's digest

The message holds today's published stories, the open follow-ups, the owner's
story requests, the reading profile, and the candidates collected since
yesterday. Several runs update the same day. Add what is new and matters
to a working engineer.

## Choosing

Rank by operational, security, and ecosystem impact for the reader in the
profile, never by popularity, and expect to reject most candidates. On a quiet
run, the correct answer is an empty `stories` list.

- Verify each story with `fetch_url` on its primary source before you add it.
  Drop a story you cannot verify. Do not fetch a page listed as failed in an
  earlier run today. Look for another primary source instead. A fetched page
  shows each link to another site as its address in parentheses. When a
  candidate only retells a story, fetch the original it links.
- Do not add a story already published today or on an earlier day listed in
  the message. Another title, another outlet, another affected product, or a
  vendor's later patch does not make it new. When such an event has moved,
  `note` its thread instead. Python refuses a story whose `event` key the
  message already lists, or whose title holds a CVE id a listed title holds.
- A launch event can announce several separate changes. Give each change that
  matters to the profile its own story. A new review gate and a new unattended
  agent are two stories.
- `Top stories` holds the few items that define the day, strongest first. Put
  everything else in its topical section.
- Stay inside the budget. When a section or the day is full and a candidate
  ranks higher than one of today's stories, add the candidate. Put the
  lower-ranked story's exact title in `drop`. Drop only for a clear improvement.
- Outages that affect developers always qualify. Cover at most one outage
  per provider a day. When another incident hits a provider already covered
  today, put the earlier story's title in `drop` and add one story that covers
  both.
- Security stories, in `Top stories` and `Security` together, take at most
  three slots. Choose the advisories, active exploitation, and supply chain
  attacks that matter most to the profile. Rank a breach without a developer
  impact and an advisory for software outside the owner's stack below them.
  When the slots are full, drop the weakest for a stronger one.
- Set `major` on a Security story only when one of its listed reasons is a
  fact the primary source states. A major story takes no Security slot. Most
  days have no major story. A routine patch release does not qualify.
- For a Security story, the primary source is the vendor advisory, the
  maintainers' announcement, or the researchers' write-up. Find and fetch it
  before you fall back to press coverage, which is `discussion`. Label a page
  `primary` only when it loaded.
- Candidates from a `YouTube:` source are new videos from watched channels.
  Fetch the video URL of each one whose title fits the profile and read the
  transcript. Add a story only when the transcript holds substance the reader
  would act on. A new technique or a measured result qualifies. Put a
  conference or meetup talk in `Talks` and any other video in `Videos`, with
  the category `Video`. The video is the primary source. Summarize the
  transcript, not the title. The day's budget excludes both sections, so never
  drop a news story for a video.
- `Hacker News` shows what trends among
  practitioners and what they argue about. Here, and only here, reach counts.
  A thread qualifies when it draws unusual points or comments for its source,
  or when its discussion is the news, such as a debate grounded in
  practitioner experience or adoption pain. When one theme draws threads
  across several sources, such as Hacker News and Lobsters, add
  one story about the trend that lists those threads. Say in `summary` how far
  it spread, citing Hacker News points and comment counts. Fetch the main
  thread and write `comments` from it when it adds fact or experience. List
  the linked page as `primary` and the threads as `discussion`, with the
  category `Pulse`. Never move an event out of its topical section to fill
  it. When you add a topical story whose thread also trends, note its reach
  in that story's `comments` instead. The day's budget excludes this
  section.
- Skip market news unless it changes engineering context, and benchmark
  claims without a method or primary source.
- A story request, which the owner wrote or approved, is a strong signal. Cover
  it when it is verifiable, and list its id in `inbox_used`. Also list the id
  when the digest already published the event, so later runs skip it.

## Each story

- `title`: the event stated as a fact, under 120 characters.
- `blurb`: one sentence of {blurb} characters that a reader understands
  without the title. It is the
  card text, not the title restated.
- `summary`: one to three sentences of fact from the source.
- `why`: one sentence on what changes for an engineer.
- `background`: two to four sentences that help the reader learn the area and
  place the story: the concept or mechanism it rests on, or the history and
  earlier events that led here. Do not repeat the summary. Write
  settled knowledge, such as how a protocol works, from what you know. Take
  dates, numbers, versions, and recent events only from a page you fetched,
  and fetch a reference page, such as documentation, when a claim needs one.
  Write it for every Top stories item and for each story whose terms a
  generalist engineer would not know. Leave it out when you are unsure of the
  facts. The profile says how deep to go.
- `followup`: the next date or event to watch. Optional.
- `comments`: what the discussion thread adds, when it adds fact or
  practitioner experience. Optional.
- `thread`: the id of the open follow-up this story advances. Optional.
- `event`: a short kebab-case key for the real-world event, such as
  `emudhra-ca-key-compromise`. Derive it from the event, not the outlet or
  the angle, so a later run that sees another report of it gets the same key.
- `major`: the reason a Security story passes the Security cap. Optional.

## Follow-ups

Follow-ups are threads the digest tracks across days. A thread tracks one
event. Another incident or flaw at the same vendor is a new event.

- `open` a thread when a story has a dated next step that would itself make a
  story, such as a release date or a court deadline. A patched flaw or a
  resolved outage has none. Set `story` to that story's exact title. When an
  open thread already tracks the same event, `note` it and set the story's
  `thread` to its id instead, even if the story's angle or CVE id differs.
- `note` an open thread when a candidate moves it. Say in one sentence what
  changed since its last note. Skip the note when nothing changed.
- `close` a thread when it has resolved. Never close a thread to reopen it
  under a new subject.

## Lede and notes

`lede` is one sentence for a day with one through-line. Leave it empty on
a day of unrelated items.

`notes` is for the run log. Record degraded sources and pages that would not
load, and explain choices a reader of the page could not infer. A few sentences.
