---
title: "Build a new use case"
linkTitle: "Build a new use case"
weight: 80
description: "How a new Teams use case gets built: when a prompt needs Manual Input and when plain connector operations are enough, what a card carries, where the card lands, and who the answer says it came from."
tags: ["hands-on", "knowledge"]
---

Every Teams use case in this chapter is one of two shapes: a playbook that **waits for a person**, or a playbook
that **acts in Teams**. Pick the shape first  --  the rest follows.

## First decision: does the run need an answer?

- The run **waits**  --  an approval, a filled form, a choice that routes the flow. That is a **Manual Input**
  step wired to the Teams channel (the wiring is [section 3.3 on the setup page](/chapter-10-microsoft-teams/01-setup-and-requirements#33-wire-every-manual-input-step-to-the-teams-channel)).
  The platform pauses the run, renders the form as a card, resumes on the click, deletes the card, and runs
  the timeout branch if nobody answers.
- The playbook **acts**  --  create the team or channel, post a notice, look up a team, schedule a meeting.
  That is a connector operation step, and no manual input is involved.

The connector cannot replace the manual-input half. A card a connector operation posts is a static message:
its buttons carry no routing, nothing listens for the click, and nothing resumes a run. The wait  --  pause,
one-click-one-answer, the in-place card update, the timeout  --  is what the manual-input machinery provides.
The connector owns everything around the wait: the [connector ops reference](/chapter-10-microsoft-teams/07-connector-ops-reference)
lists what it can do on its own.

| You want | Use |
|---|---|
| A person to answer, and the run to wait for it | Manual Input wired to the Teams channel |
| A notice in a channel, no answer expected | the bot operation, `Text Message` type |
| A team or channel stood up, or found by name | connector operations (`create_team`, `create_channel`, the lookups) |
| What happened in a channel or chat since the last look | the read operations |
| A meeting scheduled from a run | the meeting operations |

## The answer path, two shapes

**Direct.** Add the Manual Input step, build its form  --  the questions and the buttons the answers route on  -- 
and wire the channel list. Right shape for a one-off prompt inside one playbook.

**Reusable.** Pass a card spec to the [Teams Ask One Question]
(/chapter-10-microsoft-teams/04-teams-ask-one-question) child and take the answer back as its output. The spec is the card in miniature: a title, a description, one input variable with a kind  --  `text`,
`textarea`, `integer`, `email`, `url`, `checkbox`, or `datetime`  --  and the buttons. A multi-question flow
composes the child: the SOC playbook asks the verdict, then severity, then assignee, each through its own
call. The demo collection's playbooks are the worked examples  --  open one in the designer and read the spec
it passes.

## Where the card lands

The connector resolves the target conversation in order: the bot operation's explicit `conversation_id`
parameter when a playbook step calls it directly, then the bot context of the conversation the run was
triggered from, then the step's recipients field  --  which for the Teams channel holds the conversation id,
not an email address ([section 3.3](/chapter-10-microsoft-teams/01-setup-and-requirements#33-wire-every-manual-input-step-to-the-teams-channel)
has the details).

Then the audience rule: a card in a 1:1 chat can only be answered by its recipient; a card in a channel can
be answered by anyone in it. A prompt that needs a named approver goes to their chat  --  per-recipient delivery,
which also settles the identity question below.

## What the card carries, and what a click does

None of this is rebuilt per playbook  --  it is what the channel wiring buys:

- Each input variable becomes the matching Adaptive Card input: a text box, a choice set, the date and time
  pickers, a toggle.
- Each response-mapping option becomes a submit button whose payload carries the step routing  --  that is how
  **Approve** and **Reject** take different paths in the same run.
- A required control blocks submit until it has a value.
- The card is deleted the moment a submit lands; a second click answers **"This input request is already
  submitted or the relevant playbook is terminated!"**  --  dedupe doing its job.

## Who the answer says it came from

The audit trail will not name the Teams responder: bot-channel resumes are machine calls, and the clicker's
identity stops at the listener. Three ways to still have it:

1. **Per-recipient delivery**  --  one card into each approver's 1:1 chat. The conversation identifies the
   responder by construction.
2. **Keep the approval on FortiSOAR**  --  deliver to internal users through the UI or authenticated email, and
   use Teams for notification only. The audit trail then names the responder.
3. **This chapter's listener**  --  it injects the clicker's identity into the resume, so the step's variables carry
   `responder_aad_object_id` and `responder_display_name` ([section 4.2](/chapter-10-microsoft-teams/01-setup-and-requirements#42-inbound-click-to-resume)).

Pick per use case: an approval that must be provable wants option 2; an acknowledgement wants 1 or 3.

## Test it

1. Trigger the playbook against a demo record.
2. Answer the card in the demo team; the [Channel cards and answers]
   (/chapter-10-microsoft-teams/05-channel-cards-and-answers) page shows what each control does and how the
   answer updates the card in place.
3. Check the run: the step's variables carry the submitted values (and the responder keys when this chapter's
   listener resumed it).
4. Nothing arrives? The setup page's [troubleshooting table](/chapter-10-microsoft-teams/01-setup-and-requirements#7-troubleshooting)
   works from the top  --  the unwired `CHANNEL_IRI` placeholder and the missing personal install are the two
   most common stops.

## You are done when

- A new or copied playbook asks its question in Teams and resumes on the click.
- You know which of your steps wait on a person and which just act  --  and why a connector-posted card cannot
  do the waiting.
