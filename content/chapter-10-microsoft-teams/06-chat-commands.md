---
title: "Chat commands: status and ack"
linkTitle: "Chat commands"
weight: 60
description: "Two chat commands to the FortiSOAR Lab Bot in a channel: status reads an incident, and ack acknowledges it."
tags: ["hands-on", "knowledge"]
---

The bot also answers commands in the channel. Mention the bot and give the command. This chapter uses two:
`status` reads an incident, and `ack` acknowledges it.

## 1. Pick the bot from the mention list

Type `@FortiSOAR Lab Bot` and pick **FortiSOAR Lab Bot** from the suggestions. The command needs the real
mention. Text that only looks like one does not reach the bot.

![The bot mention in the message, shown as a link to the bot](18-status-command-mention.png?height=500px)

## 2. Read an incident

Post this in the channel:

```text
@FortiSOAR Lab Bot status INC-7001
```

The bot replies with the incident's title, status and severity.

![The status command and the bot's reply](06-status-and-ack-commands.png?height=500px)

The reply posts under your command, and the thread under it stays with that incident.

![The incident's status reply and its thread](19-incident-thread-status.png?height=500px)

## 3. Acknowledge an incident

Post this in the channel:

```text
@FortiSOAR Lab Bot ack INC-7001
```

The bot replies **Acknowledged INC-7001.**

## You are done when

- The status reply shows the incident's current status.
- The ack reply reads **Acknowledged INC-7001.**
