---
title: "Channel cards and answers"
linkTitle: "Channel cards and answers"
weight: 50
description: "How a FortiSOAR manual input reaches a Teams channel as a card, which controls the card shows, and how the answer updates the card in place."
tags: ["hands-on", "knowledge"]
---

A manual input in these playbooks reaches the **alerts** channel as a card from the **FortiSOAR Lab Bot**. Each card
asks one question. The run waits on the card until someone answers it, then the run moves to its next step.

![The containment card in the alerts channel](05-alerts-channel-card.png?height=500px)

## The controls a card shows

The control on the card follows the kind of question:

- **Text area** for a reason or a note, as in the containment reason.
- **Choice set** for a fixed list, as in the severity dropdown.
- **Date and time** for a window or a deadline: a date picker and a time list.
- **Checkbox** for a yes or no, as in the escalation and customer-impact questions.

![A text answer filled in before submit](07-card-inputs-filled.png?height=500px)

A choice set renders as the card's dropdown: open it, pick, and the value stays until **Submit**.

![The severity dropdown open](09-severity-choice-set.png?height=500px)

Date and time arrive as two controls side by side  --  the picker for the date, the scrolling list for
the time.

![The maintenance window's date and time pickers](10-noc-date-time-pickers.png?height=500px)

## How an answer lands

1. Fill the control and press the card's button, for example **Approve** or **Submit**. The bot replies
   **Input submitted successfully**.
2. The card changes in place to **Answered by** your name, then the input id, then each question with its answer.

![A card updated in place to Answered by](08-card-answered-in-place.png?height=500px)

A card with a required control does not submit until the control has a value. A checkbox left unticked
shows a required-field message on the card.

## You are done when

- The card shows **Answered by** and the answer under each question.
- The next card for the run appears in the channel, or the run finishes.
