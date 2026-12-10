---
title: "Demo: ServiceNow Changes to FortiManager"
linkTitle: "ServiceNow NOC Demo"
weight: 87
description: "Present two ServiceNow-driven NOC use cases: a quarantine threat feed that FortiGates block, and an approved firewall rule change that FortiSOAR builds, installs and closes through FortiManager."
---

ServiceNow is where the NOC already works. In this demo FortiSOAR turns two everyday ServiceNow records into FortiManager changes, with approvals and guards, and writes the result back to ServiceNow. Nobody logs in to a firewall.

**What You'll Learn:**

- Sync quarantined ServiceNow assets into a FortiManager threat feed that a FortiGate blocks
- Turn an approved ServiceNow firewall rule change into a FortiManager policy, installed to the FortiGate behind a human approval
- Close the change in ServiceNow with the evidence, and show the deny, hold and error branches

**Tested with:** FortiSOAR 8.0.1, FortiManager and FortiGate 7.6, the FortiManager JSON-RPC and ServiceNow connectors, the FortiManager ZTP Flow solution pack 1.2.0, and a mock ServiceNow (Table and change APIs).

This demo builds on the [Policy Request Automation](../chapter-08-policy-automation/) lab: the same Policy Request playbooks do the FortiManager work, and ServiceNow becomes the front door.

## What you need

* **FortiSOAR** with the FortiManager JSON-RPC and ServiceNow connectors configured, and the **FortiManager ZTP Flow** solution pack installed from the Content Hub.
* **FortiManager** managing one **FortiGate**, with a policy package for it. The package holds a deny policy for the threat feed above the last explicit allow.
* **ServiceNow** (or a mock of its Table and change APIs) with a standard change template for firewall rule requests, and server CIs that carry a quarantine flag and an IP address.
* The playbooks from the **ServiceNow NOC** collection on soarshelf: the threat feed sync, the firewall rule change bridge, and Policy Request Automation.

---

## How it works

| Use case | ServiceNow record | FortiSOAR | FortiManager and FortiGate |
|---|---|---|---|
| Threat feed | Server CIs with the quarantine flag set | **Sync All Threat Feeds** checks FortiManager health, reads the flagged CIs and writes their IPs to a feed file | The FortiGate external resource refreshes from the feed file; the deny policy blocks the addresses with no install |
| Firewall rule change | An approved standard change with the rule fields | **NOC - Firewall rule change** checks the approval and the change window, then creates a Policy Request | Policy Request Automation builds the addresses, service and policy, places the policy, and installs the package after a human approval |

When the Policy Request finishes, **NOC - Firewall rule result** writes the outcome to the change: completed changes close with close code **successful** and an evidence note; held and failed ones get a note and stay open.

{{% notice note %}}
FortiManager installs use `track_task: true` on the connector's execute operation. The connector opens and closes a FortiManager session per call; without task tracking the session ends while the install runs and FortiManager fails it with **get install scripts error**.
{{% /notice %}}

## 1. Prepare before the audience joins

1. Clear the test policies a previous run left in the FortiManager package, and install the package so the FortiGate matches.
2. Seed four changes in ServiceNow from the firewall rule template: one approved inside its window (success), one whose address already exists (reuse), one with a closed window (guard deny), and one to hold for review. Note their numbers.
3. Reset the quarantine flags to the two seed servers so the threat feed starts from a known list.
4. Open these tabs:
   * ServiceNow: the change list and the server CI list
   * FortiSOAR: the **Policy Requests** module, the **NOC - Firewall rule change** playbook, and the pending decisions tray
   * FortiManager: the policy package for the FortiGate

**You are done when** the FortiGate shows only the feed deny policy and the allow policy, and the four changes are open in ServiceNow.

![The ServiceNow change list with the seeded firewall rule changes](mock_change_list.png?height=500px)

## 2. Part 1: threat feed (3 minutes)

1. In ServiceNow, set the quarantine flag on one more server CI. Say: "the asset team flags a machine."
2. In FortiSOAR, run **Sync All Threat Feeds**. Point out the FortiManager health check first, then one child run per feed.
3. In FortiManager, show the feed file `snow-feed-quarantine.txt` with the new address, and the FortiGate deny policy that uses it. Say: "no policy change and no install; the FortiGate just refreshes the list."

**You are done when** the new address is in the feed file. On the FortiGate, `diagnose sys external-address-resource list` shows it as valid.

## 3. Part 2: firewall rule change (7 minutes)

1. In ServiceNow, open the success change. Show that it is a standard change, approved, inside its window, with the sources, destinations and port.
2. In FortiSOAR, run **NOC - Firewall rule change** with **change_number** set to that change and **ci_name** set to `FortiGate-Edge-01`. Walk the graph: find the change, check the approval, check the window, create the Policy Request.

   ![The NOC - Firewall rule change playbook in FortiSOAR](fsr_bridge_playbook.png?height=500px)

3. If **"Ask the user to pick which object they want"** appears, answer **Done** with the existing name. Say: "the address already exists, so it reuses it instead of creating a duplicate."
4. Open the new record in **Policy Requests**. Its comments list every address, group, service and the policy the automation created.

   ![The Policy Requests list in FortiSOAR](fsr_policy_requests.png?height=500px)

   ![A Policy Request record with the created objects as comments](fsr_policy_request_record.png?height=500px)

5. Answer **"Show Policy Created"** with **Push to Firewall**. Say: "this is the human gate before anything reaches a device."
6. Show the install run: retrieve the device, install the package with task tracking, then check the FortiGate through the FortiManager proxy. In FortiManager, the new policy sits below the feed deny and above the last allow.

   ![The install and verify subroutine run in FortiSOAR](fsr_install_gate.png?height=500px)

7. Back in ServiceNow, open the change again.

**You are done when** the change is **Closed** with close code **successful** and the FortiSOAR evidence work note.

![The closed ServiceNow change with the FortiSOAR evidence note](mock_change_closed.png?height=500px)

## 4. Optional branches (1 minute each)

| Branch | How to show it | What the audience sees |
|---|---|---|
| Guard deny | Run the bridge with the closed-window change | A work note **FortiSOAR: change window guard denied** on the change; no Policy Request |
| Hold | Answer **"Show Policy Created"** with **Hold for review** | The request is held, nothing is installed, the change gets a note and stays open |
| Reuse | Run the bridge with the reuse change | No duplicate address object in FortiManager |
| Not approved | Run the bridge with an unapproved change | The run ends with no policy |

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| The bridge ends with a guard deny on a change you expected to pass | No **ci_name**, or the change window is closed | Run it again with **ci_name** set, or move the change window |
| The install fails with **get install scripts error** | The install step runs without task tracking | Set `track_task: true` on the retrieve and install steps |
| The install fails on a stale device | FortiManager's copy of the FortiGate config is out of date | Retrieve the device config into FortiManager before installing |
| The write-back to the change returns **404** | The write used the wrong change type | Update the change with its own type: **Standard Change** for template changes |
| Calls to **> get fmg adoms** fail | The FortiManager ZTP Flow pack is not installed | Install the pack from the Content Hub |
| The threat feed file is unchanged after a sync | ServiceNow or FortiManager returned an error, so the run stopped before writing | Read the failed child run; the last good file stays in place by design |
