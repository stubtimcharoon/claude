"""Single source of truth for the Jira epics the ticket bot watches.

The ticket bot scrapes each epic and every descendant issue (children, and their
sub-tasks) twice a week, posts a short progress comment where there is new signal,
and proposes closure for work that looks finished. It never closes a ticket on its
own judgment: a human approves by adding APPROVE_LABEL.
"""

# Epic key -> human name. Add an epic here to put it under watch.
WATCHED_EPICS = {
    "MED-408": "MED-408",
}

# Every bot comment starts with this tag so later runs (and people) can tell it apart.
BOT_TAG = "[ticket-bot]"

# Bot adds this when it proposes closure. A human removes it to dismiss the proposal.
PROPOSED_LABEL = "bot-proposed-done"
# A human adds this to approve. The next run transitions the ticket to Done.
APPROVE_LABEL = "close-approved"

MAX_COMMENT_CHARS = 600
MAX_REASON_CHARS = 400
# Skip a progress comment if the bot already commented on that issue this recently.
# Twice a week means runs are 3 to 4 days apart, so 48h only blocks same-cycle reruns.
REPOST_COOLDOWN_HOURS = 48
# Descendant levels below the epic: child (1) and sub-task (2).
MAX_DEPTH = 2
