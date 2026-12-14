// Chapter 8d use cases (ServiceNow NOC demo, scheduled pull flow): pictures for the four branches, Part 1 threat feed and
// the reset. Owned by the use-case pictures; the setup pictures (sections 1-5) stay in chapter-08d-servicenow-noc.
//
// Flow: the reset seeds the changes in state New (approval requested). A branch's first step approves its change in
// ServiceNow (the mock console is read-only, so noc-snow.ts writes the approval through its Table API). The schedule
// "NOC firewall rule pull (every 5 min)" picks the approved change up: the bridge finds or creates the Asset, runs the change
// window guard, creates the Policy Request linked to the Asset, and the Policy Request Automation waits at the decision
// "Show Policy Created" (Push to Firewall / Hold for review). The result playbook writes back to ServiceNow.
//
// Run each branch with ONLY=<its steps>; its first step approves the change. Reset with "NOC Demo - 10 Reset" first. A pending decision
// from an earlier branch must be answered before the next branch starts (the decision step opens the first pending one).
import { chapter, fortisoarPolicy, type StepCtx } from 'docubot';
import { fortisoar, type FortisoarSession } from 'docubot/products/fortisoar';

import { SCENARIO, approveChange, changeNumber } from './noc-snow';

// Each branch's change, by its seeded short description: the number changes on every reset.
const SUCCESS = SCENARIO.success;
const REUSE = SCENARIO.reuse;
const GUARD = SCENARIO.guard;
const HOLD = SCENARIO.hold;
const PULL = 'NOC - Firewall rule pull';
const SHOW = 'Show Policy Created';
const ASK = 'Ask the user to pick which object they want';
const EXISTING_ADDRESS = 'IP-198.51.100.0/24';

async function openSnowChange(page: any, base: URL, number: string): Promise<void> {
  await page.goto(new URL('/change_request_list.do', base).toString(), { waitUntil: 'domcontentloaded' });
  await page.getByRole('link', { name: number, exact: true }).first().click();
  await page.getByText(`Change Request ${number}`).first().waitFor({ timeout: 30_000 });
}

/** Open the first pending manual input among `texts` (the driver re-reads the Tasks panel for 4 minutes at most). */
async function openFirstTaskRow(soar: FortisoarSession, texts: string[]): Promise<string> {
  return soar.ui.tasks.openFirstManualInput(texts, { timeoutMs: 240_000 });
}

/** Shot of the decision window (Push to Firewall / Hold for review). `choice` clicks that button; omit to only shoot. */
async function decide(soar: FortisoarSession, id: string, choice?: 'Push to Firewall' | 'Hold for review'): Promise<void> {
  // An address prompt from the same pull (the address already exists under another name) comes first: answer it.
  const which = await openFirstTaskRow(soar, [ASK, SHOW]);
  if (which === ASK) {
    await soar.page.locator('#pendingDecisionForm-address').selectOption({ label: EXISTING_ADDRESS });
    await soar.page.locator('#submit-pending-decision-btn-0').click();
    await soar.page.locator('.pendinginput-modal.in').first().waitFor({ state: 'detached', timeout: 60_000 }).catch(() => undefined);
    return decide(soar, id, choice);
  }
  const modal = soar.page.locator('.pendinginput-modal.in').first();
  await modal.getByRole('button', { name: 'Push to Firewall', exact: true }).waitFor({ timeout: 30_000 });
  await soar.shot(id, {});
  if (choice) {
    await modal.getByRole('button', { name: choice, exact: true }).click();
    await modal.waitFor({ state: 'detached', timeout: 60_000 });
  }
}

/** The schedule's run of the pull, shown in the Playbook Logs panel (the latest finished run of the pull). */
async function shotPullRun(soar: FortisoarSession, id: string): Promise<void> {
  await soar.ui.executionLog.openExecutionLogs(soar.page);
  await soar.ui.executionLog.selectRun(PULL);
  await soar.ui.executionLog.waitForRunFinished(soar.page, { timeoutMs: 600_000 });
  await soar.shot(id, {});
}

async function shotAsset(soar: FortisoarSession, id: string): Promise<void> {
  const p = soar.page;
  await soar.ui.modules.openModuleList('assets');
  await p.getByText('FortiGate-Edge-01', { exact: true }).first().click();
  await p.getByText('Asset Details').first().waitFor({ timeout: 60_000 });
  // Framing, not a mask: the picture is the Asset's detail header (name, IP, type) and its linked Policy Request under
  // the Policy Requests related tab. The crop stops above the lower Asset Details rows, which carry run-created record ids.
  const tab = p.locator('li.ng-scope', { hasText: /^Policy Requests/ }).first();
  await tab.click();
  const row = p.getByText(/^Policy Requests-\d+$/).first();
  await row.waitFor({ timeout: 60_000 });
  await soar.shot(id, {
    crop: [p.getByText('FortiGate-Edge-01', { exact: true }).first(), tab, row],
    cropPadding: 12,
  });
}

async function shotRequest(soar: FortisoarSession, id: string, number: string): Promise<void> {
  await soar.ui.modules.openModuleList('policy_requests');
  await soar.page.getByText(number).first().click();
  await soar.shot(id, {});
}

/** Shot of the branch's change in ServiceNow, found by its short description; `approve` approves it first. */
async function snowChangeShot(ctx: StepCtx, title: string, id: string, waitText?: string, waitMs = 300_000, approve = false): Promise<void> {
  const page = await ctx.gui('snow');
  const number = await changeNumber(page, title);
  if (approve) await approveChange(ctx, page, number);
  await openSnowChange(page, new URL(page.url()), number);
  if (waitText) await page.getByText(waitText, { exact: false }).first().waitFor({ timeout: waitMs });
  await ctx.shot(page, id, { expect: number });
}

/** The branch's Policy Request, opened by its change number (the Policy Request's request ID). */
async function shotRequestFor(ctx: StepCtx, soar: FortisoarSession, id: string, title: string): Promise<void> {
  const number = await changeNumber(await ctx.gui('snow'), title);
  await shotRequest(soar, id, number);
}

export default chapter('chapter-08d-servicenow-noc', {
  devices: ['soar', 'snow'],
  // The closed changes' work notes carry the policy request's record path (a UUID), which OCR misreads as a key.
  policy: { ...fortisoarPolicy, redact: true, ocrAllow: { ...fortisoarPolicy.ocrAllow, '26-success-change-closed': [/policy_requests\//], '31-reuse-change-closed': [/policy_requests\//] } },
  steps: {
    // ---- success (approved first, then picked up by the scheduled pull)
    'nocu08-21-success-approved': async (ctx: StepCtx) => {
      await snowChangeShot(ctx, SUCCESS, '21-success-change-approved', 'Scheduled', 300_000, true);
    },
    'nocu08-22-success-pull-run': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await shotPullRun(soar, '22-success-pull-run');
    },
    'nocu08-23-success-asset': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await shotAsset(soar, '23-success-asset');
    },
    'nocu08-24-success-request': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await shotRequestFor(ctx, soar, '24-success-policy-request', SUCCESS);
    },
    'nocu08-25-success-decision': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await decide(soar, '25-success-decision-window', 'Push to Firewall');
    },
    'nocu08-26-success-writeback': async (ctx: StepCtx) => {
      await snowChangeShot(ctx, SUCCESS, '26-success-change-closed', 'Closed');
    },
    // ---- reuse (approved first, then picked up by the scheduled pull)
    'nocu08-27-reuse-approved': async (ctx: StepCtx) => {
      await snowChangeShot(ctx, REUSE, '27-reuse-change-approved', 'Scheduled', 300_000, true);
    },
    'nocu08-28-reuse-pull-run': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await shotPullRun(soar, '28-reuse-pull-run');
    },
    'nocu08-29-reuse-request': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await shotRequestFor(ctx, soar, '29-reuse-policy-request', REUSE);
    },
    'nocu08-30-reuse-decision': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await decide(soar, '30-reuse-decision-window', 'Push to Firewall');
    },
    'nocu08-31-reuse-writeback': async (ctx: StepCtx) => {
      await snowChangeShot(ctx, REUSE, '31-reuse-change-closed', 'Closed');
    },
    // ---- guard deny (approved first, then picked up by the scheduled pull)
    'nocu08-32-guard-approved': async (ctx: StepCtx) => {
      await snowChangeShot(ctx, GUARD, '32-guard-change-approved', 'Scheduled', 300_000, true);
    },
    'nocu08-33-guard-pull-run': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await shotPullRun(soar, '33-guard-pull-run');
    },
    'nocu08-34-guard-note': async (ctx: StepCtx) => {
      await snowChangeShot(ctx, GUARD, '34-guard-deny-note', 'guard denied');
    },
    // ---- hold (approved first, then picked up by the scheduled pull)
    'nocu08-35-hold-approved': async (ctx: StepCtx) => {
      await snowChangeShot(ctx, HOLD, '35-hold-change-approved', 'Scheduled', 300_000, true);
    },
    'nocu08-36-hold-pull-run': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await shotPullRun(soar, '36-hold-pull-run');
    },
    'nocu08-37-hold-decision': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await decide(soar, '37-hold-decision-window', 'Hold for review');
    },
    'nocu08-38-hold-note': async (ctx: StepCtx) => {
      await snowChangeShot(ctx, HOLD, '38-hold-change-note', 'held');
    },
    // ---- Part 1: threat feed (flag a server in ServiceNow, Sync All Threat Feeds)
    // The sync is a plain-start playbook: run it from its designer (Trigger Playbook), as the page says.
    'nocu08-39a-feed-sync-trigger': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.designer.openPlaybookDetail('Sync All Threat Feeds');
      await soar.ui.designer.triggerFromDesigner();
      await soar.ui.executionLog.waitForRunFinished(soar.page, { timeoutMs: 600_000 });
    },
    'nocu08-39-feed-sync-run': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs(soar.page);
      await soar.ui.executionLog.selectRun('Sync All Threat Feeds');
      await soar.ui.executionLog.waitForRunFinished(soar.page, { timeoutMs: 600_000 });
      await soar.shot('39-feed-sync-run', {});
    },
    // ---- reset
    'nocu08-41-feed-sync-output': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs(soar.page);
      await soar.ui.executionLog.selectRun('Sync All Threat Feeds');
      await soar.ui.executionLog.waitForRunFinished(soar.page, { timeoutMs: 600_000 });
      // The step is an H6 title inside the run graph: its click is intercepted by the node frame, so force it.
      await soar.page.locator('.running-playbook-designer-container').getByText('Sync Each Feed', { exact: true }).first().click({ force: true });
      await soar.page.locator('li.uib-tab.output').first().waitFor({ timeout: 30_000 });
      await soar.ui.executionLog.expandAll(soar.page, true);
      await soar.shot('41-feed-sync-output', { waitFor: 'snow-feed-quarantine' });
    },
    'nocu08-40-reset-run': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.modules.openModuleList('alerts');
      const picked = await soar.ui.recordActions.pickExecutePlaybook('NOC Demo - 10 Reset', { from: 'list' });
      if (picked.kind !== 'ran') throw new Error(`expected the reset to run without inputs, got ${picked.kind}`);
      await soar.ui.executionLog.openExecutionLogs(soar.page);
      await soar.ui.executionLog.selectRun('NOC Demo - 10 Reset');
      await soar.ui.executionLog.waitForRunFinished(soar.page, { timeoutMs: 900_000 });
      await soar.shot('40-reset-run-log', {});
    },
  },
});
