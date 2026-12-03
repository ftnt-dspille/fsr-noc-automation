---
title: "Lab: FortiSASE Address and Policy Automation"
linkTitle: "FortiSASE Policy Automation"
weight: 86
description: "Import and run a FortiSOAR playbook that creates a FortiSASE address object, adds it to an address group and puts the group on an outbound policy."
---

## Lab Overview

**What You'll Learn:**

- Connect FortiSOAR to FortiSASE with the Fortinet FortiSASE connector
- Import a playbook that creates an address object, adds it to an address group and puts the group on an outbound policy
- Run it with inputs and check the result in FortiSASE

**Tested with:** the Fortinet FortiSASE connector 1.0.0 from the Content Hub, against a live FortiSASE tenant.

This is the FortiSASE counterpart of the [Policy Request Automation](../chapter-08-policy-automation/) lab: there FortiSOAR writes firewall policies to FortiManager; here it writes address objects, groups and policy destinations to FortiSASE.

---

## How It Works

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

1. In FortiSOAR, select **Content Hub** in the left navigation bar, then the **Discover** tab, and search for `FortiSASE`.

   ![Content Hub search for FortiSASE](01-content-hub-search.png?height=500px)

2. Install the **Fortinet FortiSASE** connector.
3. On its **Configurations** tab, select **Add New Configuration** and fill it:
   - **Server URL:** `https://portal.prod.fortisase.com` (the default)
   - **Authentication Method:** **Username/Password**
   - **Username:** the API ID from the credential file
   - **Password:** the `password` from the credential file
   - **Client ID:** `FortiSASE`
4. Select **Mark As Default Configuration**. The playbook runs every step on the connector's default configuration.
5. Select **Save**.

**You are done when** the configuration's health check shows **Available**.

---

## 2. Download and import the playbook

**Download: [`fortisase-address-to-policy.json`](/playbooks/fortisase-address-to-policy.json)** -- a FortiSOAR playbook collection export. The [commented source](/playbooks/fortisase-address-to-policy.yaml) is the same playbook as readable YAML.

1. In FortiSOAR, open **Orchestration** > **Playbooks**.
2. Select **Import** and choose `fortisase-address-to-policy.json`.

**You are done when** the **Workshop FortiSASE** collection shows one playbook, **Add Address to FortiSASE Policy**.

![The imported Workshop FortiSASE collection](02-collection-imported.png?height=500px)

---

## 3. Run the playbook

The policy you name must already exist: the playbook adds a destination to it, it does not create policies.

{{% notice warning %}}
The playbook changes a live policy. Try it first on a **disabled** policy: an enabled policy starts matching the new address as soon as the playbook finishes.
{{% /notice %}}

1. Open the **Alerts** module and select **Execute** > **Add Address to FortiSASE Policy**. It runs once with your inputs; it does not need a selected record.

   ![The playbook in the Execute menu](03-execute-menu.png?height=300px)

2. Fill the inputs:

   | Field | Example | What it is |
   |---|---|---|
   | **Address Name** | `WORKSHOP-SCRATCH-HOST` | The address object's name in FortiSASE |
   | **Subnet** | `203.0.113.10/32` | The subnet the address holds, in CIDR form |
   | **Address Group** | `WORKSHOP-SCRATCH-GRP` | The address group to add it to |
   | **Outbound Policy** | `WORKSHOP-SCRATCH-POL` | The existing outbound policy that gets the group as a destination |

   ![The playbook's input form, filled](04-inputs.png?height=350px)

3. Select **Execute**, then open **Executed Playbook Logs** from the top bar. On a first run, **Create Address**, **Create Group** and **Add Group To Policy** run, and **Add To Group** is skipped. On a second run with the same inputs, the three create and add steps are skipped.

   ![The finished run in Executed Playbook Logs](05-log.png?height=500px)

**You are done when** FortiSASE shows the address in the group, and the group in the policy's destinations.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| **Get Policy** fails with **Resource Not Found** | No policy has that name | Create the policy first, or check the name's spelling and case |
| **Create Address** fails with **Request body is invalid** | The subnet is not in CIDR form | Enter the subnet with its prefix length, for example `203.0.113.10/32` |
| Every connector step fails on its configuration | The FortiSASE connector has no default configuration | Mark the healthy FortiSASE configuration as the default |
