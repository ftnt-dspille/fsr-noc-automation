// Chapter 8d policy workflow pictures (nocw08-): the NOC setup run, the scheduled pull, the policy creation playbooks,
// one live run for an approved change, the install subroutine, and the Policy Request and Asset records.
//
// Order matters: the steps share one box state. Run them in order on a box that was reset (10 Reset); step 12a approves
// the success change in ServiceNow (its short description below). A step that needs an earlier one's state says so.
// Change numbers move on every reset, so the change is found by its short description on the mock change list.
import type { Page } from '@playwright/test';
import { chapter, fortisoarPolicy, type StepCtx } from 'docubot';
import { fortisoar, type FortisoarSession } from 'docubot/products/fortisoar';
import { SCENARIO, approveChange, changeNumber } from './noc-snow';

const SETUP = 'NOC Demo - 00 Setup';
const PULL = 'NOC - Firewall rule pull';
const PULL_SCHEDULE = 'NOC firewall rule pull (every 5 min)';
const BRIDGE = '> NOC firewall rule bridge';
const HANDLE = 'Handle new Policy Requests';
const CALL_CREATE = 'Call Create Policy Playbook';
const CREATE = 'Button: Create policy from Request';
const CREATE_V2 = 'Button: Create policy from Request v2';
const INSTALL = '> fmg install package and gate';
const SHOW = 'Show Policy Created';
const ASK = 'Ask the user to pick which object they want';
const EXISTING_ADDRESS = 'IP-198.51.100.0/24';
const SUCCESS_TITLE = SCENARIO.success;
const ASSET = 'FortiGate-Edge-01';
const ASSET_IP = '192.0.2.10';

/** The success change's number on the mock change list, found by its short description. */
async function successChangeNumber(page: Page): Promise<string> {
  return changeNumber(page, SUCCESS_TITLE);
}

/** Open the Executed Playbook Logs panel on the Handle run, then drill into the Create policy child run. */
// The Handle run is awaiting its decision, so it is not waited on: its graph is read where it stands.
async function openPolicyRun(soar: FortisoarSession): Promise<void> {
  await soar.ui.executionLog.openExecutionLogs();
  await soar.ui.executionLog.selectRun(HANDLE);
  await soar.ui.executionLog.openChildRun(CALL_CREATE, CREATE);
}

/** Answer "Ask the user to pick which object they want" with the existing address, when that prompt is up. */
async function answerAddressPrompt(soar: FortisoarSession, timeoutMs = 120_000): Promise<boolean> {
  const asked = await soar.ui.tasks.openFirstManualInput([ASK], { timeoutMs }).then(() => true, () => false);
  if (!asked) return false;
  const modal = soar.ui.tasks.pendingInputModal();
  await modal.locator('#pendingDecisionForm-address').selectOption({ label: EXISTING_ADDRESS });
  await modal.locator('#submit-pending-decision-btn-0').click();
  await modal.waitFor({ state: 'detached', timeout: 60_000 }).catch(() => undefined);
  return true;
}

async function stepOutput(soar: FortisoarSession, step: string, id: string): Promise<void> {
  await soar.ui.executionLog.openExecutionLogStep(step);
  await soar.ui.executionLog.stepTab('OUTPUT');
  await soar.shot(id, {});
}

async function designer(ctx: StepCtx, name: string, id: string): Promise<void> {
  const soar = await ctx.open(fortisoar, 'soar');
  await soar.ui.designer.openPlaybookDetail(name);
  await soar.shot(id, {});
}

export default chapter('chapter-08d-servicenow-noc', {
  devices: ['soar', 'snow'],
  // 27: the step output's task id is a run UUID, which OCR misreads as a key.
  policy: { ...fortisoarPolicy, redact: true, ocrAllow: { ...fortisoarPolicy.ocrAllow, '27-service-output': [/task id/i] } },
  steps: {
    // ---- 4. Setup run: the trigger, the run graph, and what its key steps created
    'nocw08-01-setup-execute-menu': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.modules.openModuleList('alerts');
      await soar.ui.recordActions.openExecuteMenu(SETUP, { waitFor: SETUP, from: 'list' });
      await soar.shot('01-setup-execute-menu', { waitFor: SETUP });
      await soar.page.keyboard.press('Escape');
    },
    'nocw08-02-setup-triggered': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.modules.openModuleList('alerts');
      const picked = await soar.ui.recordActions.pickExecutePlaybook(SETUP, { from: 'list' });
      if (picked.kind !== 'ran') throw new Error(`expected 00 Setup to run without inputs, got ${picked.kind}`);
      await soar.shot('02-setup-triggered', { waitFor: 'Triggered action' });
    },
    'nocw08-03-setup-run-graph': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun(SETUP);
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 900_000 });
      await soar.shot('03-setup-run-graph', {});
    },
    'nocw08-04-setup-settings': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun(SETUP);
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 900_000 });
      await stepOutput(soar, 'Copy settings', '04-setup-settings-output');
    },
    'nocw08-05-setup-assign-package': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun(SETUP);
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 900_000 });
      await stepOutput(soar, 'Assign package', '05-setup-assign-package-output');
    },
    'nocw08-06-setup-build-status': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun(SETUP);
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 900_000 });
      await stepOutput(soar, 'Build status', '06-setup-build-status-output');
    },
    'nocw08-07-setup-fortigate-check': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun(SETUP);
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 900_000 });
      await stepOutput(soar, 'Check FortiGate', '07-setup-fortigate-check-output');
    },
    'nocw08-08-setup-feed-sync': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun(SETUP);
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 900_000 });
      await stepOutput(soar, 'Sync feed', '08-setup-feed-sync-output');
    },
    'nocw08-09-setup-seed-changes': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun(SETUP);
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 900_000 });
      await stepOutput(soar, 'Seed scenarios', '09-setup-seed-changes-output');
    },
    'nocw08-10-setup-summary': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun(SETUP);
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 900_000 });
      await stepOutput(soar, 'Write summary', '10-setup-summary-output');
    },

    // ---- 2. The pull: its canvas, the bridge, the schedule with Run now, and the run
    'nocw08-11-pull-canvas': async (ctx: StepCtx) => designer(ctx, PULL, '11-pull-canvas'),
    'nocw08-12-bridge-canvas': async (ctx: StepCtx) => designer(ctx, BRIDGE, '12-bridge-canvas'),
    // The change manager approves the success change in ServiceNow: the only start the flow has.
    'nocw08-12a-approve-success': async (ctx: StepCtx) => {
      const snow = await ctx.gui('snow');
      await approveChange(ctx, snow, await successChangeNumber(snow));
    },
    'nocw08-13-schedule-run-now': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.schedules.openSchedules();
      // The page's own name filter leaves only this schedule's row on the grid. The grid's other rows carry long generated
      // names, and the privacy scan reads the whole page, so they must not be drawn when the picture is taken.
      await soar.ui.schedules.filterSchedules('NOC firewall rule pull');
      await soar.shot('13-schedule-run-now', { waitFor: PULL_SCHEDULE });
      await soar.ui.schedules.triggerScheduleNow(PULL_SCHEDULE);
    },
    'nocw08-14-pull-run-graph': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun(PULL);
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 600_000 });
      await soar.shot('14-pull-run-graph', {});
    },

    // ---- D. The Asset, right after the pull and before any reset
    'nocw08-15-asset-after-pull': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.modules.openModuleList('assets');
      await soar.page.getByText(ASSET, { exact: true }).first().click();
      await soar.page.getByText('Asset Details').first().waitFor({ timeout: 60_000 });
      // Reopen the asset on its own detail page: the list behind the side panel holds other assets (a lab Windows
      // host among them) that the privacy scan reads even when the panel covers them.
      const assetId = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/.exec(soar.page.url())?.[0];
      if (!assetId) throw new Error(`nocw08-15: no asset id in ${soar.page.url()}`);
      await soar.ui.modules.openRecordSettled('assets', assetId);
      await soar.ui.modules.selectRelatedTab('Policy Requests');
      // The Policy Requests tab counts the request the pull linked (the tab reads "Policy Requests 1"); wait for a count
      // above zero and the grid's pager before the picture.
      await soar.page.getByText(/^\s*Policy Requests [1-9]\d*\s*$/).first().waitFor({ timeout: 60_000 });
      await soar.page.getByText('Items Per Page').filter({ visible: true }).first().waitFor({ timeout: 60_000 });
      await soar.shot('15-asset-after-pull', { waitFor: ASSET_IP });
    },

    // ---- C. The policy creation workflow: the playbooks on the canvas
    'nocw08-16-handle-canvas': async (ctx: StepCtx) => designer(ctx, HANDLE, '16-handle-canvas'),
    'nocw08-17-create-policy-canvas': async (ctx: StepCtx) => designer(ctx, CREATE, '17-create-policy-canvas'),
    'nocw08-18-create-policy-v2-canvas': async (ctx: StepCtx) => designer(ctx, CREATE_V2, '18-create-policy-v2-canvas'),
    'nocw08-19-sub-address-object': async (ctx: StepCtx) => designer(ctx, '> get or create address object', '19-sub-address-object-canvas'),
    'nocw08-20-sub-address-group': async (ctx: StepCtx) => designer(ctx, '> get or create address group', '20-sub-address-group-canvas'),
    'nocw08-21-sub-service': async (ctx: StepCtx) => designer(ctx, '> get or create service', '21-sub-service-canvas'),
    'nocw08-22-sub-policy': async (ctx: StepCtx) => designer(ctx, '> create adom package policy', '22-sub-policy-canvas'),
    'nocw08-23-sub-placement': async (ctx: StepCtx) => designer(ctx, '> move adom package policy', '23-sub-placement-canvas'),
    'nocw08-24-sub-install-gate': async (ctx: StepCtx) => designer(ctx, INSTALL, '24-sub-install-gate-canvas'),

    // ---- C. The live run for the approved change: its steps, then the decision and the install
    'nocw08-25-policy-run-graph': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      // An address prompt from the pull (the address exists under another name) is answered first. Reading the Manual
      // Input list leaves the Tasks panel open over the page, so it is closed before the run is opened.
      await answerAddressPrompt(soar, 20_000);
      await soar.ui.tasks.closeTasksPanel();
      await openPolicyRun(soar);
      await soar.shot('25-policy-run-graph', { waitFor: CREATE });
    },
    'nocw08-26-source-address-output': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openPolicyRun(soar);
      await stepOutput(soar, 'Get or Create Source addresses', '26-source-address-output');
    },
    'nocw08-27-service-output': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openPolicyRun(soar);
      await stepOutput(soar, 'Get or Create service', '27-service-output');
    },
    'nocw08-28-policy-output': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openPolicyRun(soar);
      await stepOutput(soar, 'Create Policy', '28-policy-output');
    },
    'nocw08-29-placement-output': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openPolicyRun(soar);
      await stepOutput(soar, 'Find Best Spot for Policy', '29-placement-output');
    },
    'nocw08-30-decision-window': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.tasks.openFirstManualInput([SHOW]);
      await soar.shot('30-decision-window', {});
      await soar.ui.tasks.pendingInputModal().getByRole('button', { name: 'Push to Firewall', exact: true }).click();
      await soar.ui.tasks.pendingInputModal().waitFor({ state: 'detached', timeout: 60_000 }).catch(() => undefined);
    },
    'nocw08-31-install-run-graph': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openPolicyRun(soar);
      await soar.ui.executionLog.openChildRun('install package', INSTALL);
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 600_000 });
      await soar.shot('31-install-run-graph', {});
    },
    'nocw08-32-retrieve-device-output': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openPolicyRun(soar);
      await soar.ui.executionLog.openChildRun('install package', INSTALL);
      await stepOutput(soar, 'retrieve device', '32-retrieve-device-output');
    },
    'nocw08-33-install-output': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openPolicyRun(soar);
      await soar.ui.executionLog.openChildRun('install package', INSTALL);
      await stepOutput(soar, 'install package', '33-install-output');
    },
    'nocw08-34-device-check-output': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openPolicyRun(soar);
      await soar.ui.executionLog.openChildRun('install package', INSTALL);
      await stepOutput(soar, 'first device check', '34-device-check-output');
    },

    // ---- C. The Policy Request: its comments and its Assets link; F. the list
    'nocw08-35-request-record': async (ctx: StepCtx) => {
      const snow = await ctx.gui('snow');
      const number = await successChangeNumber(snow);
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.modules.openModuleList('policy_requests');
      await soar.page.getByText(number, { exact: true }).first().click();
      // The record opens with its Comments panel up: the pull's and the automation's comments are listed in it.
      await soar.shot('35-request-comments', { waitFor: 'Created address group' });
      // The Assets tab sits under the record's fields: open it, then bring its grid (the linked firewall row and the
      // pager) into view, so the picture shows the link and not the fields above it.
      await soar.page.locator('li.uib-tab', { hasText: /^\s*Assets\s*$/ }).last().click();
      const pager = soar.page.getByText('Items Per Page').filter({ visible: true }).last();
      await pager.waitFor({ timeout: 60_000 });
      await soar.page.getByText(ASSET_IP, { exact: true }).last().waitFor({ timeout: 60_000 });
      await pager.scrollIntoViewIfNeeded();
      await soar.shot('36-request-assets', { waitFor: ASSET_IP });
    },
    'nocw08-37-request-list': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.modules.openModuleList('policy_requests');
      await soar.shot('37-request-list', {});
    },
  },
});
