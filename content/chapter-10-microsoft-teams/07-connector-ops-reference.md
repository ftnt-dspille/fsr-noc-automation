---
title: "Connector ops reference"
linkTitle: "Connector ops reference"
weight: 70
description: "The Microsoft Teams v2 connector steps behind these flows: posting through the bot, team and channel lookup, and meetings. App-only Graph posting is blocked, which is why the bot carries the cards."
tags: ["hands-on", "knowledge"]
---

These flows use the **Microsoft Teams v2** connector. This page lists the parts the flows depend on, and what they
can and cannot do.

## Posting through the bot

Microsoft's app-only Graph permissions cannot post channel or chat messages. Calls that try it return **401**.
So every card, thread and reply goes through the **FortiSOAR Lab Bot**, which is registered in Teams. The
FortiSOAR side sends the manual input, the bot posts the card, and a click on the card resumes the run.

The bot operation (`send_message_or_approval_form_to_bot`) has two faces: the embedded form card  --  the
`Manual Input Form` type the manual-input delivery renders  --  and plain text, the `Text Message` type the
playbooks' replies send after a resume.

## Team and channel lookup

The **Find Escalation Team** step finds a team by its display name through Graph, with a `displayName` filter on the
groups endpoint. The cards then go to that team's channel.

The **Find Escalation Team** step on the **High or critical** path had a fault in the early v2 builds; it is
fixed in the [microsoft-teams](https://github.com/ftnt-dspille/microsoft-teams) repo (live-verified) and ships in
the 4.1.0 package. If your box still runs an older build and the step fails, route the run through Medium or Low
severity until you upgrade.

## Meetings

The connector has meeting operations. The flows in this chapter do not use them.

## The connector's operations

The connector carries 36 operations, grouped here by the job they do in a playbook:

| Group | Operations | Job in a playbook |
|---|---|---|
| Teams and channels | `create_team`, `update_team`, `archive_team`, `unarchive_team`, `clone_team`, `get_team`, `list_user_joined_teams`, `get_groups`, `create_channel`, `get_channel` | stand up, change, or find the team and channel a flow addresses  --  the lookup **Find Escalation Team** does |
| Membership | `add_member`, `add_owner`, `remove_group_member`, `remove_group_owner`, `get_group_member`, `get_group_owner` | manage who is in the team or channel |
| Messages | `send_message`, `reply_messages`, `messages_mention`, `get_channel_messages`, `get_replies_to_channel_message` | the reads work app-only; the posting variants are the 401 the section above describes  --  anything user-visible goes through the bot operation |
| Chats | `send_chat`, `get_chat_messages`, `get_users_all_messages` | same split: reads work, posting is refused app-only |
| Bot | `send_message_or_approval_form_to_bot` | the one posting path that works  --  form cards and text messages as the registered bot |
| Meetings | `create_meeting`, `get_meeting`, `update_meeting`, `delete_meeting` | schedule and manage meetings from a playbook |
| Users and groups | `create_user`, `update_user`, `delete_user`, `get_users`, `list_users`, `create_group`, `delete_group` | directory CRUD behind the people-facing flows |

## You are done when

- You know which step posts through the bot and which step only reads Graph.
- You can find the operation a new flow needs in the table.
