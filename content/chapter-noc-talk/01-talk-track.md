---
title: "Talk track"
weight: 1
---

Pictures for the talk track are staged here by the noc-talk chapter.

## Threat feed: FortiSOAR to the FortiGate (TAXII)

Before the call, pre-publish one indicator (the refresh takes about two and a half minutes). Then, live, publish a second one and show the block.

**Clicks, FortiSOAR**

1. Open Intelligence > Threat Intel Management > Feed Configurations. Show the TAXII Server is on.
2. Open the dataset "Block List (IP Address)" (the TAXII collection). Show the indicators it serves.
3. Open Threat Intel Feeds and click + to add an indicator. Set Value, Type of feed IP Address, Confidence 85, Reputation Malicious, Source "NOC demo TAXII proof". Save. The indicator carries its STIX pattern, which the demo sets for you.

**Clicks, FortiGate (through FortiManager)**

4. Open the FortiGate, Security Fabric > External Connectors. Show the external resource snow-feed-stix-159 (address, STIX from FortiSOAR). Say the refresh interval is one minute.
5. Open Policy & Objects > Firewall Policy. Show snow-feed-stix-block (deny, port3 to port1, logging on) and snow-feed-quarantine-block above the allow policies.

**Clicks, pc-1**

6. Open the pc-1 console. Run the probe to the indicator's address. It times out.
7. Open Log & Report > Forward Traffic on the FortiGate. Filter on the destination address. Show action deny with policy snow-feed-stix-block.

**Talk track**

- "FortiSOAR is the threat intel source. Creating the indicator here is the block action. Nothing is pushed to the firewall."
- "The FortiGate subscribes to FortiSOAR's TAXII feed. It pulls on its refresh, about every couple of minutes."
- "The indicator shows up in the FortiGate's list after the refresh. Now pc-1 tries it and the firewall drops it. The log says why: this policy, this feed."
- "Remove the indicator and it leaves the list on the next refresh."
- If the refresh is slow: "The feed refreshes on an interval, so I pre-published this one. You can see it in the list already."

**Reset**

Demo indicators carry the source "NOC demo TAXII proof". The reset step that deletes them is not in the playbook yet; delete them by hand before a rehearsal.
