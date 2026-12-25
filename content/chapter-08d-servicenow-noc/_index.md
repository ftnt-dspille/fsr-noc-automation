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

**Tested with:** FortiSOAR 8.0.1, FortiManager and FortiGate 7.6, the FortiManager JSON-RPC, ServiceNow and ServiceNow CMDB connectors, and a mock ServiceNow (Table and change APIs).

The [Policy Request Automation](../chapter-08-policy-automation/) lab explains the playbooks that do the FortiManager work. Here ServiceNow becomes their front door.

## What you need

* **FortiSOAR 8.0 or later** with a role that can install connectors and solution packs, edit roles, and run playbooks.
* **FortiManager 7.6** managing one **FortiGate 7.6**, reachable from FortiSOAR over HTTPS with an API administrator. The demo playbooks stop before any change on another version.
* On that FortiGate, interfaces named **port1** (internet), **port3** (users) and **port4** (servers). The demo policies and changes use these names.
* **ServiceNow** with the change and CMDB tables (a developer instance works), and an account that can create and update change requests, read and update CIs, and write work notes. The [ServiceNow connector](../chapter-02b-itsm-connectors/10-servicenow-connector/) lab shows how to connect it.

{{% notice warning %}}
Use a lab FortiManager and FortiGate. **00 Setup** and **10 Reset** install a policy package on the FortiGate.
{{% /notice %}}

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

## 1. Install the connectors

1. Install these connectors:
   * **ServiceNow** (3.7.0 or later) and **ServiceNow CMDB** (1.0.0 or later), from **Content Hub**
   * **Fortinet FortiManager JSON-RPC** (1.2.10 or later), from [soarshelf](https://soarshelf.cse-fortisoar.com/items/fortinet-fortimanager-json-rpc). The Content Hub version is older.

   ![The Content Hub Manage view with the ServiceNow and ServiceNow CMDB connectors installed](01-content-hub-manage.png?height=500px)

2. Give each connector a configuration and tick **Mark As Default Configuration**. Give **ServiceNow** and **ServiceNow CMDB** the same server address. Note the name of the FortiManager configuration: you need it in section 4.

   ![The ServiceNow connector's Configurations tab with its default configuration](02-servicenow-configurations.png?height=500px)

3. Run **Health Check** on each configuration.

   ![The ServiceNow configuration after Health Check, showing Available](03-servicenow-health-check.png?height=500px)

   ![The FortiManager JSON-RPC configuration, marked as the default, with health check Available](05-fmg-configuration-available.png?height=500px)

**You are done when** all three configurations show **Available**.

## 2. Install the solution pack

1. Install the [Playbook Control Panel](https://soarshelf.cse-fortisoar.com/items/playbook-control-panel) widget (1.0.23 or later) from soarshelf. The pack's setup wizard runs in it.
2. Download [ServiceNow NOC change to FortiManager policy](https://soarshelf.cse-fortisoar.com/items/servicenow-noc-change-to-fortimanager-policy) (1.0.16 or later) from soarshelf, then upload the `.zip` in **Content Hub** as a solution pack and install it.

   ![The ServiceNow NOC Change to FortiManager Policy solution pack in Content Hub, installed](42-pack-installed.png?height=500px)

3. Give the **NOC Policy Request Operator** role to each person who works Policy Requests.

   ![The NOC Policy Request Operator role with its permissions on the Policy Requests module](43-role-policy-requests.png?height=500px)

4. In the **Full App Permissions** role, tick **Create**, **Read**, **Update**, **Delete** and **Execute** for **Policy Requests**. Scheduled playbooks run with this role, and the pull fails with **403** without it.

The pack brings the **Policy Requests** module with its **Assets** tab, the **NOC Control Room** dashboard, and these playbook collections:

| Collection | What it does |
|---|---|
| **00 - Policy Request Automation** | Builds and installs the FortiManager policy |
| **NOC Firewall Rule Change** | **NOC - Firewall rule pull**, **> NOC firewall rule bridge** and **NOC - Firewall rule result** |
| **ServiceNow NOC Use Cases** | **NOC - Change window guard**, which the pull calls |
| **ServiceNow Asset Threat Feeds** | **Sync All Threat Feeds** |
| **NOC Demo - Setup and Reset** | **00 Setup**, **05 Reset preview**, **10 Reset**, **20 Verify** and their subroutines |

![The NOC Demo - Setup and Reset collection with its playbooks](10-setup-collection.png?height=500px)

Every playbook arrives turned off. In section 4 you turn them on, and the wizard creates the schedule for the pull.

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

**You are done when** the pack shows as installed and the **NOC Control Room** dashboard opens.

## 3. Set up ServiceNow

The bridge reads the firewall rule from custom fields on the change request. Add them to the `change_request` table (**System Definition** > **Tables**):

| Field | Example | Meaning |
|---|---|---|
| `u_fw_source_addresses` | `host:192.0.2.10;cidr:198.51.100.0/24` | Sources, separated by `;`. `host:` for one address, `cidr:` for a subnet |
| `u_fw_destination_addresses` | `host:192.0.2.20;host:192.0.2.21` | Destinations, same format |
| `u_fw_source_interface` | `port3` | FortiGate source interface |
| `u_fw_destination_interface` | `port4` | FortiGate destination interface |
| `u_fw_tcp_ports` | `8443` | TCP ports, separated by `,` |
| `u_fw_udp_ports` | (empty) | UDP ports |
| `u_fw_action` | `accept` | Policy action |
| `u_fw_logtraffic` | `all` | Logging |
| `u_fw_adom` | `root` | FortiManager ADOM |
| `u_fw_package` | `demo_snow_policy` | FortiManager policy package |
| `u_fw_fortimanager` | `demo-fmg-mypod` | The name of the FortiManager connector configuration from section 1 |

Then:

1. Create a standard change template named **Firewall rule request (standard)** that fills `u_fw_adom`, `u_fw_package`, `u_fw_fortimanager`, the interfaces, `u_fw_action` and `u_fw_logtraffic`, so a requester only enters the addresses and ports. Note the template's `sys_id`: you need it in section 4.

   ![A change created from the Firewall rule request (standard) template, on FortiGate-Edge-01](13-standard-change-template.png?height=500px)
2. On the `cmdb_ci_server` table, add a true/false field `u_quarantine`.
3. Add these CIs to the CMDB. The demo looks them up by these names, so type them exactly:

   | Name | Class | `ip_address` | `u_quarantine` |
   |---|---|---|---|
   | `FortiGate-Edge-01` | `cmdb_ci_netgear` | `192.0.2.10` | (none) |
   | `FortiManager-Core-01` | `cmdb_ci_appliance` | `192.0.2.11` | (none) |
   | `srv-quar-web-01` | `cmdb_ci_server` | `203.0.113.21` | true |
   | `srv-quar-db-02` | `cmdb_ci_server` | `203.0.113.22` | true |
   | `srv-clean-app-03` | `cmdb_ci_server` | `203.0.113.23` | false |

{{% notice info %}}
The change window guard allows a change only when an approved, active change in state **Scheduled** names this CI in **Configuration item** and the current time is inside its **Planned start date** and **Planned end date**. Every demo change needs those four set.
{{% /notice %}}

![The ServiceNow CMDB CI list with FortiGate-Edge-01](05-mock-cmdb-cis.png?height=500px)

**You are done when** a change created from the template shows the `u_fw_` fields filled in, and the two quarantined servers list in `cmdb_ci_server` with `u_quarantine=true`.

## 4. Turn the demo on and run 00 Setup

First, tell the pack about your FortiManager and turn its playbooks on.

1. Open the **NOC Control Room** dashboard. The setup wizard asks **What do you want to set up?**

   ![The NOC Control Room dashboard, with the setup panel under the Policy Request charts](44-control-room.png?height=500px)

2. Switch on **Demo kit (Setup, Reset, Verify)**. It needs the first three use cases, so the wizard switches them on too:
   * **Policy creation from Policy Requests**
   * **ServiceNow approved-change pull**, which also turns the 5 minute schedule on
   * **Quarantine threat feed to FortiGates**, which holds **Sync All Threat Feeds**

3. Choose **Turn these on**.

   ![The setup wizard with use cases switched on and the Turn these on button](45-wizard-use-cases.png?height=500px)

4. Choose **Continue** and follow the checks. In the **FortiSOAR** step, save the five global variables. The pack does nothing until they are set. Before you go on, check that every line in this step reads **Ready**; click a line that does not, to go back to it.

   | Global variable | Value |
   |---|---|
   | `NOC_FMG_Manager` | The name of the FortiManager connector configuration |
   | `NOC_FMG_ADOM` | `root` |
   | `NOC_FMG_Package` | `demo_snow_policy`. **00 Setup** and **10 Reset** run only on a package with `demo` in its name |
   | `NOC_FMG_Device` | The FortiGate's device name in FortiManager |
   | `NOC_SNOW_Std_Template_ID` | The `sys_id` of the **Firewall rule request (standard)** template |

   ![The readiness checks with the global variables saved](46-wizard-global-variables.png?height=500px)

Then build the FortiManager side.

**NOC Demo - 00 Setup** builds the FortiManager side for you: the feed file, the external resource `snow-feed-quarantine`, the policy package `demo_snow_policy` with the deny policy `snow-feed-quarantine-block` above the allow policies, the package assignment and the install. It also seeds the demo changes in ServiceNow, and ends by running **20 Verify**. It is safe to run again.

1. Open **> NOC demo settings** only if you want other addresses, ports or CI names in the demo changes. It reads the global variables for the rest.

   ![The > NOC demo settings subroutine on the designer canvas, which reads the global variables and holds the demo changes](11-settings-subroutine.png?height=500px)

2. In the wizard's **Demo** step, choose **Run setup**. You can also run **NOC Demo - 00 Setup** from **Execute** on the **Alerts** list.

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

3. Wait about 2 minutes, then read the global variable `NOC_Demo_Status`. It shows **SETTING UP** during the run and **READY** at the end. In the wizard, **Re-check and next** then moves on: confirm **The FortiGates block the feed**, which Setup has just built. To check again later, run **NOC Demo - 20 Verify**: it changes nothing on FortiManager, the FortiGate or ServiceNow. It checks the FortiGate connection and interfaces, the package and policies, that the feed holds addresses, and that the six demo changes are open, filled in and have at least an hour left. The status shows when it was checked.

   ![The summary output of NOC Demo - 00 Setup, with the feed, the package and the policy checks](10-setup-summary-output.png?height=500px)

**You are done when** `NOC_Demo_Status` reads **READY**. On the FortiGate, `diagnose sys external-address-resource list` shows `snow-feed-quarantine`, and `show firewall policy` lists `snow-feed-quarantine-block`.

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

1. In ServiceNow, open one of the seeded changes, for example the success change, and click **Approve**. It moves to **Scheduled**. In the mock ServiceNow, **Approve** is in the approval menu above the change, which shows **Requested**.

   ![A ServiceNow change awaiting approval, with its approval menu open on Approve](20b-success-change-approve-button.png?height=500px)

   ![A ServiceNow change, standard and approved, Scheduled on FortiGate-Edge-01](21-success-change-approved.png?height=500px)

2. In FortiSOAR, open **Orchestration** > **Schedules** and use **Run now** on **NOC firewall rule pull (every 5 min)**, or wait up to 5 minutes.

   ![Executed Playbook Logs showing the NOC - Firewall rule pull run](22-success-pull-run.png?height=500px)

3. Answer **"Show Policy Created"** with **Push to Firewall**.

**You are done when** the change closes with close code **successful** and the policy is on the FortiGate. Then run **NOC Demo - 10 Reset** (section 7) so the demo starts clean.

## 7. Prepare before the audience joins

1. On the **Alerts** list, open **Execute** and run **NOC Demo - 10 Reset**. To see first what it will remove, run **NOC Demo - 05 Reset preview** and read `NOC_Demo_Reset_Preview`. The reset removes the policies and objects a previous run created, deletes every Policy Request on the demo package whose request ID starts with `CHG`, installs the package, resets the quarantine flags to the two seed servers, closes leftover demo changes, and seeds new changes waiting for approval: success, reuse, guard deny (its window already ended), hold, wrong IP (for Part 3), and one whose window opens 10 minutes after the reset. Nothing runs until you approve one. The other windows stay open for 8 hours, so run the reset on the day of the demo.
2. Read `NOC_Demo_Status`: Reset ends with **20 Verify**, so it shows **READY** and the time. The demo changes are valid for 8 hours from the reset. If you reset earlier in the day, run **20 Verify** again just before you start.
3. Open these tabs:
   * ServiceNow: the change list and the server CI list
   * FortiSOAR: **Orchestration** > **Schedules**, the **Policy Requests** module, and the pending decisions tray
   * FortiManager: the policy package for the FortiGate

![The ServiceNow change list with the seeded NOC demo changes](04-mock-change-requests.png?height=500px)

![The NOC Demo - 10 Reset run in the Executed Playbook Logs, finished](40-reset-run-log.png?height=500px)

**You are done when** **20 Verify** reports **READY** and the six changes are open in ServiceNow, waiting for approval.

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

3. If **"Ask the user to pick which object they want"** appears, FortiManager holds more than one object with that address. Pick one and choose **Done**. Say: "the address already exists, so it reuses it instead of creating a duplicate."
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

6. Show the install run: retrieve the device, install the package with task tracking, then check the FortiGate through the FortiManager proxy. In FortiManager, the new policy sits below the feed deny and after the existing allow for the same interfaces.

   ![The Executed Playbook Logs run graph for the install subroutine, finished](31-install-run-graph.png?height=500px)

   ![The retrieve device output of the install run](32-retrieve-device-output.png?height=500px)

   ![The install package output of the install run, with the FortiManager task finished](33-install-output.png?height=500px)

   ![The device check output of the install run, confirming the FortiGate has the policy](34-device-check-output.png?height=500px)
7. Back in ServiceNow, open the change again. It closes 2 to 3 minutes after **Push to Firewall**, so show the FortiManager package first.

**You are done when** the change is **Closed** with close code **successful** and the FortiSOAR evidence work note.

![The closed ServiceNow change with the FortiSOAR evidence note](26-success-change-closed.png?height=500px)

## 10. Optional branches (1 minute each)

Approve the branch's change in ServiceNow, then use **Run now** on the schedule.

| Branch | What the audience sees |
|---|---|
| Reuse | The automation looks up every address first. One that exists is reused; one that does not exist is created. Setup and Reset keep the address `host-172-16-30-2` in FortiManager, so this change always shows the comment **Destination Address host-172-16-30-2 exists** |
| Window ended | The change window already ended: a work note **the maintenance window of ... ended** on the change, and no Policy Request |
| Hold | Answer **"Show Policy Created"** with **Hold for review**: nothing is installed, the change gets a note and stays open |
| Not approved | A change left unapproved is never pulled |

{{% tabs groupid="noc-branch" %}}
{{% tab title="Reuse" %}}
![The approved reuse change in ServiceNow](27-reuse-change-approved.png?height=500px)

![Executed Playbook Logs showing the pull run for the reuse change](28-reuse-pull-run.png?height=500px)

![The Policy Request for the reuse change, with a comment for each address it created or reused](29-reuse-policy-request.png?height=500px)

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

## Upgrade the pack

**From 1.0.14 or older, once.** FortiSOAR keeps the old playbooks of these versions, even when the install says **Import Complete**.

{{% notice warning %}}
Step 2 cannot be undone. It deletes every change made inside a pack playbook, the feed mapping included.
{{% /notice %}}

1. Save what you changed: clone each pack playbook you changed into a collection of your own, or export it. If you are not sure, open the playbook's versions and compare it with **Base**, the version the pack installed. Check **Sync All Threat Feeds** (your feed mapping, in **Set Feeds**) and **> NOC demo settings** in any case.
2. In **Playbooks** > **Collections**, delete the pack's six collections permanently, not to the recycle bin: **00 - Policy Request Automation**, **ServiceNow NOC Use Cases**, **NOC Firewall Rule Change**, **ServiceNow Asset Threat Feeds**, **NOC Demo - Setup and Reset** and **NOC Pack Setup**.
3. Install the new version, open **NOC Control Room** and choose **Turn these on** for your use cases. Then put your feed mapping and demo settings back.

| Kept | Lost with the collections |
|---|---|
| The `NOC_*` global variables, Policy Requests, connector configurations, and playbooks in your own collections | Changes inside pack playbooks, the feed mapping and the demo settings included; which playbooks are on; the wizard's choices and ticks |

**From 1.0.15 on.** Install the new version over the old one. The pack's playbooks are locked, so an upgrade replaces them. To change one, clone it. **Sync All Threat Feeds** and **> NOC demo settings** are yours to edit: an upgrade keeps your version and adds the new one as **Base**.

Nothing else to do: your use cases stay on, and the ServiceNow pull keeps running at the time you set.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| An approved change never starts | Its window has not opened (look for the **queued** work note) or already ended (the **window ended** note), or it has no configuration item | Wait for the window, or reschedule the change to a new window: the next pull starts it when that window opens |
| An approved change is never pulled | It is not in **Scheduled**, not from the firewall rule template, or already has a Policy Request | Check its state and template; each change runs once. If ServiceNow was rebuilt and its numbers started over, delete the old Policy Request that has the change's number |
| Every approved change gets the note **change window guard denied**, with its window open | The guard cannot find the change's configuration item: the **ServiceNow CMDB** connector points at another address than the **ServiceNow** connector, or the CI is missing | Give both connectors the same ServiceNow server, check that the CI exists, then run **NOC Demo - 10 Reset**: a denied change is not tried again |
| The install fails with **get install scripts error** | The install step runs without task tracking | Set `track_task: true` on the retrieve and install steps |
| The install fails on a stale device | FortiManager's copy of the FortiGate config is out of date | Retrieve the device config into FortiManager before installing |
| The write-back to the change returns **404** | The write used the wrong change type | Update the change with its own type: **Standard Change** for template changes |
| `NOC_Demo_Status` says the **change window is over** | The demo changes are valid for 8 hours | Run **NOC Demo - 10 Reset** |
| `NOC_Demo_Status` names **empty or missing fields** | A `u_fw_` field is not on the `change_request` table, or has another name | Add the fields from section 3, then run **NOC Demo - 10 Reset** |
| `NOC_Demo_Status` says the **quarantine feed has no addresses** | No server in ServiceNow has `u_quarantine` set to true | Set it on `srv-quar-web-01` and `srv-quar-db-02`, then run **Sync All Threat Feeds** |
| `NOC_Demo_Status` reads **NOT READY** or **NOT RUN** | A global variable is not set, `NOC_FMG_Package` has no `demo` in its name, or the FortiManager or FortiGate is not on 7.6 | Read the reason in the same variable, then fix the setting or use a 7.6 lab |
| The scheduled pull fails with **403** | **Full App Permissions** has no access to **Policy Requests** | Tick all five permissions for that module (section 2) |
| The threat feed file is unchanged after a sync | ServiceNow or FortiManager returned an error, so the run stopped before writing | Read the failed child run; the last good file stays in place by design |
