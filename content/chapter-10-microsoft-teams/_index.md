---
title: "Microsoft Teams and FortiSOAR"
linkTitle: "Teams and FortiSOAR"
weight: 100
description: "What FortiSOAR does with Microsoft Teams: approvals, multi-question forms, channel cards, threads and chat commands, with the playbooks behind each one and the card-delivery path that carries a prompt out to Teams and a click back to the box."
tags: ["hands-on", "knowledge"]
---

FortiSOAR runs the playbook. Teams is where the people are. Together they let an analyst or an on-call
engineer answer a decision that a playbook needs, in the chat tool they already have open, while the
playbook waits.

This chapter walks the use cases one page at a time. Each page shows the playbook behind the flow, and
the picture comes from a live run on a FortiSOAR appliance.

## What the bot does and why

Microsoft's app-only Graph permissions cannot post channel or chat messages: Microsoft returns **401**
for those calls. So the cards come from a **FortiSOAR Lab Bot** registered in Teams, and the bot carries
every card, thread and reply. The FortiSOAR side sends the manual input; the bot posts the card; a click
resumes the run.

## Before you start

- A FortiSOAR appliance with the Microsoft Teams v2 connector and the three form playbooks
  (the **Teams Forms Lab** collection). [Setup, section 3.1](01-setup-and-requirements#31-download-and-install-the-connector-and-the-form-playbooks)
  downloads both -- from this chapter or from [soarshelf](https://soarshelf.pages.dev) -- and walks
  the upload and import.
- The Microsoft 365 side stood up: two Entra app registrations, the Azure Bot with its Teams channel,
  the app package installed, and a test team. [Setup](01-setup-and-requirements) walks every piece, on
  the Microsoft tenant side and the FortiSOAR side, plus the card-delivery path between them.
- The standalone sender, receiver and listener running on your workstation and in Azure, so clicks
  reach FortiSOAR. Their code lives in this repository:
  [`tools/teams-standalone-listener`](https://github.com/ftnt-dspille/fsr-noc-automation/tree/main/tools/teams-standalone-listener).

## The pages

1. [NOC change and outage](02-noc-change-and-outage): a maintenance-window approval, then an outage acknowledgement.
2. [SOC containment and handoff](03-soc-containment-and-handoff): a containment approval with a reason, a phishing verdict, then severity and assignee.
3. [Teams Ask One Question](04-teams-ask-one-question): the reusable child that asks one question and returns the answer.
4. [Channel cards and answers](05-channel-cards-and-answers): the controls a card shows, and how an answer updates the card in place.
5. [Chat commands: status and ack](06-chat-commands): reading an incident and acknowledging it from the channel.
6. [Connector ops reference](07-connector-ops-reference): posting through the bot, team and channel lookup, and why app-only Graph posting is blocked.
7. [Build a new use case](08-build-a-new-use-case): when a prompt needs Manual Input and when connector operations are enough, and how a new card flow gets built.

{{% children %}}
