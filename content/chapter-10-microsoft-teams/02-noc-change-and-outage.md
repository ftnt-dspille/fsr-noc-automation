---
title: "NOC change and outage"
linkTitle: "NOC change and outage"
weight: 20
description: "The NOC Change and Outage playbook: a maintenance-window approval, an outage acknowledgement with an ETA, and customer impact that notifies a team."
tags: ["hands-on", "knowledge"]
---

**NOC Change and Outage** is one playbook for a network change and, if the change goes wrong, the outage that
follows. It starts from a manual trigger and runs its approval in Teams.

![NOC Change and Outage in the designer](01-noc-change-and-outage.png?height=500px)

## What the flow does

1. **Window Start** references a child playbook that asks for the maintenance window's start.
2. **Change Approval** is an approval step. **Approve** continues; **Reject** goes to **Change Rejected**, a Set Variable step that records the rejection.
3. **Outage Ack** is a manual input: the on-call engineer acknowledges the outage.
4. **ETA** and **Customer Impact** reference the same child question playbook used on the SOC side.
5. **Impact Decision** routes on the answer: the **Customer impact** branch continues to the notification steps, and **Else** takes the other path.

The branch the run takes is visible in its step list. A rejected change never reaches the outage questions.

## What the channel shows

**Change Approval** posts a card with a reason box and **Approve** and **Reject**. Once you answer, the card changes
in place to **Answered by**, with the reason under the question.

![The change approval card](11-noc-approve-card.png?height=500px)

The answer is a card click like any responder's: type the reason, press **Approve** or **Reject**.
Nothing else to do  --  the flip to the answered rendering is the bot editing the same message, which
is why the channel shows one card per approval instead of the answer as a second message.

![The approval card after the answer](12-noc-approval-answered.png?height=500px)

**Outage Ack** asks you to acknowledge the outage, then **ETA** asks for the time service is expected back. Both
answers land on their cards the same way.

![The ETA card answered](13-eta-answered.png?height=500px)

When customers are affected, the run asks **On-call escalation**. **Accept** takes the escalation and then asks
for the minutes until you acknowledge. **Decline** asks for a reason instead.

![The on-call escalation card](15-oncall-escalation-card.png)

## You are done when

- The card for **Change Approval** appears in the channel, and a click on **Approve** or **Reject** moves the run on.
- The run's steps show the branch taken.
