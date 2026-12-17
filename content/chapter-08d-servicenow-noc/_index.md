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

* **FortiSOAR 8.0 or later** with a role that can install connectors and solution packs, import playbook collections, and run playbooks.
* **FortiManager** managing one **FortiGate**, reachable from FortiSOAR over HTTPS with an API administrator.
* **ServiceNow** with the change and CMDB tables (a developer instance works), and an account that can read change requests and CIs and write work notes.
* The [Policy Request Automation](../chapter-08-policy-automation/) lab, **Part 1** (FortiManager setup) and **Part 2** (FortiSOAR setup), completed. This page adds ServiceNow and the threat feed on top.
* The [ServiceNow connector](../chapter-02b-itsm-connectors/10-servicenow-connector/) lab completed: the **ServiceNow** connector with a working default configuration.

---

## How it works

| Use case | ServiceNow record | FortiSOAR | FortiManager and FortiGate |
|---|---|---|---|
| Threat feed | Server CIs with the quarantine flag set | **Sync All Threat Feeds** checks FortiManager health, reads the flagged CIs and writes their IPs to a feed file | The FortiGate external resource refreshes from the feed file; the deny policy blocks the addresses with no install |
| Firewall rule change | An approved standard change with the rule fields | The schedule **NOC firewall rule pull (every 5 min)** reads every approved change and starts each one when its maintenance window opens: it links the configuration item to an **Assets** record, checks the change window, and creates a Policy Request | Policy Request Automation builds the addresses, service and policy, places the policy, and installs the package after a human approval |

Nobody types a change number. The start is the approved change's maintenance window: every 5 minutes the pull reads all approved changes and compares their **Planned start date** and **Planned end date** with the current time (UTC).

* **Window open:** the pull starts the change now, including one whose window opened between two pulls.
* **Window not open yet:** the pull writes one work note, **FortiSOAR: ... is queued for its maintenance window**, with the start time, and waits.
* **Window ended before anything ran:** the pull writes one work note, **the maintenance window of ... ended**, and changes nothing on the firewall.

The pull skips a change that already has a Policy Request, so each change runs once.

When the Policy Request finishes, **NOC - Firewall rule result** writes the outcome to the change: completed changes close with close code **successful** and an evidence note; held and failed ones get a note and stay open.

{{% notice note %}}
FortiManager installs use `track_task: true` on the connector's execute operation. The connector opens and closes a FortiManager session per call; without task tracking the session ends while the install runs and FortiManager fails it with **get install scripts error**.
{{% /notice %}}

## 1. Install the connectors and the solution pack

1. In FortiSOAR, open **Content Hub** and install these, if the earlier labs did not:
   * **ServiceNow** (3.7.0 or later)
   * **ServiceNow CMDB** (1.0.0 or later)
   * **Fortinet FortiManager JSON-RPC**
   * the **FortiManager ZTP Flow** solution pack (1.2.0 or later). Policy Request Automation calls two of its playbooks.

   ![The Content Hub Manage view with the ServiceNow and ServiceNow CMDB connectors installed](01-content-hub-manage.png?height=500px)

2. Give each connector a configuration and tick **Mark As Default Configuration**. The demo playbooks read the configuration names from **> NOC demo settings** (step 4), so any name works.

   ![The ServiceNow connector's Configurations tab with its default configuration](02-servicenow-configurations.png?height=500px)

3. Run **Health Check** on each configuration.

   ![The ServiceNow configuration after Health Check, showing Available](03-servicenow-health-check.png?height=500px)

   ![The FortiManager JSON-RPC configuration, marked as the default, with health check Available](05-fmg-configuration-available.png?height=500px)

**You are done when** the ServiceNow and FortiManager JSON-RPC configurations show **Available**.

## 2. Import the playbooks from soarshelf

Import these items from the **ServiceNow for NOC teams** collection on [soarshelf](https://soarshelf.cse-fortisoar.com/), in this order. Download each, then import it in **Orchestration** > **Playbooks** > **Import**:

![The Import dialog for playbook collections, waiting for a file](06-import-collections-dialog.png?height=500px)

1. **Policy request automation**: builds and installs the FortiManager policy. It replaces the package you imported in the Policy Request lab, with the install fixes.
2. **ServiceNow NOC device down, change window guard and standard change**: holds **NOC - Change window guard**, which the pull calls.
3. **ServiceNow firewall rule change to a FortiManager policy**: **NOC - Firewall rule pull**, **> NOC firewall rule bridge** and **NOC - Firewall rule result**.
4. **Sync ServiceNow quarantined CIs into a FortiManager threat feed**: the **ServiceNow Asset Threat Feeds** collection.
5. **NOC Demo - Setup and Reset**: **00 Setup**, **10 Reset**, **20 Verify** and their subroutines.

![The NOC Demo - Setup and Reset collection with its playbooks](10-setup-collection.png?height=500px)

Imported playbooks arrive inactive. Activate every playbook in these collections except **Button: Create policy from Request v2**, which stays inactive.

The policy chain that runs is **Handle new Policy Requests**, which calls **Button: Create policy from Request**. Its canvas and the create-policy canvas:

![The Handle new Policy Requests playbook canvas, which calls the create-policy subroutine for each request](16-handle-canvas.png?height=500px)

![The Button: Create policy from Request canvas, the active policy builder that the chain calls](17-create-policy-canvas.png?height=500px)

{{% expand "The create-policy subroutines and the inactive v2 builder" %}}
**Button: Create policy from Request** calls one subroutine per FortiManager object. Each looks the object up first and creates it only when it is missing.

![The > get or create address object canvas](19-sub-address-object-canvas.png?height=500px)

![The > get or create address group canvas](20-sub-address-group-canvas.png?height=500px)

![The > get or create service canvas](21-sub-service-canvas.png?height=500px)

![The > create adom package policy canvas](22-sub-policy-canvas.png?height=500px)

![The > move adom package policy canvas, which places the new policy in the package](23-sub-placement-canvas.png?height=500px)

![The > fmg install package and gate canvas, with the Show Policy Created decision before the install](24-sub-install-gate-canvas.png?height=500px)

**Button: Create policy from Request v2** stays inactive. Its canvas, for reference:

![The Button: Create policy from Request v2 canvas, which stays inactive](18-create-policy-v2-canvas.png?height=500px)
{{% /expand %}}

Then link Policy Requests to Assets once: add a many-to-many relationship field **Assets** (`assets`) to the **Policy Requests** module and publish the module. Then add an **Assets** tab to the Policy Request detail view (**Edit Template**, a **Tabs** widget with a relationship tab that includes **Assets**) and save the view. The pull fills the field, so each Policy Request shows the firewall it changes on its **Assets** tab.

Last, create the schedule: in **Automation** > **Schedules**, add **NOC firewall rule pull (every 5 min)** for **NOC - Firewall rule pull**, every 5 minutes, with **Exit if running**.

![The Schedules list filtered to NOC firewall rule pull (every 5 min), active, with its Trigger Schedule Now button](13-schedule-run-now.png?height=500px)

**You are done when** **NOC - Firewall rule result** shows its trigger on **Policy Requests** update, the Policy Request detail view has the **Assets** tab, and the schedule is enabled.

## 3. Set up ServiceNow

The bridge reads the firewall rule from custom fields on the change request. Add them to the `change_request` table (**System Definition** > **Tables**):

| Field | Example | Meaning |
|---|---|---|
| `u_fw_source_addresses` | `host:192.0.2.10;cidr:198.51.100.0/24` | Sources, separated by `;`. `host:` for one address, `cidr:` for a subnet |
| `u_fw_destination_addresses` | `host:192.0.2.20;host:192.0.2.21` | Destinations, same format |
| `u_fw_source_interface` | `port2` | FortiGate source interface |
| `u_fw_destination_interface` | `port1` | FortiGate destination interface |
| `u_fw_tcp_ports` | `8443` | TCP ports, separated by `,` |
| `u_fw_udp_ports` | (empty) | UDP ports |
| `u_fw_action` | `accept` | Policy action |
| `u_fw_logtraffic` | `all` | Logging |
| `u_fw_adom` | `root` | FortiManager ADOM |
| `u_fw_package` | `demo_snow_policy` | FortiManager policy package |
| `u_fw_fortimanager` | `demo-fmg-mypod` | The **Manager Name** of the FortiManager record you created in the Policy Request lab |

Then:

1. Create a standard change template named **Firewall rule request (standard)** that fills `u_fw_adom`, `u_fw_package`, `u_fw_fortimanager`, the interfaces, `u_fw_action` and `u_fw_logtraffic`, so a requester only enters the addresses and ports.

   ![A change created from the Firewall rule request (standard) template, on FortiGate-Edge-01](13-standard-change-template.png?height=500px)
2. Add the FortiGate to the CMDB as a CI in the `cmdb_ci_netgear` class (or `cmdb_ci_appliance`), for example **FortiGate-Edge-01**. The change window guard looks the CI up by name.
3. On the `cmdb_ci_server` table, add a true/false field `u_quarantine`. Give two server CIs an `ip_address` and set `u_quarantine` to true.

{{% notice info %}}
The change window guard allows a change only when an approved, active change in state **Scheduled** names this CI in **Configuration item** and the current time is inside its **Planned start date** and **Planned end date**. Every demo change needs those four set.
{{% /notice %}}

![The ServiceNow CMDB CI list with FortiGate-Edge-01](05-mock-cmdb-cis.png?height=500px)

**You are done when** a change created from the template shows the `u_fw_` fields filled in, and the two quarantined servers list in `cmdb_ci_server` with `u_quarantine=true`.

## 4. Set up FortiManager and the demo with 00 Setup

**NOC Demo - 00 Setup** builds the FortiManager side for you: the feed file, the external resource `snow-feed-quarantine`, the policy package `demo_snow_policy` with the deny policy `snow-feed-quarantine-block` above the allow policies, the package assignment and the install. It also seeds the demo changes in ServiceNow. It is safe to run again.

1. Open **> NOC demo settings** and set the demo inputs: the connector configuration names, the FortiManager ADOM, package and device, and the ServiceNow CI.

   ![The > NOC demo settings subroutine on the designer canvas, where the demo inputs are set](11-settings-subroutine.png?height=500px)

2. On the **Alerts** list, open **Execute** and run **NOC Demo - 00 Setup**.

   ![The Execute menu listing NOC Demo - 00 Setup, 10 Reset and 20 Verify](12-execute-menu.png?height=500px)

   ![The Alerts list Execute menu with NOC Demo - 00 Setup selected](01-setup-execute-menu.png?height=500px)

   ![The Triggered action notice after NOC Demo - 00 Setup starts](02-setup-triggered.png?height=500px)

   ![The Executed Playbook Logs run graph for NOC Demo - 00 Setup, finished](03-setup-run-graph.png?height=500px)

   {{% expand "What 00 Setup did, step by step" %}}
![The settings step output: the connector configurations, ADOM, package and device the run uses](04-setup-settings-output.png?height=500px)

![The package assignment step output: demo_snow_policy assigned to the FortiGate](05-setup-assign-package-output.png?height=500px)

![The build status step output: the feed file, the external resource and the deny policy](06-setup-build-status-output.png?height=500px)

![The FortiGate check step output, read through the FortiManager proxy](07-setup-fortigate-check-output.png?height=500px)

![The feed sync step output: the quarantine feed written to FortiManager](08-setup-feed-sync-output.png?height=500px)

![The seed changes step output: the demo changes created in ServiceNow, waiting for approval](09-setup-seed-changes-output.png?height=500px)
   {{% /expand %}}

3. Run **NOC Demo - 20 Verify**. It checks FortiManager, the FortiGate, the package, the policies and the feed file, and changes nothing.

   ![The summary output of NOC Demo - 00 Setup, with the feed, the package and the policy checks](10-setup-summary-output.png?height=500px)

**You are done when** **20 Verify** reports **READY**. On the FortiGate, `diagnose sys external-address-resource list` shows `snow-feed-quarantine`, and `show firewall policy` lists `snow-feed-quarantine-block`.

{{% expand "Manual setup instead of 00 Setup" %}}
1. Run **Sync All Threat Feeds** once. It writes `snow-feed-quarantine.txt` to FortiManager's global external resources.
2. In **Policy & Objects** > **Object Configurations** > **Security Fabric** > **External Resources**, create an external resource in ADOM **root**: **Name:** `snow-feed-quarantine`, **Type:** **IP Address**, **URI of external resource:** `fmg://snow-feed-quarantine.txt`, **Refresh Rate:** `1` minute.
3. In the policy package `demo_snow_policy`, add a **Deny** policy `snow-feed-quarantine-block` with the external resource as its destination, above the allow policies.
4. Install the package to the FortiGate.
{{% /expand %}}

## 5. Check the threat feed mapping

**Sync All Threat Feeds** holds the mapping in its **Set Feeds** step. The imported value is:

```yaml
feeds:
  - feed_name: snow-feed-quarantine
    file_name: snow-feed-quarantine.txt
    snow_table: cmdb_ci_server
    snow_query: "ORDERBYname"
    flag_field: u_quarantine
    ip_field: ip_address
```

The sync reads the server CIs and keeps the ones whose `flag_field` is true, in any letter case. Add a list entry for each extra feed: one FortiManager file per ServiceNow query. Run **Discover Unmapped Feeds** to list FortiManager feed files that no entry covers.

Optional: schedule **Sync All Threat Feeds** too. For a live demo, run it by hand so the audience sees it.

## 6. Rehearse once

1. In ServiceNow, open one of the seeded changes, for example the success change, and click **Approve**. It moves to **Scheduled**.

   ![A ServiceNow change awaiting approval, with its Approve button](20b-success-change-approve-button.png?height=500px)

   ![A ServiceNow change, standard and approved, Scheduled on FortiGate-Edge-01](21-success-change-approved.png?height=500px)

2. In FortiSOAR, open **Automation** > **Schedules** and use **Run now** on **NOC firewall rule pull (every 5 min)**, or wait up to 5 minutes.

   ![Executed Playbook Logs showing the NOC - Firewall rule pull run](22-success-pull-run.png?height=500px)

3. Answer **"Show Policy Created"** with **Push to Firewall**.

**You are done when** the change closes with close code **successful** and the policy is on the FortiGate. Then run **NOC Demo - 10 Reset** (section 7) so the demo starts clean.

## 7. Prepare before the audience joins

1. On the **Alerts** list, open **Execute** and run **NOC Demo - 10 Reset**. It removes the policies and objects a previous run created, installs the package, resets the quarantine flags to the two seed servers, closes leftover demo changes, and seeds new changes waiting for approval: success, reuse, guard deny (its window already ended), hold, and one whose window opens 10 minutes after the reset. Nothing runs until you approve one.
2. Run **NOC Demo - 20 Verify** and check that it reports **READY**.
3. Open these tabs:
   * ServiceNow: the change list and the server CI list
   * FortiSOAR: **Automation** > **Schedules**, the **Policy Requests** module, and the pending decisions tray
   * FortiManager: the policy package for the FortiGate

![The ServiceNow change list with the seeded NOC demo changes](04-mock-change-requests.png?height=500px)

![The NOC Demo - 10 Reset run in the Executed Playbook Logs, finished](40-reset-run-log.png?height=500px)

**You are done when** **20 Verify** reports **READY** and the four changes are open in ServiceNow, waiting for approval.

## 8. Part 1: threat feed (3 minutes)

1. In ServiceNow, set the quarantine flag on one more server CI. Say: "the asset team flags a machine."
2. In FortiSOAR, run **Sync All Threat Feeds**. Point out the FortiManager health check first, then one child run per feed.

   ![Executed Playbook Logs showing Sync All Threat Feeds finished](39-feed-sync-run.png?height=500px)

   ![The Sync Each Feed step output with the snow-feed-quarantine addresses written](41-feed-sync-output.png?height=500px)

3. In FortiManager, show the feed file `snow-feed-quarantine.txt` with the new address, and the FortiGate deny policy that uses it. Say: "no policy change and no install; the FortiGate just refreshes the list."

**You are done when** the new address is in the feed file. On the FortiGate, `diagnose sys external-address-resource list` shows it as valid.

## 9. Part 2: firewall rule change (7 minutes)

1. In ServiceNow, open the success change. Show that it is a standard change from the firewall rule template, inside its window, with the sources, destinations and port. Approve it. Say: "this is the only thing the change manager does."
2. In FortiSOAR, run the pull with **Run now** on **NOC firewall rule pull (every 5 min)**. Say: "on a normal day the schedule picks it up within 5 minutes." Walk the run: find approved changes, then the bridge per change: the asset, the change window guard, the Policy Request.

   ![The NOC - Firewall rule pull canvas, which finds approved changes and calls the bridge for each](11-pull-canvas.png?height=500px)

   ![The > NOC firewall rule bridge canvas, which reads the change's firewall fields and creates the Policy Request](12-bridge-canvas.png?height=500px)

   ![The Executed Playbook Logs run graph for the firewall rule pull, finished](14-pull-run-graph.png?height=500px)

   The bridge found or created the Asset for the change's configuration item and linked the new Policy Request to it:

   ![The FortiGate-Edge-01 asset with its Policy Requests tab listing the change's request, still in progress](23-success-asset.png?height=500px)

3. If **"Ask the user to pick which object they want"** appears, answer **Done** with the existing name. Say: "the address already exists, so it reuses it instead of creating a duplicate."
4. Open the new record in **Policy Requests**. Its comments list every address, group, service and the policy the automation created, and **Assets** links the FortiGate from the change's configuration item.

   ![The Policy Request for the change with the pull's comments and its Assets link](24-success-policy-request.png?height=500px)

   ![The Policy Request's comments, listing the addresses, group, service and policy the automation created](35-request-comments.png?height=500px)

   ![The Policy Request's Assets tab with FortiGate-Edge-01](36-request-assets.png?height=500px)

   ![The Policy Requests list with the new request among the others](37-request-list.png?height=500px)

   {{% expand "The policy run, step by step" %}}
![The Button: Create policy from Request run graph, waiting at the Show Policy Created decision](25-policy-run-graph.png?height=500px)

![The source addresses step output: the address objects found or created](26-source-address-output.png?height=500px)

![The service step output: the TCP service found or created](27-service-output.png?height=500px)

![The policy step output: the new policy in demo_snow_policy](28-policy-output.png?height=500px)

![The placement step output: the spot the new policy moved to](29-placement-output.png?height=500px)
   {{% /expand %}}

5. Answer **"Show Policy Created"** with **Push to Firewall**. Say: "this is the human gate before anything reaches a device."

   ![The Show Policy Created window with the Push to Firewall and Hold for review buttons](25-success-decision-window.png?height=500px)

   ![The Show Policy Created window opened from the Tasks panel, before the answer](30-decision-window.png?height=500px)

6. Show the install run: retrieve the device, install the package with task tracking, then check the FortiGate through the FortiManager proxy. In FortiManager, the new policy sits below the feed deny and above the last allow.

   ![The Executed Playbook Logs run graph for the install subroutine, finished](31-install-run-graph.png?height=500px)

   ![The retrieve device output of the install run](32-retrieve-device-output.png?height=500px)

   ![The install package output of the install run, with the FortiManager task finished](33-install-output.png?height=500px)

   ![The device check output of the install run, confirming the FortiGate has the policy](34-device-check-output.png?height=500px)
7. Back in ServiceNow, open the change again.

**You are done when** the change is **Closed** with close code **successful** and the FortiSOAR evidence work note.

![The closed ServiceNow change with the FortiSOAR evidence note](26-success-change-closed.png?height=500px)

## 10. Optional branches (1 minute each)

Approve the branch's change in ServiceNow, then use **Run now** on the schedule.

| Branch | What the audience sees |
|---|---|
| Reuse | The pull asks which existing address to use; no duplicate address object in FortiManager |
| Window ended | The change window already ended: a work note **the maintenance window of ... ended** on the change, and no Policy Request |
| Hold | Answer **"Show Policy Created"** with **Hold for review**: nothing is installed, the change gets a note and stays open |
| Not approved | A change left unapproved is never pulled |

{{% tabs groupid="noc-branch" %}}
{{% tab title="Reuse" %}}
![The approved reuse change in ServiceNow](27-reuse-change-approved.png?height=500px)

![Executed Playbook Logs showing the pull run for the reuse change](28-reuse-pull-run.png?height=500px)

![The Policy Request for the reuse change with the existing address reused](29-reuse-policy-request.png?height=500px)

![The Show Policy Created window for the reuse change](30-reuse-decision-window.png?height=500px)

![The reuse change Closed in ServiceNow](31-reuse-change-closed.png?height=500px)
{{% /tab %}}
{{% tab title="Guard deny" %}}
![The approved guard deny change in ServiceNow, its window already ended](32-guard-change-approved.png?height=500px)

![Executed Playbook Logs showing the pull run for the guard deny change](33-guard-pull-run.png?height=500px)

![The guard deny change with the maintenance window ended work note](34-guard-deny-note.png?height=500px)
{{% /tab %}}
{{% tab title="Hold" %}}
![The approved hold change in ServiceNow](35-hold-change-approved.png?height=500px)

![Executed Playbook Logs showing the pull run for the hold change](36-hold-pull-run.png?height=500px)

![The Show Policy Created window answered with Hold for review](37-hold-decision-window.png?height=500px)

![The hold change with the work note: held at the FortiManager review gate, not installed, the change stays open](38-hold-change-note.png?height=500px)
{{% /tab %}}
{{% /tabs %}}

## 11. Part 3: FortiAgent finds and fixes (optional)

The wrong IP change puts a policy in with the wrong address, so pc-1 loses the Payroll app. FortiAgent works on the same fabric: its space lists the lab devices and MCP servers, and one chat finds why and fixes it.

![The FortiAgent space with the lab devices](nocf08-01-space-devices.png?height=500px)

![The FortiAgent space with its MCP servers](nocf08-02-space-mcp.png?height=500px)

![FortiAgent explains the wrong address object, repoints it in FortiManager, reinstalls and retests pc-1](nocf08-03-fix-chat.png?height=500px)

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| An approved change never starts | Its window has not opened (look for the **queued** work note) or already ended (the **window ended** note), or it has no configuration item | Wait for the window, or reschedule the change to a new window: the next pull starts it when that window opens |
| An approved change is never pulled | It is not in **Scheduled**, not from the firewall rule template, or already has a Policy Request | Check its state and template; each change runs once |
| The install fails with **get install scripts error** | The install step runs without task tracking | Set `track_task: true` on the retrieve and install steps |
| The install fails on a stale device | FortiManager's copy of the FortiGate config is out of date | Retrieve the device config into FortiManager before installing |
| The write-back to the change returns **404** | The write used the wrong change type | Update the change with its own type: **Standard Change** for template changes |
| Calls to **> get fmg adoms** fail | The FortiManager ZTP Flow pack is not installed | Install the pack from the Content Hub |
| The threat feed file is unchanged after a sync | ServiceNow or FortiManager returned an error, so the run stopped before writing | Read the failed child run; the last good file stays in place by design |
