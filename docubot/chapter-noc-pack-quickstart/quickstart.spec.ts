// ServiceNow NOC Change to FortiManager Policy: quick start pictures (box 92, pack 1.0.4, clean install).
//
// One picture per quick start step, in the guide's order. Reset runs first and teardown runs last, so the box is left ready
// for the next presenter. The pull schedule "NOC firewall rule pull (every 5 min)" stays DISABLED on the box: the spec runs it
// once by hand (trigger now), never on its cron. The scenario change numbers are read from NOC_Demo_Summary after the reset.
//
// Run with make chapter T=<repo> CH=chapter-noc-pack-quickstart ONLY=<ids> BOX=92 (one step at a time when a step fails).
import { chapter, fortisoarPolicy, pollUntil, type StepCtx } from 'docubot';
import { fortisoar, pyfsrJson, type FortisoarSession } from 'docubot/products/fortisoar';

import { approveChange, changeNumber } from './noc-snow';

const PACK_NAME = 'ServiceNow NOC Change to FortiManager Policy';
const ROLE = 'NOC Policy Request Operator';
const HOST_PLAYBOOK = 'NOC Demo - 20 Verify';
const RESET = 'NOC Demo - 10 Reset';
const VERIFY = 'NOC Demo - 20 Verify';
const PULL_SCHEDULE = 'NOC firewall rule pull (every 5 min)';
const PULL_RUN = 'NOC - Firewall rule pull';
const SUCCESS_TITLE = 'NOC demo: user PC to reporting app, new policy';
const ASK = 'Ask the user to pick which object they want';
const SHOW = 'Show Policy Created';
const PUSH = 'Push to Firewall';
const EXISTING_ADDRESS = 'IP-198.51.100.0/24';

/** Run a playbook from its designer (Trigger) and wait for the run to finish; reloads the app so no run panel is left over. */
async function runFromDesigner(soar: FortisoarSession, name: string, timeoutMs: number): Promise<void> {
  await soar.ui.designer.openPlaybookDetail(name);
  await soar.ui.designer.triggerFromDesigner();
  await soar.ui.executionLog.waitForRunFinished({ timeoutMs });
  await soar.page.reload({ waitUntil: 'domcontentloaded' });
  await soar.page.waitForTimeout(8000);
}

/** The value of one global variable as the flyout shows it (the editor is closed again, nothing is saved). */
async function globalValue(soar: FortisoarSession, name: string): Promise<string> {
  await soar.ui.designer.openPlaybookDetail(HOST_PLAYBOOK);
  await soar.ui.designer.openGlobalVariables();
  await soar.ui.designer.searchGlobalVariables(name);
  const value = await soar.ui.designer.openGlobalVariableEditor(name);
  await soar.ui.designer.cancelGlobalVariableEdit();
  return value;
}

/**
 * Switch the pull schedule on or off through pyfsr (arrange only: the picture shows the grid, the state is set here).
 * The schedule stays disabled between steps; 05b turns it on for one run and off again right after the click.
 */
function setPullSchedule(enabled: boolean): void {
  const script = `import json, sys
from pyfsr import FortiSOAR
c = FortiSOAR.from_env()
t = c.schedules.${enabled ? 'enable' : 'disable'}(sys.argv[1])
print(json.dumps({"name": sys.argv[1], "enabled": bool(getattr(t, "enabled", False))}))`;
  const out = pyfsrJson(script, [PULL_SCHEDULE]) as { enabled?: boolean };
  if (out.enabled !== enabled) throw new Error(`the pull schedule did not switch to ${enabled ? 'enabled' : 'disabled'}: ${JSON.stringify(out)}`);
}

/** The success scenario change number, read from NOC_Demo_Summary (never hard-coded). */
async function successNumber(soar: FortisoarSession): Promise<string> {
  const summary = await globalValue(soar, 'NOC_Demo_Summary');
  const m = summary.match(/success=(CHG\d{7})/);
  if (!m) throw new Error(`NOC_Demo_Summary has no success=CHG number: ${summary.slice(0, 200)}`);
  return m[1];
}

/** Shot of a change in the mock ServiceNow (its number as the claim). */
async function snowShot(ctx: StepCtx, number: string, id: string, waitText?: string): Promise<void> {
  const page = await ctx.gui('snow');
  await page.goto(new URL('/change_request_list.do', page.url()).toString(), { waitUntil: 'domcontentloaded' });
  await page.getByRole('link', { name: number, exact: true }).first().click();
  await page.getByText(`Change Request ${number}`).first().waitFor({ timeout: 30_000 });
  if (waitText) await page.getByText(waitText, { exact: false }).first().waitFor({ timeout: 300_000 });
  await ctx.shot(page, id, { expect: number });
}

/** The pending decision (Show Policy Created), opened from the Tasks panel. `choice` clicks that button after the shot. */
async function decide(soar: FortisoarSession, id: string | null, choice?: string): Promise<void> {
  const which = await soar.ui.tasks.openFirstManualInput([ASK, SHOW], { timeoutMs: 120_000 }).catch((e: unknown) => {
    throw new Error(`no pending decision (${ASK} or ${SHOW}) after the pull run: ${e instanceof Error ? e.message.split('\n')[0] : String(e)}`);
  });
  if (which === ASK) {
    await soar.page.locator('#pendingDecisionForm-address').selectOption({ label: EXISTING_ADDRESS });
    await soar.page.locator('#submit-pending-decision-btn-0').click();
    await soar.page.locator('.pendinginput-modal.in').first().waitFor({ state: 'detached', timeout: 60_000 }).catch(() => undefined);
    return decide(soar, id, choice);
  }
  const modal = soar.page.locator('.pendinginput-modal.in').first();
  await modal.getByRole('button', { name: PUSH, exact: true }).waitFor({ timeout: 30_000 });
  if (id) await soar.shot(id, { expect: PUSH });
  if (choice) {
    await modal.getByRole('button', { name: choice, exact: true }).click();
    await modal.waitFor({ state: 'detached', timeout: 60_000 });
  }
}

export default chapter('chapter-noc-pack-quickstart', {
  devices: ['soar', 'snow'],
  policy: { ...fortisoarPolicy },
  steps: {
    'nocq01-00-reset': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await runFromDesigner(soar, RESET, 900_000);
      const summary = await globalValue(soar, 'NOC_Demo_Summary');
      if (!/RESET READY/.test(summary)) throw new Error(`reset did not leave RESET READY: ${summary.slice(0, 200)}`);
    },
    'nocq01-01-pack-installed': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.contentHub.openManage({ type: 'solutionpack' });
      await soar.ui.contentHub.searchContentHub(PACK_NAME);
      await soar.ui.contentHub.openContentHubItem(PACK_NAME, { type: 'solutionpack' });
      await pollUntil('the pack reads installed', async () => ((await soar.ui.contentHub.contentHubItemState()) === 'installed' ? true : null), { timeoutMs: 30_000, intervalMs: 500 });
      await soar.shot('01-pack-installed', { expect: 'Delete Template' });
    },
    'nocq01-02-role-policy-requests': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.iam.openRole(ROLE);
      await soar.ui.iam.showRoleModulePermissions('Policy Requests');
      await soar.shot('02-role-policy-requests', { expect: 'Policy Requests' });
      await soar.ui.iam.cancelRoleEdit();
    },
    'nocq01-03-globals-list': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.designer.openPlaybookDetail(HOST_PLAYBOOK);
      await soar.ui.designer.openGlobalVariables();
      await soar.ui.designer.searchGlobalVariables('NOC_FMG');
      await soar.shot('03-globals-list', { expect: 'NOC_FMG_Manager' });
    },
    'nocq01-03a-global-fmg-manager': async (ctx: StepCtx) => shotGlobal(ctx, 'NOC_FMG_Manager', '03a-global-fmg-manager'),
    'nocq01-03b-global-fmg-adom': async (ctx: StepCtx) => shotGlobal(ctx, 'NOC_FMG_ADOM', '03b-global-fmg-adom'),
    'nocq01-03c-global-fmg-package': async (ctx: StepCtx) => shotGlobal(ctx, 'NOC_FMG_Package', '03c-global-fmg-package'),
    'nocq01-03d-global-fmg-device': async (ctx: StepCtx) => shotGlobal(ctx, 'NOC_FMG_Device', '03d-global-fmg-device'),
    'nocq01-03e-global-snow-template': async (ctx: StepCtx) => shotGlobal(ctx, 'NOC_SNOW_Std_Template_ID', '03e-global-snow-template'),
    'nocq01-04-verify': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await runFromDesigner(soar, VERIFY, 600_000);
      const status = await globalValue(soar, 'NOC_Demo_Status');
      if (!/^READY/.test(status)) throw new Error(`NOC_Demo_Status is not READY: ${status.slice(0, 200)}`);
      await soar.ui.designer.openPlaybookDetail(HOST_PLAYBOOK);
      await soar.ui.designer.openGlobalVariables();
      await soar.ui.designer.searchGlobalVariables('NOC_Demo_Status');
      await soar.ui.designer.openGlobalVariableEditor('NOC_Demo_Status');
      await soar.shot('04-verify-ready', { expect: 'READY' });
      await soar.ui.designer.cancelGlobalVariableEdit();
    },
    'nocq01-05a-change-approved': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const number = await successNumber(soar);
      const snow = await ctx.gui('snow');
      const found = await changeNumber(snow, SUCCESS_TITLE);
      if (found !== number) throw new Error(`the mock ServiceNow lists ${found} for the success change, the reset summary says ${number}`);
      await approveChange(ctx, snow, number);
      await snowShot(ctx, number, '05a-change-approved', 'Scheduled');
    },
    'nocq01-05b-pull-run': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      setPullSchedule(true); // arrange: the Run now button is disabled while the schedule is off
      try {
        await soar.ui.schedules.openSchedules();
        await soar.ui.schedules.filterSchedules('NOC firewall rule pull');
        await soar.ui.schedules.triggerScheduleNow(PULL_SCHEDULE);
      } finally {
        setPullSchedule(false); // back to disabled so no second cron pull races this run
      }
      await soar.ui.executionLog.openExecutionLogs();
      await soar.ui.executionLog.selectRun(PULL_RUN);
      await soar.ui.executionLog.waitForRunFinished({ timeoutMs: 600_000 });
      await soar.shot('05b-pull-run', { expect: PULL_RUN });
    },
    'nocq01-05c-policy-requests': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const number = await successNumber(soar);
      await soar.ui.modules.openModuleList('policy_requests');
      // 05b waited for the pull run to finish, so the request is there or the pull did not claim the change: fail fast.
      await soar.page.getByText(number, { exact: true }).filter({ visible: true }).first().waitFor({ timeout: 120_000 }).catch(() => {
        throw new Error(`no Policy Request shows ${number} 120 s after the pull run 05b waited for finished: the pull did not claim the change`);
      });
      await soar.shot('05c-policy-requests', { expect: number });
    },
    'nocq01-06a-push-decision': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await decide(soar, '06a-push-to-firewall');
    },
    'nocq01-06b-change-closed': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await decide(soar, null, PUSH);
      const number = await successNumber(soar);
      await snowShot(ctx, number, '06b-change-closed', 'Closed');
    },
    'nocq01-99-teardown': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await runFromDesigner(soar, RESET, 900_000);
    },
  },
});

/** One global variable's editor, shot with its name as the claim; closed without saving. */
async function shotGlobal(ctx: StepCtx, name: string, id: string): Promise<void> {
  const soar = await ctx.open(fortisoar, 'soar');
  await soar.ui.designer.openPlaybookDetail(HOST_PLAYBOOK);
  await soar.ui.designer.openGlobalVariables();
  await soar.ui.designer.searchGlobalVariables(name);
  await soar.ui.designer.openGlobalVariableEditor(name);
  await soar.shot(id, { expect: name });
  await soar.ui.designer.cancelGlobalVariableEdit();
}

