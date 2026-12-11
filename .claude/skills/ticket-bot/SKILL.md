---
name: ticket-bot
description: Stage A of the Jira ticket bot. Twice a week, scrapes each watched epic (execution/tickets.py, starting with MED-408) and every descendant issue, gathers signal from Jira, Slack and Confluence, and writes drafts/tickets/<EPIC>.json with short progress comments and conservative closure proposals. Stage B (execution/post_ticket_updates.py) posts them. Use when running the ticket bot, the MED-408 scrape, or epic progress updates.
---

# Ticket Bot (Stage A)

Researches a watched epic and its whole tree, then writes one draft file per
epic. This stage never writes to Jira. Stage B validates the draft, posts
comments, adds proposal labels and closes approved tickets.

Last revised 2026-12-11.

## Run modes

- **Cron (GitHub Actions)**: `claude --print --allowedTools "Bash"`. No MCP, no
  subagents. Jira and Confluence through `execution/atlassian_read.py` or curl,
  Slack through curl. This is the default assumption below.
- **Interactive**: if the Atlassian and Slack MCP tools and the Agent tool are
  available, fan out one Sonnet research agent per open child issue, in
  parallel, and merge their findings yourself. Accept a "no signal" verdict
  only from an agent that searched Jira, Slack and Confluence.

## Hard rules

- Never call a Jira write endpoint. No comments, labels, transitions. Stage B
  owns every write.
- Never propose closure on a hunch. A proposal needs evidence a human can click.
- Never propose closing the epic while any descendant is still open.
- Never include an issue outside the epic tree. Stage B rejects it anyway.
- Never cite the bot's own comments (they start with `[ticket-bot]`) as signal.
- No em dashes or en dashes anywhere. Use a period, colon, comma or parentheses.
- Do not invent signal. An empty `updates` list is a valid result.

## Required env

`ATLASSIAN_EMAIL`, `ATLASSIAN_API_TOKEN`, `ATLASSIAN_SITE`. Optional
`SLACK_BOT_TOKEN` (`search:read`, `channels:history`). Without Slack, run Jira
and Confluence only and say so in the run report.

## STEP 1: SCOPE AND WINDOW

For each epic in `WATCHED_EPICS` (`execution/tickets.py`):

1. Build the tree level by level, two levels below the epic (child, then sub-task):

   ```bash
   cd execution
   python3 atlassian_read.py issue MED-408
   python3 atlassian_read.py jql 'parent = MED-408 ORDER BY key' 100
   python3 atlassian_read.py jql 'parent in (MED-410, MED-411) ORDER BY key' 100
   ```

2. WINDOW_START = creation date of the newest `[ticket-bot]` comment on the
   epic (read it with the comment curl below). If there is none, use today
   minus 4 days. WINDOW_END = today. Runs fire Monday and Thursday, so the
   window is normally 3 or 4 days and never overlaps the previous run.

## STEP 2: GATHER SIGNAL (per issue in the tree)

Only use signal created inside the window.

**Jira** (always). For each issue updated since WINDOW_START:

```bash
# full detail: description + last 5 comments
python3 atlassian_read.py issue MED-411

# status changes in the window
curl -sS -u "$ATLASSIAN_EMAIL:$ATLASSIAN_API_TOKEN" -G \
  -H "Accept: application/json" \
  --data-urlencode 'maxResults=50' \
  "https://$ATLASSIAN_SITE/rest/api/3/issue/MED-411/changelog"

# comments, newest first
curl -sS -u "$ATLASSIAN_EMAIL:$ATLASSIAN_API_TOKEN" -G \
  -H "Accept: application/json" \
  --data-urlencode 'orderBy=-created' --data-urlencode 'maxResults=20' \
  "https://$ATLASSIAN_SITE/rest/api/3/issue/MED-411/comment"
```

Also read issue links (`fields=issuelinks` on the issue GET) and dev-panel
mentions in comments (merged PRs, releases). A linked ticket in another
project moving to Done is valid signal for the MED ticket it blocks.

**Slack** (if token). Search each issue key, and the epic summary's key nouns
once:

```bash
curl -sS -G -H "Authorization: Bearer $SLACK_BOT_TOKEN" \
  --data-urlencode "query=MED-411 after:$WINDOW_START_MINUS_1 before:$WINDOW_END_PLUS_1" \
  --data-urlencode 'count=20' \
  https://slack.com/api/search.messages
```

Slack `after:` and `before:` are exclusive, hence the minus and plus one day.

**Confluence**:

```bash
python3 atlassian_read.py cql 'text ~ "MED-408" AND lastmodified >= "WINDOW_START"' 25
```

## STEP 3: DECIDE

### Progress comments (`updates`)

- **Epic**: one roll-up comment whenever anything in the tree moved. Lead with
  counts (`4 of 9 done`), then what moved, then blockers. At most 600 chars.
- **Child or sub-task**: comment only when there is signal from OUTSIDE that
  ticket (Slack, Confluence, a linked ticket, a merged PR). Restating the
  ticket's own comments back onto it is noise. Skip it.
- No comment on an issue with nothing new. Silence is correct.
- Plain text, past tense, concrete: who, what, date, ticket key. Every claim
  backed by a URL in `sources`.

Example body:
`4 of 9 done (MED-411, MED-413 closed this window). MED-415 PR merged 9 Dec, awaiting QA. Blocker: MED-417 waits on legal review of the vendor contract (LEGAL-6602).`

### Closure proposals (`close_proposals`)

Propose only when one of these is true, and cite the evidence:

1. All of the issue's descendants are Done, and the parent has no open
   work stated in its description or recent comments.
2. An assignee, reporter or PM stated the work is shipped, merged, released
   or complete (in Jira or Slack), inside the window.
3. The linked delivery ticket (PR, release, dev ticket) is Done and nothing in
   this ticket's scope remains.

Do not propose when:

- Language is soft: "almost done", "should be ready", "in review", "just QA left".
- The issue is merely stale. Stale is not Done. List stale issues (no activity
  for 30+ days) in the run report only, so a human can decide Won't Do.
- The issue already carries `bot-proposed-done` or `close-approved`.
- It is the epic and any descendant is open.

`reason` is at most 400 chars and names the trigger (1, 2 or 3) in words.

## STEP 4: WRITE THE DRAFT

Write `drafts/tickets/<EPIC>.json` (gitignored). Create the directory if needed.

```json
{
  "epic": "MED-408",
  "generated_at": "2026-12-11",
  "window_start": "2026-12-08",
  "updates": [
    {"key": "MED-408", "body": "4 of 9 done ...", "sources": ["https://xsolla.atlassian.net/browse/MED-411"]}
  ],
  "close_proposals": [
    {"key": "MED-413", "reason": "All 3 sub-tasks Done; assignee confirmed release in #channel on 9 Dec.",
     "evidence": ["https://xsolla.atlassian.net/browse/MED-413", "https://xsolla.slack.com/archives/..."]}
  ]
}
```

Before finishing, self-check: valid JSON, every key in the tree, no body over
600 chars, no reason over 400 chars, no em or en dash, no duplicate update keys.

## STEP 5: RUN REPORT

Print to stdout, short:

- Epic, window, tree size, done count.
- Issues commented on and why, issues skipped.
- Closure proposals with trigger.
- Stale issues (30+ days, no activity) for a human to review.
- Sources that failed (Slack missing, 4xx), so a thin run is visibly thin.

## How closure works end to end

1. Stage A proposes. Stage B comments `[ticket-bot] Proposed for closure: ...`
   and adds the label `bot-proposed-done`.
2. A human reviews. To approve, add the label `close-approved`. To dismiss,
   remove `bot-proposed-done`.
3. Next run, Stage B finds `close-approved`, transitions the issue to Done,
   verifies the status via the API, removes both labels and comments.
