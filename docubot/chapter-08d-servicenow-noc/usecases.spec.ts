// Chapter 8d use cases (ServiceNow NOC demo, scheduled pull flow): pictures for the four branches, Part 1 threat feed and
// the reset. Owned by the use-case pictures; the setup pictures (sections 1-5) stay in chapter-08d-servicenow-noc.
//
// Flow: the reset seeds the changes in state New (approval requested). A branch's first step approves its change in
// ServiceNow (noc-snow.ts picks Approve in the change's approval menu). The schedule
// "NOC firewall rule pull (every 5 min)" picks the approved change up: the bridge finds or creates the Asset, runs the change
// window guard, creates the Policy Request linked to the Asset, and the Policy Request Automation waits at the decision
// "Show Policy Created" (Push to Firewall / Hold for review). The result playbook writes back to ServiceNow.
//
// Run each branch with ONLY=<its steps>; its first step approves the change. Reset with "NOC Demo - 10 Reset" first. A pending decision
// from an earlier branch must be answered before the next branch starts (the decision step opens the first pending one).
import { chapter, fortisoarPolicy, pollUntil, type StepCtx } from 'docubot';
import { fortisoar, pyfsrJson, type FortisoarSession } from 'docubot/products/fortisoar';

import { SCENARIO, approveChange, changeNumber, openApprovalMenu, openChange, showsText } from './noc-snow';

// Each branch's change, by its seeded short description: the number changes on every reset.
const SUCCESS = SCENARIO.success;
const REUSE = SCENARIO.reuse;
const GUARD = SCENARIO.guard;
const HOLD = SCENARIO.hold;
const PULL = 'NOC - Firewall rule pull';
const SHOW = 'Show Policy Created';
const ASK = 'Ask the user to pick which object they want';
const EXISTING_ADDRESS = 'IP-198.51.100.0/24';

/** The titles of the box's open prompts, read through pyfsr. */
function openPrompts(): string[] {
  return pyfsrJson(`import json
from pyfsr import FortiSOAR
c = FortiSOAR.from_env()
print(json.dumps([str(x.title) for x in c.manual_input.list(assigned_to="all")]))`, []) as unknown as string[];
}

/**
 * Open the first pending manual input among `texts`, waiting 4 minutes at most. The Tasks panel reads its list once per
 * page load, so a prompt raised later never shows in it: wait for the prompt on the box, then load the page and open it.
 */
async function openFirstTaskRow(soar: FortisoarSession, texts: string[]): Promise<string> {
  await pollUntil(`a prompt titled one of: ${texts.join(' | ')}`, async () => openPrompts().some((t) => texts.includes(t)) || null,
    { timeoutMs: 200_000, intervalMs: 5_000 });
  // Start from the Policy Requests list, where a person would.
  await soar.raw('read the prompt list again', async (page) => { await page.goto(new URL('/dashboard', page.url()).toString(), { waitUntil: 'domcontentloaded' }); });
  await soar.ui.modules.openModuleList('policy_requests');
  // Not openFirstManualInput: it clicks the row right after the tab, while the list is redrawn, and that click opens nothing.
  await soar.ui.tasks.openManualInputTasks();
  return pollUntil(`the prompt window of one of: ${texts.join(' | ')}`, () => soar.raw('click a prompt row once the list has settled', async (page) => {
    for (const text of texts) {
      const row = page.getByText(text).filter({ visible: true }).first();
      if (!(await row.waitFor({ timeout: 4_000 }).then(() => true, () => false))) continue;
      await row.click();
      if (await page.locator('.pendinginput-modal.in').first().waitFor({ timeout: 12_000 }).then(() => true, () => false)) return text;
    }
    return null;
  }), { timeoutMs: 60_000, intervalMs: 1_000 });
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

/** The guide's path: Run now on the schedule (the bridge claims the change, so an overlapping scheduled run adds nothing). */
async function pullNow(soar: FortisoarSession): Promise<void> {
  // By address: openSchedules clicks the menu button first, which closes a menu an earlier step left open.
  await soar.raw('open the Schedules page by address', async (page) => { await page.goto(new URL('/schedules', page.url()).toString(), { waitUntil: 'domcontentloaded' }); });
  await soar.ui.schedules.openSchedules();
  await soar.ui.schedules.filterSchedules('NOC firewall rule pull');
  await soar.ui.schedules.triggerScheduleNow('NOC firewall rule pull (every 5 min)');
}

/** The schedule's run of the pull, shown in the Playbook Logs panel (the latest finished run of the pull). */
async function shotPullRun(soar: FortisoarSession, id: string): Promise<void> {
  await soar.ui.executionLog.openExecutionLogs();
  await soar.ui.executionLog.selectRun(PULL);
  await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 600_000 });
  await soar.shot(id, {});
}

async function shotAsset(ctx: StepCtx, soar: FortisoarSession, id: string, number: string): Promise<void> {
  const p = soar.page;
  await soar.ui.modules.openModuleList('assets');
  await p.getByText('FortiGate-Edge-01', { exact: true }).first().click();
  await p.getByText('Asset Details').first().waitFor({ timeout: 60_000 });
  // The record opens over the Asset list, whose other rows (lab host names) stay in the page the privacy scan reads.
  // Open the record on its own page (not the side panel), so no list is drawn behind it.
  await p.waitForURL(/\/modules\/view-panel\/assets\/[0-9a-f-]{36}/, { timeout: 30_000 });
  await p.goto(p.url().split('?')[0].replace('/modules/view-panel/', '/modules/'), { waitUntil: 'domcontentloaded' });
  await p.getByText('Asset Details').first().waitFor({ timeout: 60_000 });
  // Framing, not a mask: the picture is the Asset's detail header (name, IP, type) and its linked Policy Request under
  // the Policy Requests related tab. The crop stops above the lower Asset Details rows, which carry run-created record ids.
  // The tab is drawn with a count of 0 before the record's relations load; a click then opens an empty grid.
  const tab = p.locator('li.ng-scope', { hasText: /^Policy Requests\s*[1-9]/ }).first();
  await tab.waitFor({ timeout: 60_000 });
  // Clicked before the record has settled, the tab draws the Alerts column set (AI Verdict, Sub-Source) with empty rows.
  // Click it again until the grid shows its own column (Policy Request Type).
  const ownColumn = p.getByText('Policy Request Type').filter({ visible: true }).first();
  await pollUntil('the Policy Requests grid with its own columns', async () => {
    await tab.click();
    return (await ownColumn.waitFor({ timeout: 8_000 }).then(() => true, () => false)) || null;
  }, { timeoutMs: 90_000, intervalMs: 2_000 });
  // The record opens in a side panel with the related grid below the fold, and the grid draws only rows on screen:
  // bring the grid's "<n> Items" bar to the top of the panel so its first rows render.
  await p.getByText(/^\d+ Items$/).filter({ visible: true }).first().evaluate(e => e.scrollIntoView({ block: 'start' }));
  // The related grid lists each request by its request ID (the change number).
  const row = p.getByText(number, { exact: true }).filter({ visible: true }).first();
  await row.waitFor({ timeout: 60_000 });
  // Lab hosts' .local names (other assets, drawn by the app outside the crop) show as a placeholder. The whole name
  // (WIN-EP6.cyops.local) must match: a dot-less pattern keeps only its last label, and the rest of the host stays visible.
  const hosts = await p.evaluate(() => [...new Set((document.body.innerText.match(/\b[A-Za-z0-9][\w.-]*\.local\b/g) ?? []))]);
  // The placeholder is an RFC 2606 name: the privacy scan refuses any .local name, so 'host.example.local' would be refused itself.
  for (const h of hosts) ctx.shownAs(h, 'host.example.com');
  await soar.shot(id, {
    crop: [p.getByText('FortiGate-Edge-01', { exact: true }).first(), tab, row],
    // No padding: the half-cut breadcrumb above the title (the asset's address) would come into the picture.
    cropPadding: 0,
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
  // The portal draws a record once: open it again until the server has the text.
  await pollUntil(`${number} shows ${waitText ?? 'its form'}`, async () => {
    await openChange(page, number);
    return !waitText || (await showsText(page, waitText)) || null;
  }, { timeoutMs: waitMs, intervalMs: 5_000 });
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
  policy: { ...fortisoarPolicy, redact: true, ocrAllow: { ...fortisoarPolicy.ocrAllow, '26-success-change-closed': [/policy_requests\//, /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}-\d{1,5}\b/i], '31-reuse-change-closed': [/policy_requests\//] } },
  steps: {
    // ---- success (approved first, then picked up by the scheduled pull)
    // The change as the reset left it (New, approval requested), with the Approve entry the next step picks.
    'nocu08-20b-success-approve-button': async (ctx: StepCtx) => {
      const page = await ctx.gui('snow');
      const number = await changeNumber(page, SUCCESS);
      await openChange(page, number);
      await openApprovalMenu(page);
      await ctx.shot(page, '20b-success-change-approve-button', { expect: 'Approve' });
    },
    'nocu08-21-success-approved': async (ctx: StepCtx) => {
      await snowChangeShot(ctx, SUCCESS, '21-success-change-approved', 'Scheduled', 300_000, true);
    },
    'nocu08-22-success-pull-run': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await pullNow(soar);
      await shotPullRun(soar, '22-success-pull-run');
    },
    'nocu08-23-success-asset': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await shotAsset(ctx, soar, '23-success-asset', await changeNumber(await ctx.gui('snow'), SUCCESS));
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
      await pullNow(soar);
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
      await pullNow(soar);
      await shotPullRun(soar, '33-guard-pull-run');
    },
    'nocu08-34-guard-note': async (ctx: StepCtx) => {
      await snowChangeShot(ctx, GUARD, '34-guard-deny-note', 'before the firewall rule was applied');
    },
    // ---- hold (approved first, then picked up by the scheduled pull)
    'nocu08-35-hold-approved': async (ctx: StepCtx) => {
      await snowChangeShot(ctx, HOLD, '35-hold-change-approved', 'Scheduled', 300_000, true);
    },
    'nocu08-36-hold-pull-run': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await pullNow(soar);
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
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 600_000 });
    },
    'nocu08-39-feed-sync-run': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun('Sync All Threat Feeds');
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 600_000 });
      await soar.shot('39-feed-sync-run', {});
    },
    // ---- reset
    'nocu08-41-feed-sync-output': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun('Sync All Threat Feeds');
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 600_000 });
      // The step is an H6 title inside the run graph: its click is intercepted by the node frame, so force it.
      await soar.page.locator('.running-playbook-designer-container').getByText('Sync Each Feed', { exact: true }).first().click({ force: true });
      await soar.page.locator('li.uib-tab.output').first().waitFor({ timeout: 30_000 });
      await soar.ui.executionLog.expandAll(true);
      await soar.shot('41-feed-sync-output', { waitFor: 'snow-feed-quarantine' });
    },
    // The reset takes 4 to 5 minutes, close to a step's budget: 40a starts it, 40 takes the picture of the newest run.
    'nocu08-40a-reset-start': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.modules.openModuleList('alerts');
      const picked = await soar.ui.recordActions.pickExecutePlaybook('NOC Demo - 10 Reset', { from: 'list' });
      if (picked.kind !== 'ran') throw new Error(`expected the reset to run without inputs, got ${picked.kind}`);
    },
    'nocu08-40-reset-run': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun('NOC Demo - 10 Reset');
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 240_000 });
      await soar.shot('40-reset-run-log', {});
    },
  },
});
