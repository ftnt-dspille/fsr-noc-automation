---
title: "Lab: FortiSASE Address and Policy Automation"
linkTitle: "FortiSASE Policy Automation"
weight: 86
description: "Import and run FortiSOAR playbooks that add addresses to FortiSASE policies, block alert indicators, expire old blocks, undo a block and audit outbound policies."
---

## Lab Overview

**What You'll Learn:**

- Connect FortiSOAR to FortiSASE with the Fortinet FortiSASE connector
- Import a playbook collection that manages FortiSASE address objects, address groups and outbound policies
- Add an address to a policy, block an alert's indicators, expire old blocks, undo a block, and audit your policies

**Tested with:** the Fortinet FortiSASE connector 1.0.0 from the Content Hub, against a live FortiSASE tenant.

This is the FortiSASE counterpart of the [Policy Request Automation](../chapter-08-policy-automation/) lab: there FortiSOAR writes firewall policies to FortiManager; here it writes address objects, groups and policy destinations to FortiSASE.

## What you need

* A **FortiCloud account whose subscription includes FortiSASE**. The connector signs in as a FortiCloud API user; section 1 creates it with a profile that grants only the FortiSASE portal.
* **FortiSOAR** with a user role that can install connectors, import playbook collections, and run playbooks.
* **An existing outbound policy on FortiSASE** to add addresses to: the playbook adds a destination to the policy you name and never creates policies (section 3).
* For the blocking sections (4-6), the **one-time FortiSASE setup**: a blocklist address group as the destination of a Deny outbound policy.

---

## How It Works

The **Workshop FortiSASE** collection holds five playbooks:

| Playbook | Runs from | What it does |
|---|---|---|
| **Add Address to FortiSASE Policy** | **Alerts** > **Execute**, no record | Creates an address, adds it to a group, puts the group on a policy |
| **Block Indicators on FortiSASE** | An alert's **Execute** menu | Adds the alert's IP and domain indicators to a blocklist group |
| **Expire FortiSASE Blocks** | **Alerts** > **Execute**, no record, or a schedule (uses the defaults) | Removes blocks older than a number of days |
| **Remove Address from FortiSASE Group** | **Alerts** > **Execute**, no record | Takes an address out of a group, and optionally deletes it |
| **FortiSASE Policy Audit** | **Alerts** > **Execute**, no record | Reports risky policies and unused addresses; changes nothing |

Every one of them is safe to run again with the same inputs.

The **Add Address to FortiSASE Policy** playbook makes three things true on FortiSASE:

1. **The address object exists.** It holds a subnet. The playbook creates it unless one with that name already exists.
2. **The address is in the address group.** The playbook creates the group when it is missing, and keeps the group's other members.
3. **The group is a destination of the outbound policy.** The playbook adds it unless it is already there, and sends every other policy setting back unchanged.

Running it again with the same inputs changes nothing, so it is safe to rerun.

The connector has no action for address groups, so every step uses its **Generic API Call** action against the FortiSASE resource API:

| Object | Resource API path |
|---|---|
| Address object | `/resource-api/v2/network/hosts` |
| Address group | `/resource-api/v2/network/host-groups` |
| Outbound policy | `/resource-api/v2/security/outbound-policies` |

---

## 1. Connect FortiSOAR to FortiSASE

The connector signs in with a FortiCloud **API user** whose permission profile grants the **FortiSASE** portal. Create the API user in the FortiCloud **IAM** portal and download its credential file; the file holds the **API ID** (the username) and the password.

Give the profile's FortiSASE portal only what the playbook needs:

| Permission group | Access | Why |
|---|---|---|
| **Network** | **Read/write** | Creates address objects (hosts) and address groups |
| **Security** | **Read/write** | Adds the group to the outbound policy |
| Every other group | **No Access** | Not used |

{{% notice note %}}
FortiSASE has no permission narrower than a group. **Network** read/write also covers services, feeds and DNS, and **Security** read/write covers every security policy and profile.
{{% /notice %}}

Create the API user first. Sign in to the [FortiCloud portal](https://support.fortinet.com) with the account that holds the FortiSASE subscription, and open **IAM**:

1. Under **Permission Profiles**, select **Add New**. Name the profile `FortiSASE Connector Profile`, describe it, and leave the type on **Local**:

   ![The new permission profile, filled in](01-forticloud-profile.png?height=500px)

2. Select **Add Portal**, tick **FortiSASE**, and select **Add**:

   ![The portal picker with FortiSASE ticked](02-forticloud-picker.png?height=500px)

3. On the FortiSASE card, set **Network** and **Security** to **Read/Write**, leave every other group on **No Access**, and select **Submit**:

   ![The FortiSASE card with Network and Security granted](03-forticloud-grants.png?height=500px)

4. Under **Users**, select **Add API User**. Fill in an email address and a description, and pick the profile you just created:

   ![The Add API User form with the FortiSASE profile](04-forticloud-api-user.png?height=500px)

5. Save the user and open it. The user's page shows the assigned profile and the **Download Credentials** button:

   ![The API user's page with the Download Credentials button](05-forticloud-api-user.png?height=500px)

6. Select **Download Credentials**. The security check asks for a password that protects the credential file. Unzip the file: it holds the `apiId` (the API ID), the `password`, and the `clientId` (`FortiSASE`):

   ![The unzipped credential file](06-forticloud-credentials.png)

**You are done when** the API user's page shows the FortiSASE Connector Profile and you have the credential file unzipped. Downloading the credentials again resets the API user's password, so store the file somewhere safe and update the connector configuration when you re-download.

With the API user ready, connect FortiSOAR:

1. In FortiSOAR, select **Content Hub** in the left navigation bar, then the **Discover** tab, and search for `FortiSASE`.

   ![Content Hub search for FortiSASE](07-content-hub-search.png?height=500px)

2. Install the **Fortinet FortiSASE** connector.
3. On its **Configurations** tab, select **Add New Configuration** and fill it:
   - **Server URL:** `https://portal.prod.fortisase.com` (the default)
   - **Authentication Method:** **Username/Password**
   - **Username:** the API ID from the credential file
   - **Password:** the `password` from the credential file
   - **Client ID:** `FortiSASE`

   ![The Add New Configuration form, filled](08-fortisoar-config-form.png?height=500px)

4. Select **Mark As Default Configuration**. The playbook runs every step on the connector's default configuration.
5. Select **Save**.

   ![The health check dialog showing Available](09-fortisoar-health-check.png?height=500px)

**You are done when** the configuration's health check shows **Available**.

---

## 2. Download and import the playbook

1. Download the playbook collection:

   {{% resources style="blue" title="Download me" pattern="fortisase-address-to-policy.json" /%}}

   `fortisase-address-to-policy.json` is the FortiSOAR playbook collection export.

2. In FortiSOAR, open **Orchestration** > **Playbooks**.
3. Select **Import** and choose `fortisase-address-to-policy.json`.

**You are done when** the **Workshop FortiSASE** collection shows five playbooks.

![The imported Workshop FortiSASE collection](10-collection-imported.png?height=500px)

---

## 3. Add an address to a policy

The policy you name must already exist: the playbook adds a destination to it, it does not create policies.

{{% notice warning %}}
The playbook changes a live policy. Try it first on a **disabled** policy: an enabled policy starts matching the new address as soon as the playbook finishes.
{{% /notice %}}

1. Open the **Alerts** module and select **Execute** > **Add Address to FortiSASE Policy**. It runs once with your inputs; it does not need a selected record.

   ![The playbook in the Execute menu](11-execute-menu.png?height=300px)

2. Fill the inputs:

   | Field | Example | What it is |
   |---|---|---|
   | **Address Name** | `WORKSHOP-SCRATCH-HOST` | The address object's name in FortiSASE |
   | **Subnet** | `203.0.113.10/32` | The subnet the address holds, in CIDR form |
   | **Address Group** | `WORKSHOP-SCRATCH-GRP` | The address group to add it to |
   | **Outbound Policy** | `WORKSHOP-SCRATCH-POL` | The existing outbound policy that gets the group as a destination |

   ![The playbook's input form, filled](12-inputs.png?height=350px)

3. Select **Execute**, then open **Executed Playbook Logs** from the top bar. On a first run, **Create Address**, **Create Group** and **Add Group To Policy** run, and **Add To Group** is skipped. On a second run with the same inputs, the three create and add steps are skipped.

   ![The finished run in Executed Playbook Logs](13-log.png?height=500px)

**You are done when** FortiSASE shows the address in the group, and the group in the policy's destinations. Both live on the FortiSASE **Hosts** page (**Security > Resources > Hosts**), which lists address objects and host groups together - search for the address name and both are there:

![The address and its group on the FortiSASE Hosts page](18-hosts-address-group.png?height=500px)

The policy editor (**Security > Traffic > Policies**: select the policy, then **Edit**) shows the group under **Destination**:

![The policy editor with the group as a destination](19-policy-destination.png?height=500px)

---

## 4. Block an alert's indicators

**Block Indicators on FortiSASE** blocks the IP Address and Domain indicators linked to an alert. It adds them to a blocklist address group; the group does the blocking once it is on a deny policy.

**One-time setup:** in FortiSASE, create an address group (for example `SOAR-Blocklist`) and add it as a destination of an outbound policy whose action is **Deny**. The playbook creates the group when it is missing, but it never puts a group on a policy for you.

On the **Hosts** page, **Create** offers both object types - **Host** and **Host group**:

![The Hosts page's Create menu with the Host group type](20-hosts-create-menu.png?height=300px)

Choosing **Host group** opens the group's form: a name and its members. The portal refuses to save a group without a member (**Value is required** under **Members**), so seed the group with one address - the playbook keeps the group's existing members and adds the blocked indicators to this same group later. Any address works; the workshop's scratch address `WORKSHOP-SCRATCH-HOST` (section 3) is a good pick. Search for it in the **Members** picker and select it:

![The Members picker on the New host group form, searched for the scratch address](21-member-picker.png?height=500px)

The filled form holds the group's name and its one seed member. **OK** saves it:

![The New host group form, filled with the name and one member](22-host-group-form.png?height=500px)

The policy side is the policy editor (**Security > Traffic > Policies**, then **Create**). Under **Destination**, select **Specify** to open the picker, search for the blocklist group, and select it. The picker's search runs when you press **Enter**:

![The Destination picker with the blocklist group as the search result](23-destination-picker.png?height=500px)

Then fill the rest of the form: the policy's name `SOAR-Blocklist-Deny`, **Services** set to **ALL** (the editor requires a pick here, and **ALL** covers every service), **Action** set to **Deny**, and **Status** left on **Disable** until the playbook is running - a disabled policy blocks nothing:

![The New policy form, filled: the blocklist group as Destination, Services ALL, Action Deny, Status Disable](24-deny-policy-editor.png?height=500px)

In the policy list, the finished setup reads: action **Deny**, destination `SOAR-Blocklist`, status **Disabled**:

![The blocklist policy in the list: Deny action, the blocklist group as its destination, disabled](25-blocklist-policy.png?height=300px)

1. Open an alert that has linked indicators.
2. Select **Execute** > **Block Indicators on FortiSASE**.
3. Fill the form:
   - **Blocklist Group:** `SOAR-Blocklist`
   - **Never block:** IPs or domains, comma-separated or one per line. A domain also covers its subdomains: `example.org` keeps `www.example.org` too.

   ![The Block Indicators form, filled](14-block-form.png?height=250px)
4. Select **Execute**.

Each block is an address named `SOAR-BLK-<value>-<YYYYMMDD>`, so you can see in FortiSASE what FortiSOAR added and when. The playbook skips:

| Skipped | Why |
|---|---|
| Private IPs (10/8, 172.16/12, 192.168/16, 127/8, 169.254/16) | Blocking them would cut internal traffic |
| Values on the **Never block** list | You said so |
| Values already in the group | They are already blocked |
| Indicators that are not IP Address or Domain | FortiSASE addresses cannot hold them |
| Values FortiSASE would refuse (wildcards, bad syntax, names over 79 characters) | The address would fail to create |

**You are done when** the alert has a comment that starts **FortiSASE: added**, listing what was blocked and what was skipped and why. A second run on the same alert adds nothing and lists each value as **already blocked**.

![The alert's comment listing what was blocked and skipped](15-block-comment.png?height=500px)

---

## 5. Expire old blocks

**Expire FortiSASE Blocks** removes `SOAR-BLK-` addresses older than a number of days from the group and deletes them. Members that do not follow the `SOAR-BLK-<value>-<YYYYMMDD>` pattern are left alone, so you can keep hand-made entries in the same group.

1. Select **Alerts** > **Execute** > **Expire FortiSASE Blocks**.
2. Fill the form:
   - **Blocklist Group:** `SOAR-Blocklist` (the default when you leave it empty)
   - **Remove blocks older than (days):** `30` (the default)

   ![The Expire FortiSASE Blocks form](16-expire-form.png?height=250px)
3. Select **Execute**.

You can also run it on a FortiSOAR schedule. A schedule passes no form values, so a scheduled run uses the defaults: the `SOAR-Blocklist` group and 30 days. To schedule a different group or age, change the defaults in the playbook's **Set Inputs** step.

**You are done when** the group holds only blocks younger than the age you set.

---

## 6. Undo a block

**Remove Address from FortiSASE Group** takes one address out of a group and keeps the other members. Select **Also delete the address object** to delete it too; FortiSASE refuses that while another group or policy still uses the address, and the playbook finishes either way.

1. Select **Alerts** > **Execute** > **Remove Address from FortiSASE Group**.
2. Fill the form:
   - **Address Name:** the full address name, for example `SOAR-BLK-203.0.113.20-20261203`
   - **Address Group:** `SOAR-Blocklist`

   ![The Remove Address form](17-remove-form.png?height=250px)
3. Select **Execute**.

**You are done when** the address is no longer in the group.

---

## 7. Audit your policies

**FortiSASE Policy Audit** reads every outbound policy and address object and reports:

| Report value | What it lists |
|---|---|
| **disabled_policies** | Outbound policies that are turned off |
| **allow_all_policies** | Enabled policies that accept traffic to every destination (**all**) |
| **not_logging_policies** | Policies with traffic logging off |
| **unused_addresses** | Address objects that no group or policy uses (built-in addresses left out) |
| **policies_checked**, **addresses_checked** | How many objects it read |

It changes nothing on FortiSASE.

1. Select **Alerts** > **Execute** > **FortiSASE Policy Audit**. It has no form.
2. Open **Executed Playbook Logs** from the top bar, select the run, then select **ENV**. The playbook runs in debug mode so that its report is kept.

**You are done when** **ENV** shows the six report values.

---

## 8. Put it on autopilot: the IOC Auto-Block use case

Sections 3-7 are buttons an analyst presses. The **IOC Auto-Block** collection wires FortiSASE blocking into a hands-off pipeline that also blocks on the **FortiGate** and asks a SOC admin to approve. On top of the FortiSASE blocking from this chapter it adds three things: reputation-driven **automation**, a second enforcement point (a FortiGate **STIX/TAXII** feed), and an emailed **Approve / Deny** step.

![How IOC Auto-Block decides, blocks on both enforcement points and handles the SOC decision](ioc-autoblock-flow.png?width=900px)

Download the collection and import it the same way as the collection above:

{{% resources style="blue" title="Download me" pattern="ioc-auto-block.json" /%}}

It holds four playbooks:

| Playbook | How it fires | What it does |
|---|---|---|
| **Reputation, Block, Approve** | **Automatic**, on creation of an `IOC-POC%` alert | FortiGuard and VirusTotal reputation. If critical, blocks on the FortiGate feed for 2 hours, mirrors the block to FortiSASE, and emails the SOC admins an Approve/Deny link |
| **Generate Test Alert** | Manual button **Generate IOC Test Alert** | Opens a form with a **Scenario** dropdown and raises a realistic FortiGate IPS alert with a known-bad IP to drive the flow |
| **Unblock IP** | Manual button **Unblock IOC** on an alert | Expires the FortiGate feed record and removes the IP's block from FortiSASE |
| **Sync FortiSASE** | Called by the block, deny and unblock steps; a 5-minute schedule; manual button **Sync FortiSASE Blocklist** | Makes the **SOAR-Blocklist** group mirror the feed: adds a host for each live block and removes hosts whose block has ended |

{{% notice note %}}
The FortiSASE side needs the one-time setup from section 4: the `SOAR-Blocklist` group on a Deny outbound policy. The IOC Auto-Block playbooks do not create that policy. The FortiGate side is a native FortiSOAR TAXII collection that the FortiGate pulls as an external resource on a deny policy.
{{% /notice %}}

### Connect the FortiGate

The FortiGate blocks what a FortiSOAR dataset serves over TAXII. Do this once:

1. In FortiSOAR, turn on the TAXII server (**Settings** > **TAXII Server**).
2. Create a dataset on **Threat Intel Feeds** named `SOAR Auto-Block (IP)` with three filters: **Source** equals `SOAR Auto-Block`, **Type of Feed** equals `IP Address`, and **Valid Until** after now. Only live blocks match, so a denied, unblocked or expired block drops off the FortiGate on its next pull. Note the dataset's UUID.
3. Create an API key for the FortiGate (**Settings** > **Security Management** > **API Keys**).
4. On the FortiGate, add the feed and a deny policy that uses it:

   ```text
   config system external-resource
       edit "SOAR-AutoBlock-IP"
           set type address
           set resource "stix://fortisoar.example.com/api/taxii/1/collections/<dataset-uuid>/objects?stix=2.1&limit=5000"
           set username "X-API-KEY-<api-key-name>"
           set password <api-key>
           set refresh-rate 1
       next
   end
   config firewall policy
       edit 0
           set name "SOAR-AutoBlock-IP-block"
           set srcintf "port1"
           set dstintf "any"
           set srcaddr "all"
           set dstaddr "SOAR-AutoBlock-IP"
           set action deny
           set schedule "always"
           set service "ALL"
           set logtraffic all
       next
   end
   ```

   Use your own source interface, and place the policy above the policies that allow the traffic.

{{% notice warning %}}
Keep `&limit=5000` in the URL. The TAXII server returns 30 indicators per page by default, and the FortiGate cannot follow the next page: with 31 or more blocks its update fails and it keeps its old list. With the limit the whole list comes in one response; 2,000 blocks pull in about 10 seconds.
{{% /notice %}}

**You are done when** `execute update-external-resource SOAR-AutoBlock-IP` followed by **Security Fabric** > **External Connectors** shows the feed with its current blocks. An empty list is correct until the first block.

### Which alerts it covers

**Reputation, Block, Approve** starts on new alerts whose name begins with `IOC-POC`, the test alerts below. To cover your own alerts, change the trigger filter on its **On Alert Created** step.

It checks the first **public** IP of the alert: the source IP, else the destination IP. An outbound alert from an internal host (`192.168.x.x` to an outside server) checks the outside server. An alert with no public IP, such as a disk or CPU warning, stops before any lookup and is left unchanged.

### Settings

The values the playbook decides with are collection settings. Edit them on the **Playbook Control Panel** dashboard widget, or in the **Configuration** step of **Reputation, Block, Approve**:

| Setting | Default | What it does |
|---|---|---|
| **FortiGuard critical score** | `80` | An IP at or above this FortiGuard risk score is blocked |
| **VirusTotal critical detections** | `10` | An IP flagged malicious by at least this many VirusTotal engines is blocked |
| **Block before approval** | 2 hours | How long a critical IP stays blocked while the SOC decides |
| **Block after approval** | 30 days | How long an approved block lasts |
| **SOC admins** | `soc@example.com` | Who gets the Approve / Deny email. Change it before the first run |
| **FortiSASE blocklist group** | `SOAR-Blocklist` | The host group on the FortiSASE deny policy |

The email's links use FortiSOAR's own address, the `Server_fqhn` global variable, so they work on any FortiSOAR or FortiSOC.

{{% notice note %}}
If FortiSOAR cannot reach FortiSASE, the FortiSASE steps fail and the playbook carries on: the FortiGate block, the email and the approve, deny and unblock handling still run, and the run ends **Finished with error** on the FortiSASE step. The sync changes nothing on FortiSASE until it answers again, then catches up.
{{% /notice %}}

### Run it

1. **Alerts** > **Execute** > **Generate IOC Test Alert**. The form opens with a **Scenario** dropdown. Leave it on **Random**, or pick **SSH**, **RDP**, **Web** or **Scan** for a specific kind of attack. Select **Execute** and the playbook creates an `IOC-POC …` alert.

   ![The Generate IOC Test Alert form with the Scenario dropdown](28-ioc-generate-form.png?height=400px)

   Choose **Specify** to show the **Attacker IP** field, and type the IP to use. Leave the field blank and the playbook picks a fresh Tor-exit IP.

   ![The form with Specify chosen, showing the Attacker IP field](29-ioc-generate-specify.png?height=400px)

2. The **Reputation, Block, Approve** playbook starts on its own. It scores the IP, and when the IP is critical it blocks on both enforcement points (for two hours, by default) and emails the SOC admins. The playbook steps are on its canvas:

   ![The Reputation, Block, Approve playbook canvas](32-ioc-reputation-canvas.png?height=500px)

   The alert's **Comments** record every step, so one view shows the whole lifecycle:

   ![The alert's comment timeline for an approved block: critical verdict, FortiGate feed block, then SOC admin APPROVED](26-ioc-alert-timeline.png?height=600px)

   Read the comments top to bottom. The first comment is the critical verdict with its FortiGuard and VirusTotal scores and the note **Added to the FortiGate block feed for 2 hours. Waiting for SOC admin approval.** The last comment is the decision: **SOC admin APPROVED.** or **SOC admin DENIED.**

   ![The alert's comment timeline for a denied block: critical verdict, FortiGate feed block, then SOC admin DENIED](30-ioc-alert-timeline-deny.png?height=600px)

3. **Decide from the email.** The SOC admins get an **Approve / Deny** link. It opens a FortiSOAR form with no login, and the form takes an optional reason. **Approve** extends the block to 30 days on the FortiGate feed, and the FortiSASE host stays for as long as the block is live. **Deny** removes the block from both enforcement points at once. A duplicate alert never shortens an approved block, and a deny on a duplicate never undoes an approval.

### Unblock early

To lift a block before it lapses, open the alert and select **Execute** > **Unblock IOC**. It expires the FortiGate feed record, and the sync removes the IP's `SOAR-BLK-<ip>-<date>` host from the FortiSASE group. The FortiGate drops the block on its next feed refresh, about one minute later.

![The Unblock IOC action on the alert's Execute menu](27-ioc-unblock-execute.png?height=600px)

![The life of a block: two hours pending, thirty days approved, or removed](ioc-autoblock-lifecycle.png?width=900px)
{{% notice tip %}}
Blocks are time-bound on both enforcement points. The FortiGate feed record carries a `validUntil`, and the FortiSASE host is named `SOAR-BLK-<ip>-<date>`. The sync runs every 5 minutes, so an unanswered block also lapses from FortiSASE on its own, not only from the FortiGate.
{{% /notice %}}

The collection is also published on **soarshelf** as *IOC Auto-Block (FortiGate TAXII + FortiSASE)*.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| **Get Policy** fails with **Resource Not Found** | No policy has that name | Create the policy first, or check the name's spelling and case |
| **Create Address** fails with **Request body is invalid** | The subnet is not in CIDR form | Enter the subnet with its prefix length, for example `203.0.113.10/32` |
| Every connector step fails on its configuration | The FortiSASE connector has no default configuration | Mark the healthy FortiSASE configuration as the default |
| A step fails with **502 Bad Gateway** | FortiSOAR's connector service was restarting | Run the playbook again |
| **Block Indicators** comments **added 0** with nothing skipped | The alert has no linked IP Address or Domain indicators | Link the indicators to the alert first |
| The audit's **ENV** is empty | Debug mode was turned off on the playbook | Re-import the collection, which turns it back on |
