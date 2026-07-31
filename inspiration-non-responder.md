---
title: Non-Responder
description: Manage a list of people whose Slack DMs and emails get an automatic non-response, and log every reply sent
thumbnail: inspiration-non-responder.svg
format: v1
---

# Non-Responder

This file is the manifest for the **Non-Responder** inspiration (slug:
`non-responder`). It is the one document a future agent reads to understand,
present, and adapt this inspiration. If you are an agent in a mind that was
created from this inspiration, this file is your script: read all of it, then
follow "How to adapt it" below.

## What it is

Manage a list of people whose Slack DMs and emails get an automatic non-response, and log every reply sent

Non-Responder is a "standing reply desk." Some people you simply never want to
respond to individually -- a persistent recruiter, a vendor who won't stop
following up, an ex-colleague -- but ignoring them outright feels worse than
sending something. This app lets you add those specific people (by name, Slack
@handle, Slack user, or email address); from then on, whenever any of them DMs
you on Slack or emails you, the app automatically sends ONE flat reply per
conversation ("Thanks, noted."), archives their message so it never lands in
your inbox, and logs the deflection with an excerpt of what they said, the
reply that went out, and a link back to the original message. Only people on
your list are ever touched -- everyone else reaches you exactly as before. When
it is running, the user sees a single web dashboard: the list of watched people,
the editable standing reply, per-channel on/off toggles for Slack and email, a
count of deflections this week, and a running log of every non-response sent.

## How it works

The snapshot includes these paths (each is a repo-root-relative path copied
from the original mind onto a clean default-workspace-template base):

- `libs/non_responder`

`libs/non_responder` is the whole app -- a Python package with two parts that
run in one process:

- A **Flask web service** (`runner.py`) that serves the management dashboard
  (`assets/index.html`) and a small JSON API for reading state, editing the
  standing reply, adding/removing people, and rendering the raw source of any
  logged message. It listens on port 8082.
- A **background watcher** (`watcher.py`), started as a daemon thread by the
  same runner, that polls Slack DMs and Gmail on an interval (every 60 seconds
  by default). On each pass it checks for new inbound messages from anyone on
  the list, sends the standing reply once per conversation, archives the
  message, and appends a log entry.

All outbound Slack and Gmail calls go through **latchkey** (`latchkey.py`,
`slack_client.py`, `gmail_client.py`): each request is made via `latchkey curl`
so the user's own session credentials are injected on the host and never enter
this process. State -- the people list, the reply config, the deflection log,
and the watcher's cursors -- persists as JSON files under `DATA_DIR` (defaults
to `runtime/non-responder/`, override with `NON_RESPONDER_DATA_DIR`).

At runtime the app is a single **supervisord** program (`[program:non-responder]`
in `supervisord.conf`) that runs `uv run non-responder`; it registers its port
with `scripts/forward_port.py --url http://localhost:8082 --name non-responder`
so the dashboard is reachable at `/service/non-responder/` in the workspace UI.
The service ships with EMPTY state -- no people, an empty log; the screenshot in
the README shows seeded sample data for illustration only.

## Prerequisites

Activation requirements: what the adopting agent must SET UP -- and must
INITIATE ITSELF during setup, before asking how to adapt -- for this
inspiration to run against the new user's own accounts/data. One line per
requirement, in this machine-readable form (greppable by `requires_`):

This app makes live Slack and Gmail calls on the user's behalf, so the adopting
agent must initiate the following latchkey permission requests during setup
(each opens an approval/login flow in the minds app -- the agent must send the
request, not merely mention it). All auth is injected by latchkey from the
user's session, so no API key or secret is stored by the app.

- requires_permission: slack-api / slack-conversations-read (user-approved;
  adopting agent initiates during setup) -- list the user's DM channels and
  read recent DM history to detect new inbound messages
- requires_permission: slack-api / slack-users-read (user-approved; adopting
  agent initiates during setup) -- look up workspace members to resolve a typed
  name or @handle into a stable Slack user id
- requires_permission: slack-api / slack-chat-read (user-approved; adopting
  agent initiates during setup) -- fetch a permalink to the deflected message so
  the log can link back to the source
- requires_permission: slack-api / slack-chat-write (user-approved; adopting
  agent initiates during setup) -- send the standing non-response reply
- requires_permission: slack-api / slack-conversations-write (user-approved;
  adopting agent initiates during setup) -- close (archive) the DM after replying
- requires_permission: google-gmail-api / google-gmail-read-messages
  (user-approved; adopting agent initiates during setup) -- find and read
  inbound mail from watched addresses
- requires_permission: google-gmail-api / google-gmail-send-messages
  (user-approved; adopting agent initiates during setup) -- send the standing
  reply as a threaded response
- requires_permission: google-gmail-api / google-gmail-write-messages
  (user-approved; adopting agent initiates during setup) -- archive the message
  (remove the INBOX label) after replying
- requires_secret: none -- all Slack and Gmail authentication is injected by
  latchkey from the user's session; the app stores no API key or token

## How to adapt it

Instructions for the NEXT agent -- the one adapting this inspiration into a
new mind. This is the `use-inspiration` skill's template path; in short:

1. Read this entire file first, especially "Prerequisites" and "Holes"
   below -- Prerequisites are your SETUP agenda, Holes are your ADAPTATION
   agenda.
2. Present the inspiration to the user in plain, non-technical language: what
   it is, what it does, and what it needs from them (name the Prerequisites).
3. Ask whether they want to use the same connectors (e.g. their own Slack).
   If YES: ACTIVATE FIRST -- initiate every `requires_permission` line NOW
   via a latchkey permission request (see the `latchkey` skill; the request
   opens the approval/login flow in the minds app), wire up any
   `requires_secret` values, start the services, and get the app showing
   THE USER'S OWN DATA. Done for a data-backed app means the user can open it
   and see their own data -- NOT that a service starts or an endpoint returns
   200. Then tell them it is live and to take a look.
4. Only AFTER that (or immediately, if they chose different connectors -- the
   swap is then the first adaptation) ask: "How do you want to adapt it?"
5. Work through each hole interactively, one at a time. Translate each into
   plain language, ask for a decision only when you genuinely need one, and
   resolve the obvious ones yourself.
6. When done, append a dated entry to "Adaptation history" below (never
   rewrite earlier entries) and commit.

## Holes

These are the design decisions the original author baked in. None of them break
at boot -- the app runs as-is -- but each is a place an adapter will likely want
to change:

- **The reply is a single flat text.** Everyone on the list gets the exact same
  string ("Thanks, noted."), edited globally in the dashboard. There is no
  per-person reply, no templating, and no variation between Slack and email. A
  richer version would let you set a different reply per person or per channel,
  or interpolate the sender's name.
- **Matching is exact and literal.** A person is matched by exact Slack user id,
  exact Slack @handle (resolved once at add-time via a unique member lookup),
  or exact lowercased email address. There is no fuzzy matching, no domain-wide
  rule (e.g. "anyone @recruiter.com"), and no matching on display name at
  message time. Adapters wanting domain- or pattern-based deflection must add it.
- **The watcher cadence and "archive after replying" behavior are opinionated.**
  It polls every 60 seconds and, after sending the one reply, always archives
  the incoming message (closes the Slack DM / removes the Gmail INBOX label) so
  it leaves your view. Both the interval and the auto-archive are hardcoded
  choices; some users will want to reply-without-archiving, or a slower/faster
  poll.
- **Single account per channel.** It talks to exactly one Slack workspace and
  one Gmail account -- whichever the latchkey session provides. There is no
  multi-account or multi-workspace support; watching a second inbox would
  require running a second instance or extending the clients.
- **No seeded data.** State ships empty; the people, log, and counts in the
  README screenshot are fictional samples. The adapter starts from a blank list.

## Adaptation history

Each mind that adapts this inspiration appends one dated entry below. Earlier
entries are never rewritten.
