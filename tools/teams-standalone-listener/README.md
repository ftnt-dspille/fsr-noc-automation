# Teams standalone listener

A standalone replacement for the shipped Microsoft Teams connector's bot
listener, split into three pieces so the public side can live in Azure and the
SOAR side stays on the workstation:

* **`receiver/`** -- FastAPI ASGI app, deployed as an Azure Function
  (`deploy/` is the function-app package). Validates the inbound Bot Framework
  JWT, sanity-checks the activity, enqueues the RAW body, returns 200.
* **`listener/sender.py`** -- workstation-side sender. Watches the box's
  pending Teams-channel manual inputs, renders each prompt as an Adaptive Card
  and posts it through the Bot Connector REST API -- the outbound half of the
  card-delivery path.
* **`listener/`** -- workstation-side listener (poll loop). Queue > dedupe >
  identity check > pyfsr manual-input resume > Bot Connector REST replies,
  card update/delete, and the `status` / `ack` chat commands.
* **`common/`** -- tiny env-file loader (credentials come from the environment
  or an env file you point at -- nothing secret lives in this tree).

The resume shape and the responder-identity seam follow
[`MANUAL_INPUT_CHANNELS.md`](https://github.com/ftnt-dspille/fsr-playbook-framework/blob/main/data/MANUAL_INPUT_CHANNELS.md)
(data/ of the [fsr-playbook-framework](https://github.com/ftnt-dspille/fsr-playbook-framework)
repo). The FortiSOAR calls go through
[pyfsr](https://github.com/ftnt-dspille/pyfsr) only -- never raw HTTP.

## Architecture

```
        Microsoft Teams                    (public HTTPS)                      workstation, outbound-only
  ┌────────────────────┐    Adaptive Card     ┌──────────────────────────┐    ┌──────────────────────────────────┐
  │  user clicks       │    Action.Submit     │  Azure Functions (ASGI)  │    │  listener/  (poll loop)          │
  │  "Approve" button  │ ───────────────────▶ │  receiver/               │    │                                  │
  └────────────────────┘   POST /api/messages │  1. JWT validation       │    │   Azure Storage Queue  ◀── poll ─┤
                              (Bearer JWT)    │     (iss allow-list,     │    │        │                         │
                                              │      aud==app id, RS256  │    │        ▼                         │
                                              │      via JWKS,           │    │   dedupe (sqlite, activity.id)   │
                                              │      serviceurl claim)   │    │        │                         │
                                              │  2. sanity: type=message │    │        ▼                         │
                                              │     channelId msteams/   │    │   identity check                 │
                                              │     msframes             │    │   (channelData.tenant.id,        │
                                              │  3. enqueue RAW body     │    │    from.aadObjectId)             │
                                              │  4. 200  (<1s of work;   │    │        │                         │
                                              │     Teams budget 10-15s) │    │        ▼                         │
                                              └────────────┬─────────────┘    │   pyfsr manual_input.resume()    │
                                                           │ put              │   → POST .../wfinput_resume/     │
                                                           ▼                  │     (+ responder identity keys)  │
                                              ┌──────────────────────────┐    │        │                         │
                                              │  Azure Storage Queue     │    │        ▼                         │
                                              │  (+ <queue>-poison)      │───▶│   Bot Connector REST (outbound): │
                                              └──────────────────────────┘    │   • ack reply  POST  .../activities
    login.microsoftonline.com/{tenant}/oauth2/v2.0/token  ◀── client_credentials ─┤     (card already consumed case)
    scope https://api.botframework.com/.default           ─── bearer token     ──▶│   • card delete DELETE .../activities/{id}
                                                                               │     (cardId map file, replyToId   │
                                                                               │      fallback)                   │
                                                                               └──────────────────────────────────┘
```

The outbound half (not in the diagram): `listener/sender.py` polls the box's
manual-input queue for rows whose External Channel list carries the Microsoft
Teams picklist value's IRI, builds the Adaptive Card from the prompt's form
schema, posts it through the Bot Connector REST API to the target
conversation, and records where each card landed so the listener can update or
delete it on the click.

## Typing: pydantic contracts at every boundary

Every data shape that crosses a boundary is a pydantic model (v2), so drift
fails loudly at the edge instead of silently mis-delivering a card:

| Boundary | Model(s) | Module | Philosophy |
|---|---|---|---|
| FSR pending-input row (in) | `ManualInputRow`, `InputSchema`, `InputVariable`, `ResponseOption`, `ResponseMapping` | `listener/models.py` | act-on fields strict, the rest ignored; a non-numeric id cannot form an `action_id`, so it fails validation and the row is skipped with a logged warning |
| Adaptive card (out) | `AdaptiveCard`, `SubmitAction`, `SubmitActionData` | `listener/models.py` | body blocks stay open; `actions[].data` is exactly the three reserved keys (`value`, `action_id`, `cardId`) the parser reserves |
| Teams activity (in) | `TeamsActivity`, `ActionContext` | `listener/activity.py` | deliberately TOLERANT: missing `aadObjectId` is a security signal (reject), never a validation crash |
| Resume wire shape | `ResumeRequest` | `listener/resume.py` | `extra="forbid"`; all ids from ONE card's `action_id`, posted via `model_dump()` |
| Bot Framework token | `TokenResponse` | `listener/token.py` | malformed token document > `ReplyTokenError`, never a leaked `None` |
| Replies / card send | `ReplyMessage`, `CardMessage`, `Attachment`, `SentActivity` | `listener/replies.py` | outbound bytes are model dumps; the card-send response's `id` is required (the card map keys on it) |
| Card map entry | `CardLocation` | `listener/cardmap.py` | validated on every read; malformed entry degrades to the `replyToId` fallback |
| Dedupe row | `SeenRecord` | `listener/dedupe.py` | the sqlite row's typed shape |
| Queue message | `QueueMessage` | `receiver/queueing.py` | sink/poller contract |
| Accepted activity | `AcceptedActivity`, `ConversationRef` | `receiver/app.py` | defense in depth behind the hand-rolled 400 checks (which own the detail strings) |
| JWT claims | `JwtClaims` | `receiver/jwt_validator.py` | the claims the validator decides on (`serviceurl`, `tid`); everything else ignored |
| JWK | `Jwk` | `receiver/jwks.py` | `kid` required; one malformed key in an HTTP JWKS is skipped, never fatal |
| Config (both sides) | `ListenerConfig`, `ReceiverConfig`, `JwtValidatorConfig` | `config.py` files | bad env values fail at startup with a named field |

## The design locks, as implemented

| Lock | Where |
|---|---|
| 10-15s response budget; enqueue RAW body; return 200 | `receiver/app.py` |
| Dedupe on `activity.id` (+ `conversation.id`) | `listener/dedupe.py` (sqlite, restart-safe), `listener/poller.py` |
| Issuer allow-list `{api.botframework.com, sts.windows.net/<tid>/, login.microsoftonline.com/<tid>/v2.0}`; `aud == app id`; `tid == <tid>` on Entra tokens | `receiver/jwt_validator.py` |
| RS256 via JWKS, injectable key source, 24h refresh | `receiver/jwks.py` |
| `serviceurl` claim == body `serviceUrl` | `receiver/jwt_validator.py` (403) |
| Identity key `(channelData.tenant.id, from.aadObjectId)`; missing aadObjectId = reject; foreign tenant = reject | `listener/activity.py`, `listener/poller.py` |
| Reply token from the **tenant** endpoint, cached until ~5 min before expiry | `listener/token.py` |
| Card lifecycle: `cardId > (serviceUrl, conversationId, activityId)` map file primary, `replyToId` fallback | `listener/cardmap.py`, `listener/poller.py` |
| Connector behaviors: ack "Input submitted successfully", dedup "This input request is already submitted or the relevant playbook is terminated!", card delete on submit | `listener/resume.py`, `listener/poller.py` (exact connector strings) |
| Poison: `dequeue_count > 5` > `<queue>-poison` + delete | `listener/poller.py`, `receiver/queueing.py` |
| Stay on `Action.Submit` (no Universal Actions / invoke) | nothing to implement -- the receiver treats clicks as ordinary `message` activities with `value` |

## JWT validation rules (receiver)

Bearer token required on `POST /api/messages`.

| Check | Failure |
|---|---|
| missing/malformed bearer header, garbage token, expired, wrong `aud`, bad signature, unknown `kid`, missing `kid`, non-RS256 alg, unknown issuer | **401** |
| Entra-form issuer with wrong `tid`, missing `serviceurl` claim, `serviceurl` = body `serviceUrl` | **403** |
| body not JSON / not an object / `type != message` / `channelId` not in `{msteams, msframes}` / missing conversation.id | **400** (auth failures take precedence) |
| `GET /healthz` | anonymous, read-only |

Every real inbound token logs `iss/aud/tid/serviceurl/ver`. Clock skew:
5 minutes. The JWKS key source is pluggable: `HttpJWKSKeySource` (production,
refreshes at most every 24 h, opportunistic refetch on unknown `kid`) and
`StaticJWKSKeySource` (tests + smoke). **The validator is implemented by hand
with `pyjwt[crypto]`** -- the Microsoft 365 Agents SDK's
`jwt_authorization_middleware` (package `microsoft-agents-hosting-fastapi`) is
the production alternative; it was not pulled because offline tests need
injectable keys, and because the SDK's issuer validation is opt-in and
serviceUrl enforcement is off by default -- the two checks that matter most
here.

## The listener's resume call (pyfsr)

Never raw HTTP: `client.manual_input.resume(workflow_id=..., step_iri=...,
step_id=..., manual_input_id=..., user=..., input=...)` (pyfsr pins the
`wfinput_resume` shape and the 180s no-retry timeout). `workflow_id`,
`input_id`, `step_id` all come from the same card's `action_id`
(`<workflow>_<input_id>_<step_id>`). The responder identity rides the
documented seam -- extra `input` keys pass through verbatim into
`vars.steps.<step>.input` (live-verified on 8.0.1):

* `responder_aad_object_id` -- `activity.from.aadObjectId`
* `responder_display_name` -- `activity.from.name`

The body's `user` field is passed as `""` (configurable via `FSR_RESUME_USER`):
on an authenticated call the server ignores it and attributes the resume to the
calling principal -- live-verified; the injected keys are the identity of
record.

pyfsr comes from PyPI (`pip install pyfsr`). `listener/fsr_client.py` also
honors `PYFSR_SRC` pointing at a source tree, for uninstalled checkouts. The
client is duck-typed everywhere; tests inject a fake.

## Run it with no Microsoft 365 tenant

`tools/offline_demo.py` runs the sender, the receiver and the listener against a
mockpack server that plays Teams. Cards arrive in the mock's Teams page,
you answer them there, and the runs go on:

```bash
pip install -r requirements.txt jinja2
python tools/offline_demo.py --mock http://127.0.0.1:8765/msgraph-teams --channel SOC/Incidents
```

Without a FortiSOAR it walks the chapter's exported playbooks itself. With `--fsr <alias> --channel-iri <iri>` it
serves a real one from the pyfsr instance registry. `--oncall` adds the @mention and `--assign` sends the questions
to one person's chat.

To leave it running, use `--repeat` or the image in `deploy/offline-demo/`: finished flows start again.

## Chat commands

Inbound text messages to the bot that match `status <INC-XXXX>` or
`ack <INC-XXXX>` (any other text is ignored) are answered from FortiSOAR by
`listener/commands.py`: `status` reads the incident (title, status, severity)
via `client.incidents.list`; `ack` adds an acknowledgement comment naming the
Teams responder. Both run only after the poller's identity gate (a
tenant-checked `aadObjectId`), so an unattributable click gets no command
answer.

## Environment variables

Copy `.env.example` to `.env` (or point `TEAMS_LISTENER_ENV_FILE` at your own
file). Loader order: `$TEAMS_LISTENER_ENV_FILE` > `./.env`; explicit
environment always wins.

| Variable | Used by | Meaning |
|---|---|---|
| `M365_BOT_CLIENT_ID` / `M365_BOT_CLIENT_SECRET` / `M365_TENANT_ID` | sender, receiver, listener | the single-tenant bot app registration |
| `M365_BOT_APP_ID` | receiver, sender | expected `aud`; defaults to client id |
| `M365_EXPECTED_TENANT_ID` | receiver, listener | issuer allow-list + identity check; defaults to `M365_TENANT_ID` |
| `M365_JWKS_MODE` / `M365_JWKS_URL` / `M365_JWKS_FILE` | receiver | `http` (default) or `static` file for tests/smoke |
| `TEAMS_QUEUE_BACKEND` | receiver, listener | `azure` (default) or `memory` (tests/smoke) |
| `AZURE_STORAGE_QUEUE_NAME` / `AZURE_STORAGE_QUEUE_CONNECTION_STRING` / `AZURE_STORAGE_ACCOUNT_URL` | receiver, sender, listener | queue handoff (connection string or Entra auth) |
| `TEAMS_EXTERNAL_CHANNEL_IRIS` | sender | the Microsoft Teams picklist value's IRI -- the same value the Manual Input steps declare |
| `TEAMS_TARGET_CONVERSATION_ID` | sender | the conversation the default card lands in |
| `TEAMS_SERVICE_URL` | sender | the Bot Framework service URL; the default serves most tenants |
| `TEAMS_SENDER_DB` | sender | sender state (where each delivered card landed) |
| `TEAMS_ONCALL_AAD_OBJECT_ID` / `TEAMS_ONCALL_NAME` | sender | @mention delivery target |
| `TEAMS_THREAD_PER_INCIDENT` | sender | one thread per incident |
| `TEAMS_PERSONAL_AAD_OBJECT_ID` | sender | 1:1 chat delivery target |
| `TEAMS_DEDUPE_DB` / `TEAMS_CARD_MAP_FILE` | listener | restart-safe state paths |
| `TEAMS_POISON_AFTER` / `TEAMS_POLL_INTERVAL` | listener | poison threshold (default 5), idle poll seconds |
| `TEAMS_AFTER_ANSWER` | listener | `update` (default) or `delete` the consumed card |
| `FSR_INSTANCE` | listener | pyfsr instance alias from `~/.pyfsr/instances.toml` |
| `FSR_RESUME_USER` | listener | optional `user` IRI for the resume body (inert on authenticated calls) |

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# all tests (fully offline; azurite contract test skips itself when absent)
.venv/bin/python -m pytest

# offline smoke: real uvicorn on 127.0.0.1, signed click lands in the queue
.venv/bin/python scripts/smoke_receiver.py

# receiver locally (memory queue, static JWKS file you minted)
TEAMS_QUEUE_BACKEND=memory M365_JWKS_MODE=static M365_JWKS_FILE=jwks.json \
  M365_BOT_APP_ID=<app-id> M365_TENANT_ID=<tenant-id> \
  .venv/bin/uvicorn receiver.main:app --port 8080

# sender on the workstation (one delivery cycle, then exit)
.venv/bin/python -m listener.sender --once

# listener on the workstation (needs .env + FSR_INSTANCE)
.venv/bin/python -m listener
```

Receiver to Azure Functions: `deploy/` is the function-app package
(`function_app.py` wraps the same FastAPI app, `host.json` sets
`routePrefix: ""` so the endpoint stays `POST /api/messages`); publish it with
your normal Azure Functions flow and point the bot's messaging endpoint at it.

## What's offline-tested vs needs-live

**Offline-tested (135 passing tests, no network):**

* JWT validation: all three issuer forms accepted; wrong aud / expired /
  beyond-skew / serviceurl mismatch / missing serviceurl claim / wrong
  signature / unknown issuer / foreign-tenant issuer / tid mismatch / HS256 /
  missing+unknown kid / garbage = rejected with the right status.
* Receiver end-to-end over TestClient: valid POST > 200 + RAW body in the
  InMemory queue; every 401/403/400 case; anonymous `/healthz`.
* JWKS source refresh: 24h refresh, throttled unknown-kid refetch.
* Queue contract semantics on the InMemory sink (at-least-once redelivery,
  dequeue counts, poison list) -- plus an **Azurite** contract test for
  `AzureStorageQueueSink` that runs only when azurite is already available
  (`azurite` on PATH or `npx --no-install azurite`); it skips otherwise and
  never installs npm/docker packages.
* Dedupe: first sight / duplicate / other conversation / restart safety.
* Reply token: tenant-endpoint form body (grant_type, client_id/secret,
  `scope=https://api.botframework.com/.default`), cache until 5 min before
  expiry, error surfacing.
* Replies: `POST {serviceUrl}/v3/conversations/{id}/activities` with bearer;
  `DELETE .../activities/{activityId}`; serviceUrl taken verbatim from the
  activity.
* Card map: primary resolution, `replyToId` fallback, persistence.
* Resume: exact pyfsr call shape vs MANUAL_INPUT_CHANNELS.md; identity keys
  `responder_aad_object_id`/`responder_display_name` land in `input`;
  routing keys stripped; already-resumed classification.
* Sender: form-schema to Adaptive Card rendering (field-type dispatch,
  dynamic choices, required labels), the three reserved `actions[].data`
  keys, the pending-row model (live shape, non-numeric ids rejected),
  delivery + card-map recording, idempotent redelivery.
* Delivery modes and card update: @mention, thread-per-incident, 1:1 chat;
  the answered card updates in place and names the responder;
  `TEAMS_AFTER_ANSWER` update vs delete; datetime parts merged into the
  resume input.
* Poller: happy path, duplicate redelivery > dedup reply, missing
  aadObjectId / foreign tenant > reject without resume, transient failure >
  redelivery, already-resumed > dedup path, poison after N dequeues,
  malformed JSON > poison.
* Commands: `status` / `ack` parsing (with the Teams mention prefix),
  incident lookup, missing-incident reply, acknowledgement comment, command
  failure surfaced as a user-visible reply.

**Needs-live (the real tenant/box):** real Bot Framework JWT shapes on your
tenant (capture one real POST before wiring the queue), Storage Queue RBAC
with the real account, the pyfsr resume against a live paused run, real
card delivery/click end-to-end, and Azure Functions hosting (Flex
Consumption, `routePrefix: ""`).

## Deviations / judgment calls

1. **Validator hand-rolled** -- Agents SDK middleware noted as the production
   alternative, above.
2. **401 vs 403 mapping**: authentication failures > 401; authenticated but
   not allowed (tid mismatch, serviceurl mismatch) > 403. An off-list issuer
   is an authentication failure here > 401. On-list-issuer-with-wrong-tid is
   403. Both are documented in the test names.
3. **Auth before body sanity**: a body without `serviceUrl` answers 403
   (token claim can never match) rather than 400 when a validator is
   configured; without a validator it's 400.
4. **Dedupe marks only after the resume side effect** (or an authoritative
   already-resumed rejection): a crash between resume and mark redelivers,
   and the SOAR-side "already resumed" guard backstops -- no silent message
   loss, no double resume.
5. **Card delete is best-effort** (logged, never raised): in the queue model
   a failed delete must not redeliver a resume. On a transient resume failure
   the card is intentionally NOT deleted, so the queue retry can still
   complete the flow.
6. **`user=""` in the resume body** -- see the pyfsr section; `FSR_RESUME_USER`
   exists for a future aadObjectId > people-IRI mapping.
7. **`channelId` accepts `msframes` and `msteams`**; only `msteams` has been
   observed in practice.
8. **InMemoryQueueSink** simulates visibility timeouts and dequeue counts
   (at-least-once) but not long-poll blocking; the poll loop sleeps between
   empty receives instead.
9. **Reply token without MSAL** -- plain requests + cache.
