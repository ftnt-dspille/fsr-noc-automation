---
title: "Teams Ask One Question"
linkTitle: "Teams Ask One Question"
weight: 40
description: "The reusable child playbook that turns one card spec into one Teams question and returns the answer to the parent flow."
tags: ["hands-on", "knowledge"]
---

**Teams Ask One Question** is a reusable child. A parent playbook passes it a card spec, and it returns the answer.
Two playbooks in this collection reference it, so a change to the question types changes both flows.

![Teams Ask One Question in the designer](03-teams-ask-one-question.png?height=500px)

## How it works

1. **Start** is a referenced start: the parent passes the card spec in.
2. **Route Kind** is a decision on the question kind: **text**, **textarea**, **integer**, **email**, **url**,
   **checkbox**, or **datetime**. Each kind has its own manual input, so the card shows the right control.
3. Each **Ask** step submits its answer to an **Export** set-variable step, and the export becomes the child's output.

