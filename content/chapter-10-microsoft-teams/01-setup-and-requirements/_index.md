---
title: "Setup: what it takes to run this chapter"
linkTitle: "Setup"
weight: 10
description: "The full setup behind the chapter - the Microsoft tenant side (two Entra apps, the Azure Bot, the app package, a test team) and the FortiSOAR side (connector, manual-input channels, and the card-delivery path that carries a prompt out to Teams and a click back to the box)."
tags: ["hands-on", "knowledge"]
---

The chapter pages show a working system. This page shows what stands it up: every piece on the
Microsoft tenant side, every piece on the FortiSOAR side, and the card-delivery path that stock
documentation stops short of. Nothing here needs an inbound endpoint on the FortiSOAR box or on
your workstation  --  the only public URL in the whole path is the Azure Function that receives card
clicks.

## 1. What you need before you start

- A Microsoft 365 tenant with Teams and Exchange Online mailboxes for your test users. An E5
  trial covers it.
- An Azure subscription in the **same** tenant. The bot path runs on free tiers: an Azure Bot
  F0, a consumption Function, and a Storage queue.
- A FortiSOAR appliance with the Microsoft Teams v2 connector installed, reachable from your
  workstation over HTTPS.
- Test users: a team owner and at least one member, both with mailboxes.

## 2. The Microsoft side

### 2.1 Register two Entra apps, and keep them separate

Two app registrations, two different jobs, both created under **App registrations** in the
[Azure portal](https://portal.azure.com):

- **The connector app** drives Microsoft Graph. Register it single-tenant, create a client
  secret, then under **API permissions > Add a permission > Microsoft Graph > Application
  permissions** add the roles the operations you run need, and finish with **Grant admin
  consent**. Graph names any role you missed in the 403 the operation answers with, so a
  failure tells you exactly what to add.
- **The bot app** is the bot's identity on the Bot Framework. Register it separately with its
  own client secret  --  the Azure Bot resource ([section 2.3](#23-create-the-azure-bot-and-enable-its-teams-channel)) points at it, and the app package
  embeds its id. Give it **no** Graph permissions at all: it never calls Graph, so every role
  it carried would be pure extra attack surface.

The demo collection's operations need these application permissions, grouped by the chapter
surface they serve:

| Area | Application permissions | What the chapter runs through them |
|---|---|---|
| Teams and channels | `Team.Create`, `Team.ReadBasic.All`, `Group.ReadWrite.All`, `TeamMember.ReadWrite.All`, `Channel.Create`, `ChannelSettings.ReadWrite.All`, `Channel.Delete.All`, `ChannelMember.ReadWrite.All` | standing up the demo team and the channels the playbooks address, membership changes, and teardown |
| Channel messages | `ChannelMessage.Read.All` | reading the messages in those channels |
| App installs | `TeamsAppInstallation.ReadWriteForTeam.All`, `TeamsAppInstallation.ReadWriteForUser.All`, `TeamsAppInstallation.ReadWriteForChat.All` | installing the app into a team, a user's personal scope, and a chat  --  the installs in [section 2.4](#24-build-upload-and-install-the-app-package) |
| Chats | `Chat.Create`, `Chat.ReadBasic.All`, `Chat.ReadWrite.All`, `ChatMember.Read.All`, `ChatMember.ReadWrite.All` | the 1:1 and group-chat delivery options the sender supports |
| People | `Presence.Read.All`, `Directory.Read.All` | presence and directory lookups behind the people-facing operations |

![The New registration form: the connector app's name filled in, single-tenant accounts, and the Register button](../setup-ms-app-register.png?height=500px)

Two registrations rather than one shared identity, because the halves authenticate
differently: the connector app exchanges its tenant id, client id and secret for a Graph
token at the tenant endpoint, while the bot app gets its tokens from the Bot Framework, as
itself. The bot's secret also lives outside the box  --  the sender and the receiver in
[section 4](#4-the-card-delivery-path) hold it  --  so a shared identity would hand every holder of that secret the Graph
application permissions too. The connector configuration has two credential blocks
precisely because these are two apps: the Graph block and the bot block must not share an
identity.

The **App registrations** list then shows both rows, each with its own **Application (client)
ID**. Copy both ids somewhere you can paste from  --  the Azure Bot form ([section 2.3](#23-create-the-azure-bot-and-enable-its-teams-channel)) and the
connector configuration ([section 3.2](#32-configure-the-connector)) both want them.

![The two app registrations in one list: the connector app and the bot app, each with its own client id and secret](../setup-ms-app-registrations.png?height=500px)

Give the connector app its Graph roles: open it, go to **API permissions**, **Add a
permission**, **Microsoft Graph**, and switch the picker to **Application permissions**.
Search for each role from the list above, tick it, and let the selection pile up  --  **Add
permissions** applies the whole selection at once.

![The permission picker: Microsoft Graph's Application permissions tab with the roles selected  --  Add permissions applies the whole selection at once](../setup-ms-api-permissions-picker.png?height=500px)

Back on the **API permissions** page, finish with **Grant admin consent for** your tenant
(the button on that page, confirmed with **Yes**). Every row's status then flips to a green
**Granted for** your tenant  --  a row left **Not granted** is the 403 you have not had yet.

![The connector app's Microsoft Graph permissions sorted by type: the application-permission rows, granted for the tenant](../setup-ms-api-permissions.png?height=500px)

The connector's client secret comes from **Certificates & secrets > Client secrets > New
client secret**: a description, keep the suggested expiry, **Add**.

![The New client secret panel: the description filled in, before Add  --  the portal shows the secret's value exactly once, right after the Add](../setup-ms-client-secret-add.png?height=500px)

The **Value** shows exactly once, right after the Add  --  copy it before you leave the page.
From then on the portal masks it: the secrets list shows only the description, expiry and
id, and a lost value means a new secret, not a recovery.

![The connector app's client secret: the portal masks the value permanently  --  only the secret's description, expiry and id are ever shown](../setup-ms-client-secret.png)

The bot app gets none of this except its own secret: its **API permissions** page stays
empty, **No permissions configured**  --  that emptiness is the point, so do not add roles to
it "to be safe".

![The bot app's API permissions page: no configured permissions  --  the bot never calls Graph, so it carries no roles](../setup-ms-bot-app-no-permissions.png?height=500px)

### 2.2 Allow custom app upload

In the [Teams admin center](https://admin.teams.microsoft.com), open **Teams apps**, then
**Setup policies**, and allow custom app upload (or turn it on org-wide). A new tenant can take
up to half an hour before this page behaves.

![The Global (Org-wide default) setup policy with Upload custom apps turned on](../setup-ms-setup-policy.png?height=500px)

### 2.3 Create the Azure Bot and enable its Teams channel

Create an Azure Bot resource in the [Azure portal](https://portal.azure.com) gallery
(**Create an Azure Bot**, free **F0** pricing tier). On the form, give it a handle  --  globally
unique across all of Azure  --  place it in a resource group, and under **Microsoft App ID** select
**Use existing app registration** and paste the bot app's **Application (client) ID** from
[section 2.1](#21-register-two-entra-apps-and-keep-them-separate); the form then fixes the app as **Single Tenant**.

![The Azure Bot creation form: the bot handle, the existing bot app registration as the Microsoft App ID, Single Tenant, and the free F0 tier](../setup-ms-bot-create.png?height=700px)

Enable its **Teams** channel, and leave the messaging endpoint pointing at the receiver you
deploy in [section 4](#4-the-card-delivery-path)  --  the endpoint is the one public URL in the path. Check the channel's
accepted-terms flag reads true before you test: a fresh bot starts with it false, and a false
flag blocks card delivery with no error anywhere. The portal offers no toggle for the flag.
Fix it by round-tripping the channel resource itself: GET
`/subscriptions/<subscription-id>/resourceGroups/<resource-group>/providers/Microsoft.BotService/botServices/<bot-name>/channels/MsTeamsChannel?api-version=2021-03-01`,
set `acceptedTerms` to true inside `properties.properties`, and PUT the full resource back. A
PUT that carries only the flag is refused with **CHANNEL_NOT_SUPPORTED**  --  the resource must
go back whole.

![The bot's Configuration page: the messaging endpoint at the receiver, with the host shown as a placeholder, plus the bot app's id and tenant](../setup-ms-bot-endpoint.png?height=500px)

The **Teams** channel is added on the bot's **Channels** page: select **Microsoft Teams**, save, and
the page lists it as enabled. That channel is what card delivery rides  --  with the accepted-terms
caveat the paragraph above covers.

![The Azure Bot's channels: the Microsoft Teams channel is enabled](../setup-ms-bot-channels.png?height=500px)

The Azure side ends up three free-tier pieces: the bot, the receiver function, and its storage
account  --  they meet again in [section 4](#4-the-card-delivery-path).

![The resource group after setup: the Azure Bot, the receiver's Function App (its host shown as a placeholder), its Application Insights resource, and the Storage account](../setup-ms-azure-rg.png)

### 2.4 Build, upload, and install the app package

1. Build the app package with the bot app's id embedded (the connector repo ships the build
   tool; pass `--icon` with a 192x192 PNG of the FortiSOAR logo, or the app ships with a
   generated placeholder icon).
2. Upload it as a custom app to your org's app catalog. The Teams admin center's app detail
   page has the **Upload file** control for a new package; the **Actions** menu on
   **Manage apps** can sit disabled while Microsoft finishes the unified app management
   migration (**"We're setting up your new app management experience"**). The
   [Teams client](https://teams.cloud.microsoft) route always works: **Store** > **Manage your
   apps** > **Upload an app** > **Upload an app to your org's app catalog**. A fresh upload
   lands unblocked and available to everyone. The admin center gives each catalog entry its own
   App ID and lists the manifest's application id  --  the bot app's  --  as **External app ID**; two
   apps sharing a display name are separate entries there, told apart by that id.

![The app's catalog page: published version 1.0.1, and the Upload file control that publishes a package](../setup-ms-upload-app.png)

In the Teams client the same upload sits behind **Upload an app** in **Manage your apps**  --  the
**Upload an app to your org's app catalog** choice publishes the package. That control is what
[section 2.2](#22-allow-custom-app-upload)'s custom-app policy unlocks for the person uploading.

![The Teams client's Upload an app dialog: publish to your org's app catalog, or submit the package to your IT admin for approval](../setup-ms-client-upload.png?height=500px)

3. Install it into the test team, **and** install it personally for every test user who will
   click cards. The personal install is not optional: the Teams client only sends card submits
   for an app the clicking user has installed personally, even when the team already has it.
   The bot's Teams channel health log records the failure the personal install prevents:
   `Bot is not installed in user's personal scope`.

![The app in the org's app catalog: unblocked and available to everyone](../setup-ms-manage-apps.png)

Both installs start from the app's store dialog  --  find the app in the org's catalog (**Store** >
**Built for your org**, or its row in **Manage your apps**) and open it. **Add** installs it for the
signed-in user; the dialog's team picker adds it to the test team and one of its channels. The
dialog below shows **Open** rather than **Add** because this test user already has the app  --  an
installed app's dialog doubles as the check that the personal install is still there.

![The app's store dialog for a test user: Open, because the app is already installed for them, and the team channels it can open in](../setup-ms-teams-app.png?height=600px)

### 2.5 Seed the test team

Create the team and the channels your playbooks address, with the owner and members from
[section 1](#1-what-you-need-before-you-start).

![The test team in the Teams client: the SOAR Lab team with the alerts and General channels the demo playbooks address](../setup-ms-test-team.png)

## 3. The FortiSOAR side

### 3.1 Download and install the connector and the form playbooks

This chapter needs two things on the box: the **Microsoft Teams v2** connector and the three form
playbooks it drives. Both are published on [soarshelf](https://soarshelf.pages.dev):

- [Microsoft Teams v2, the connector](https://soarshelf.pages.dev/items/post-manage-and-approve-in-microsoft-teams-through-graph)
- [the Teams forms collection](https://soarshelf.pages.dev/items/microsoft-teams-approvals-forms-for-soc-escalation-noc-chang), the three form playbooks

![The connector's soarshelf listing: version 4.0.4, the Download button, the package name and its sha256](../setup-soarshelf-connector.png?height=500px)

Take the same two files from this chapter:

{{% resources style="blue" title="Download me" pattern="microsoft-teams-*" /%}}

1. On the box, open **Content Hub** > **Manage** (the **Connectors** page) and choose
   **Upload** > **Upload Connector**.
2. Choose `microsoft-teams-v2-4.0.4.tgz`. If a version of the connector is already on the box,
   tick **Replace existing version** before the upload.

   ![The upload answering: the connector added successfully, with its still-empty configuration form](../setup-connector-upload.png?height=500px)

   It joins the **Manage** list as **Microsoft Teams v2**.

   ![Microsoft Teams v2, version 4.0.4, in the Content Hub Manage list](../setup-connector-installed.png?height=500px)
3. In **Orchestration** > **Playbooks**, **Import** `microsoft-teams-forms-1.0.0.json`. The
   collection is named **Teams Forms Lab** -- the working name it shipped under; its three
   playbooks are the ones this chapter runs.

   ![The imported Teams Forms Lab collection and its three playbooks](../setup-forms-imported.png?height=500px)

{{% notice note %}}
The shelf's connector package does not carry the bot listener the connector's own card relay
would run -- a compiled module the shelf does not ship, so its relay operation answers with a
clear error instead. Nothing in this chapter needs it: the card relay is the standalone receiver,
sender and listener in [`tools/teams-standalone-listener`](https://github.com/ftnt-dspille/fsr-noc-automation/tree/main/tools/teams-standalone-listener),
and every Graph operation the chapter calls runs on the package. The connector's
[GitHub repo](https://github.com/ftnt-dspille/microsoft-teams) also carries a newer **4.1.0**
with chat and war-room operations on top; its extra sample playbooks need the delegated
configuration from [section 3.2](#32-configure-the-connector).
{{% /notice %}}

### 3.2 Configure the connector

On the box, open the **Microsoft Teams v2** connector from the **Connectors** page and click
**Configure**; the form's two blocks map to the two apps from [section 2.1](#21-register-two-entra-apps-and-keep-them-separate):

| Field | Value |
|---|---|
| Get Access Token | **Without a User - Application Permission** |
| Server URL | `https://graph.microsoft.com` |
| Tenant ID / Client ID / Client Secret | the connector app's |
| Enable Bot Communication | on |
| App Service URL | the default |
| App ID / App Password | the bot app's |
| Verify SSL | on |

![The Microsoft Teams v2 connector configuration: the Graph block and the bot block filled, with the secret fields masked](../setup-connector-config.png?height=500px)

Run **Health Check** and expect **Available**.

![The connector's health check answering Available](../setup-health-available.png?height=500px)

If you will run the 4.1.0 sample playbooks, set up a second, **delegated** configuration as well. Their
post-as-user steps (a chat with its first message, channel cards, card edits) cannot run on the application
connection above: the Graph application permissions for those calls do not exist, so the step fails until a
delegated configuration is there. Create it on **On behalf of User - Delegate Permission** with a signed-in
refresh token; the connector repo's [`tools/create_delegated_config.py`](https://github.com/ftnt-dspille/microsoft-teams/blob/main/tools/create_delegated_config.py)
builds it with a local sign-in listener, and the configuration redeems its authorization code on its first
operation, because the code expires. The sample playbooks read the configuration name from their
`delegated_config` variable (default `Teams Delegated`); the [connector README](https://github.com/ftnt-dspille/microsoft-teams#setting-up-a-test-environment)
lists the delegated permissions the app registration needs.

### 3.3 Know the single-tenant token caveat

The shipped connector once hard-coded the `botframework.com` token endpoint, which rejects
single-tenant bot apps with **AADSTS700016**. The fix is a one-line patch so the connector uses
the configuration's own tenant id. Check whether your connector version still carries the
constant before you rely on the stock behavior.

### 3.4 Wire every Manual Input step to the Teams channel

A Manual Input step's delivery wiring is the step's `external_channel_list` argument  --  a list
of External Channel picklist IRIs, one per channel the prompt may travel through. The
Microsoft Teams value's IRI (`/api/3/picklists/<uuid>` on your box) is what puts a prompt on
the Teams path: the platform's own delivery attempts it, and a channel-based sender selects
pending inputs by it.

The designer surfaces this list on the step's **Medium** section: select **Collect input from
External users** and the section reveals the **Communication Modes** chips  --  Slack, Email,
Microsoft Teams  --  which read and write that same argument (each active chip is one IRI in the
list), plus the external delivery controls: the recipients field the form link goes to, the
form-page hosting node, and the option to render rich input forms inline on the external
messaging apps instead of a link page.

That recipients field changes meaning with the channel. For the **Email** channel it is the
email addresses the form link goes to. For the **Microsoft Teams** channel the connector
resolves where the card lands in order: the bot operation's explicit `conversation_id`
parameter when a playbook step calls it directly, then the bot context of the conversation the
run was triggered from (a run started by a bot command already carries it), then this field  -- 
where the Teams channel expects the target conversation's id, not an email address. A
bot-triggered run can leave the field empty; a schedule- or record-triggered one needs the id
pasted there, or the card has nowhere to land.

![The Manual Input step's Medium section with Collect input from External users selected: the Communication Modes chips (Slack, Email, Microsoft Teams) above the form-link delivery controls and the recipients field](../setup-input-delivery.png?height=500px)

The capture selects the option to reveal the section and saves nothing. The chapter's sample
playbooks keep their prompts addressed to internal users and carry the channel list in the
playbook source  --  that source edit is the wiring this chapter does, because the Medium section
saves the audience choice together with the channel list, and an internal approval must stay
internal. Flip a step's Communication Modes chip in the designer only when you mean to move
its audience to the external form-link flow.

{{% notice note %}}
The connector's sample playbooks ship with the literal placeholder `CHANNEL_IRI` in each step's
external channel list  --  a prompt dispatched with the placeholder never reaches Teams, and no
channel-based sender picks it up. If a pending input's channel list shows `CHANNEL_IRI`, the
step was never wired: put the Microsoft Teams picklist value's IRI in the playbook source.
{{% /notice %}}

With the channel wired, FortiSOAR itself attempts the Teams delivery through the connector's
send operation. What happens next is [section 4](#4-the-card-delivery-path).

## 4. The card-delivery path

Two directions, two movers. FortiSOAR pauses a run at the prompt; something must carry the card
out, and something must carry the click back.

![The card-delivery path: the outbound chain from the paused prompt through the sender to the Teams card, and the inbound chain from the card click through the Azure Function and queue to the resume call](../setup-delivery-path.png)

### 4.1 Outbound: prompt to card

The connector's own send path expects a relay service on the box. You have two options: deploy
that relay, or do what this chapter's lab did  --  run a small standalone sender outside the box. The
sender:

1. polls the manual-input queue on the box,
2. selects the rows whose External Channel list contains the Microsoft Teams picklist value's
   IRI (the same value [section 3.4](#34-wire-every-manual-input-step-to-the-teams-channel) wires into the steps),
3. renders the prompt's form schema as an Adaptive Card and posts it through the Bot Connector
   REST API to the target conversation  --  the default is a plain card in a configured channel
   conversation, with options to @mention a user, keep one thread per incident, or open a 1:1
   chat,
4. records where each card landed, so the click path can delete it later.

The default is the plain channel card. The same sender delivers the other modes a step can name,
each into the conversation that mode implies  --  a 1:1 chat with the person, a channel card that
@mentions the on-call engineer, or one thread per incident so a multi-question run stays together:

![The 1:1 chat delivery: the card in the operator's personal chat with the bot](../20-personal-chat-card.png?height=500px)

![The @mention delivery: the card in the channel, the on-call engineer named](../21-oncall-mention-card.png?height=500px)

![The thread-per-incident delivery: an incident's questions kept in one conversation](../22-thread-per-incident.png?height=500px)

While the sender runs, FortiSOAR's own delivery attempt fails harmlessly in the background  -- 
the connector's send operation answers with an error the framework retries quietly. The paused
run just waits for a resume.

### 4.2 Inbound: click to resume

1. The Teams client POSTs the card click to the Azure Bot's messaging endpoint  --  the Azure
   Function from [section 2.3](#23-create-the-azure-bot-and-enable-its-teams-channel). This is the path's only public HTTPS endpoint.
2. The receiver validates the Bot Framework JWT (issuer allow-list, audience equal to the bot
   app id, RS256 signature via JWKS, and a service URL claim that matches the activity), checks
   the activity is a Teams message, enqueues the raw body on a Storage queue, and returns 200
   inside the Teams client's 10-15 second budget.
3. A listener on your workstation polls the queue  --  outbound only  --  deduplicates on the
   activity id, and checks the clicker's identity: the tenant id and the clicker's AAD object
   id. A click without an object id is rejected, not guessed at.
4. The listener resumes the paused run through the manual-input resume API. The card's action id
   carries the workflow, input and step ids, so the resume lands on exactly the prompt that was
   clicked.
5. The resume carries the responder's identity as input keys  --  the bot channels never tell
   FortiSOAR who clicked, so the listener injects the identity it just validated:
   `responder_aad_object_id` and `responder_display_name`.
6. The listener replies **"Input submitted successfully"** in the conversation, answers a double
   click with the already-submitted message, and deletes the consumed card.

A click that lands leaves two artifacts. In the conversation, the listener's acknowledgement, with
the consumed card deleted:

![The alerts channel after a click: the card is gone and its reply thread shows "Input submitted successfully"](../23-input-submitted-ack.png?height=500px)

And in the run, the answering step's output carries the identity the listener injected, so the
audit trail names who answered:

![The answering step's output in the execution log: the submitted value beside the responder's AAD object id and display name, the key highlighted](../24-responder-identity-keys.png?height=500px)

### 4.3 Wire the pieces together

The sender, receiver and listener read one environment file. All three are the
[`tools/teams-standalone-listener`](https://github.com/ftnt-dspille/fsr-noc-automation/tree/main/tools/teams-standalone-listener)
project in this repository (a 135-test offline suite covers the JWT validation, the queue
contract, the resume shape and the card lifecycle). The names that matter:

| Variable | Feeds | Meaning |
|---|---|---|
| `M365_TENANT_ID` | all | the tenant id |
| `M365_BOT_CLIENT_ID` / `M365_BOT_CLIENT_SECRET` | all | the bot app's credentials |
| `M365_BOT_APP_ID` | receiver | the audience the JWT must carry; defaults to the client id |
| `M365_EXPECTED_TENANT_ID` | both | the tenant the JWT and the clicker must match |
| `AZURE_STORAGE_QUEUE_NAME` / `AZURE_STORAGE_QUEUE_CONNECTION_STRING` | both | the queue handoff between receiver and listener |
| `TEAMS_QUEUE_BACKEND` | both | `azure` in production; `memory` for offline tests |
| `TEAMS_EXTERNAL_CHANNEL_IRIS` | sender | the Microsoft Teams picklist value's IRI  --  the same value the steps declare |
| `TEAMS_TARGET_CONVERSATION_ID` | sender | the conversation the default card lands in |
| `TEAMS_SERVICE_URL` | sender | the Bot Framework service URL; the schema default serves most tenants |
| `FSR_INSTANCE` | listener | the FortiSOAR instance the listener resumes against |
| `TEAMS_DEDUPE_DB` / `TEAMS_CARD_MAP_FILE` | listener | restart-safe state for dedupe and card deletion |
| `TEAMS_POISON_AFTER` / `TEAMS_POLL_INTERVAL` | listener | poison threshold and idle poll seconds |

## 5. The demo playbooks

The collection you imported in [section 3.1](#31-download-and-install-the-connector-and-the-form-playbooks)
is the demo content: it is named **Teams Forms Lab** -- the working name the release carried --
and it holds the three form playbooks this chapter walks through (`NOC Change and Outage`,
`SOC Containment and Handoff`, `Teams Ask One Question`). The chapter runs that collection against
a demo team. A box that hosted the development builds shows the same collection under the same
name, so there is nothing to reconcile.

The connector's [4.1.0 package](https://github.com/ftnt-dspille/microsoft-teams) ships five more
sample playbooks on top (war-room and paging helpers: Open Teams Chat for Alert, Incident War Room,
Update War Room Card, Close War Room, Page On-Call); they are optional for this chapter and, being
post-as-user steps, need the delegated configuration from [section 3.2](#32-configure-the-connector).

A reproducer runs the collection itself: install it per [section 3.1](#31-download-and-install-the-connector-and-the-form-playbooks),
seed a team, and wire the form playbooks' channels per
[section 3.4](#34-wire-every-manual-input-step-to-the-teams-channel).

## 6. You are done when

1. You trigger `Teams Ask One Question` and the card lands in the configured conversation.
2. You click **Submit**, the run finishes, and the run's step variables carry the responder
   identity keys.
3. The consumed card disappears from the conversation.

Nothing arrives? Work the table below from the top.

## 7. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Health check fails with **AADSTS700016** | the single-tenant token hard-code ([section 3.3](#33-know-the-single-tenant-token-caveat)) | patch the token endpoint to the configuration's tenant |
| The custom-app upload page stays disabled | the org policy has not propagated yet | wait out the new-tenant delay, recheck **Setup policies** |
| Cards never arrive; the pending input's channel list shows `CHANNEL_IRI` | the step was never wired to a real channel | put the Microsoft Teams picklist value's IRI in every prompt and approval step's `external_channel_list`  --  the step's Medium section shows the same list as its Communication Modes chips |
| Cards never arrive; the channel list is right | the app is not installed for the clicking user personally | install the app personally ([section 2.4](#24-build-upload-and-install-the-app-package)) |
| A click does nothing; the receiver logs a 401 or 403 | JWT validation refused the click | check the messaging endpoint, the bot app id as audience, and the tenant expectations ([section 4.2](#42-inbound-click-to-resume)) |
| A second click answers **"This input request is already submitted or the relevant playbook is terminated!"** | dedupe doing its job | none  --  this is the designed reply |
| The run resumes with no responder identity | the listener did not inject the identity keys | resume through the listener, not a bare API call |
