// NOC pack setup wizard: choose the use cases, turn exactly those on, read the box back.
//
// Box 92 with pack 1.0.7 installed (playbooks inactive, schedule off) and the Playbook Control Panel on the "NOC Pack
// Setup" dashboard. Every step sets the choice it needs through the wizard's own switches, so ONLY=<id> runs alone. After
// each activation the playbook and schedule state is read back through pyfsr, independent of the widget.
//
// make chapter T=<repo> CH=chapter-noc-wizard BOX=92 [ONLY=<ids>]
import { chapter, fortisoarPolicy, type StepCtx } from 'docubot';
import { fortisoar, pyfsrJson, type FortisoarSession } from 'docubot/products/fortisoar';

const DASHBOARD = 'NOC Pack Setup';
// The per-tab pictures use the dashboard whose collection has runs, records, pending inputs and a settings history.
const IOC_DASHBOARD = 'IOC Auto-Block Control';
const SCHEDULE = 'NOC firewall rule pull (every 5 min)';
const COLLECTIONS = ['00 - Policy Request Automation', 'NOC Firewall Rule Change', 'ServiceNow Asset Threat Feeds', 'ServiceNow NOC Use Cases', 'NOC Demo - Setup and Reset'];

interface BoxState { active: Record<string, number>; total: Record<string, number>; schedule: boolean; guard: boolean }

/** Active playbooks per collection, the window-guard playbook and the pull schedule, read through pyfsr. */
function readBox(): BoxState {
  const script = `import json, sys
from pyfsr import FortiSOAR
c = FortiSOAR.from_env()
names = json.loads(sys.argv[1]); sched = sys.argv[2]
active, total, guard = {}, {}, False
for col in c.workflow_collections.list(relationships=True):
    if col.name in names:
        wf = col.workflows or []
        g = (lambda w, k: w.get(k) if isinstance(w, dict) else getattr(w, k, None))
        total[col.name] = len(wf)
        active[col.name] = sum(1 for w in wf if g(w, "isActive"))
        if col.name == "ServiceNow NOC Use Cases":
            guard = any(g(w, "name") == "NOC - Change window guard" and g(w, "isActive") for w in wf)
on = [t for t in c.schedules.list() if t.name == sched]
print(json.dumps({"active": active, "total": total, "schedule": bool(on and on[0].enabled), "guard": guard}))`;
  return pyfsrJson(script, [JSON.stringify(COLLECTIONS), SCHEDULE]) as unknown as BoxState;
}

/** Arrange: put the box in a given state through pyfsr (collections whose playbooks are all on, the guard, the schedule). */
function arrangeBox(want: { collections: string[]; schedule: boolean; guard: boolean }): void {
  const script = `import json, sys
from pyfsr import FortiSOAR
c = FortiSOAR.from_env()
names = json.loads(sys.argv[1]); want = json.loads(sys.argv[2]); sched = sys.argv[3]
g = (lambda w, k: w.get(k) if isinstance(w, dict) else getattr(w, k, None))
for col in c.workflow_collections.list(relationships=True):
    if col.name not in names:
        continue
    for w in col.workflows or []:
        on = col.name in want["collections"] or (want["guard"] and g(w, "name") == "NOC - Change window guard")
        if bool(g(w, "isActive")) != on:
            c.playbooks.update(g(w, "uuid"), isActive=on)
c.schedules.set_enabled(sched, bool(want["schedule"]))
print(json.dumps({"ok": True}))`;
  pyfsrJson(script, [JSON.stringify(COLLECTIONS), JSON.stringify(want), SCHEDULE]);
}

function expectState(label: string, got: BoxState, want: { collections: string[]; schedule: boolean; guard: boolean }): void {
  for (const name of COLLECTIONS) {
    const on = got.active[name] ?? 0;
    const all = got.total[name] ?? 0;
    const expectedOn = want.collections.includes(name);
    // The window guard lives in ServiceNow NOC Use Cases: one playbook of three is on when only B is chosen.
    const okCount = name === 'ServiceNow NOC Use Cases' ? (expectedOn ? on === all : on === (want.guard ? 1 : 0)) : (expectedOn ? on === all : on === 0);
    if (!okCount) throw new Error(`${label}: ${name} has ${on} of ${all} playbooks on; expected ${expectedOn ? 'all' : name === 'ServiceNow NOC Use Cases' && want.guard ? 'only the guard' : 'none'}`);
  }
  if (got.schedule !== want.schedule) throw new Error(`${label}: the pull schedule is ${got.schedule ? 'on' : 'off'}; expected ${want.schedule ? 'on' : 'off'}`);
  if (got.guard !== want.guard && !want.collections.includes('ServiceNow NOC Use Cases')) throw new Error(`${label}: window guard is ${got.guard ? 'on' : 'off'}; expected ${want.guard ? 'on' : 'off'}`);
}

/** Open the setup dashboard and wait for the wizard's first screen. */
async function openWizard(soar: FortisoarSession) {
  await soar.ui.dashboards.gotoDashboards();
  await soar.ui.dashboards.selectDashboard(DASHBOARD);
  const pcp = await soar.widget('pcp');
  await pcp.ready({ spinner: '.pcp-rd-spin' });
  // A skipped setup leaves the tabs showing: Open setup brings the wizard back.
  if (await pcp.has('gate-resume')) await pcp.click('gate-resume');
  // A saved choice re-opens the wizard on the first step that is not ready: the stepper's first node goes back to the choice.
  if (!(await pcp.has('usecase-toggle-A'))) await pcp.click('step-node-usecases');
  await pcp.loc('usecase-toggle-A').waitFor({ state: 'visible', timeout: 30_000 });
  return pcp;
}

/** Bring the use-case switches to exactly `want` by clicking the ones that differ. */
async function choose(pcp: Awaited<ReturnType<typeof openWizard>>, want: string[]): Promise<void> {
  for (const id of ['A', 'B', 'C', 'D', 'E']) {
    const box = pcp.loc(`usecase-toggle-${id}`);
    const on = await box.isChecked();
    if (on !== want.includes(id)) await pcp.click(`usecase-toggle-${id}`);
  }
}

async function planAndTurnOn(soar: FortisoarSession, pcp: Awaited<ReturnType<typeof openWizard>>, want: string[], shotId: string, planText: RegExp): Promise<void> {
  await choose(pcp, want);
  const plan = await pcp.text('usecase-plan-text');
  if (!planText.test(plan)) throw new Error(`the plan reads "${plan}"; expected ${planText}`);
  await soar.shot(`${shotId}-plan`, { expect: 'Will turn' });
  await pcp.click('usecase-apply');
  await pcp.loc('usecase-result').waitFor({ state: 'visible', timeout: 120_000 });
  await soar.shot(`${shotId}-done`, { expect: (await pcp.text('usecase-result')).split(' ').slice(0, 2).join(' ') });
}

/** Open the dashboard past the setup gate (the checks are not all ticked on a demo box) and return the widget. */
async function openTabs(soar: FortisoarSession) {
  await soar.ui.dashboards.gotoDashboards();
  await soar.ui.dashboards.selectDashboard(DASHBOARD);
  const pcp = await soar.widget('pcp');
  await pcp.ready({ spinner: '.pcp-rd-spin' });
  if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
  await pcp.loc('tab-overview').waitFor({ state: 'visible', timeout: 30_000 });
  return pcp;
}

/** Layout options: the same dashboard, with the widget's header picker set to one tab style and one wizard style. */
async function openWithLook(soar: FortisoarSession, tabs: string, wizard: string, dashboard: string = DASHBOARD) {
  await soar.ui.dashboards.gotoDashboards();
  await soar.ui.dashboards.selectDashboard(dashboard);
  const pcp = await soar.widget('pcp');
  await pcp.ready({ spinner: '.pcp-rd-spin' });
  await pcp.click('look-toggle');
  await pcp.loc('look-tabs').selectOption(tabs);
  await pcp.loc('look-wizard').selectOption(wizard);
  const defaults: Record<string, string> = { overview: 'cards', readiness: 'table', settings: 'table', actions: 'list', runs: 'table', records: 'table', inputs: 'cards', history: 'table' };
  for (const [p, v] of Object.entries(defaults)) { if (await pcp.has(`look-${p}`)) await pcp.loc(`look-${p}`).selectOption(v); }
  return pcp;
}

export default chapter('chapter-noc-wizard', {
  devices: ['soar'],
  policy: { ...fortisoarPolicy },
  steps: {
    'nocw01-01-choose': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWizard(soar);
      await soar.shot('01-choose', { expect: 'What do you want to set up?' });
      await choose(pcp, ['A']);
    },
    'nocw01-02-only-a': async (ctx: StepCtx) => {
      arrangeBox({ collections: [], schedule: false, guard: false });
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWizard(soar);
      await planAndTurnOn(soar, pcp, ['A'], '02-only-a', /22 playbooks/);
      expectState('only A', readBox(), { collections: ['00 - Policy Request Automation'], schedule: false, guard: false });
    },
    'nocw01-03-a-and-b': async (ctx: StepCtx) => {
      arrangeBox({ collections: ['00 - Policy Request Automation'], schedule: false, guard: false });
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWizard(soar);
      await planAndTurnOn(soar, pcp, ['A', 'B'], '03-a-and-b', /5 playbooks and 1 schedule/);
      expectState('A and B', readBox(), { collections: ['00 - Policy Request Automation', 'NOC Firewall Rule Change'], schedule: true, guard: true });
    },
    'nocw01-04-b-off': async (ctx: StepCtx) => {
      arrangeBox({ collections: ['00 - Policy Request Automation', 'NOC Firewall Rule Change'], schedule: true, guard: true });
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWizard(soar);
      await planAndTurnOn(soar, pcp, ['A'], '04-b-off', /off|5 playbooks/i);
      expectState('B off again', readBox(), { collections: ['00 - Policy Request Automation'], schedule: false, guard: false });
    },
    'nocw01-05-a-and-c': async (ctx: StepCtx) => {
      arrangeBox({ collections: ['00 - Policy Request Automation'], schedule: false, guard: false });
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWizard(soar);
      await planAndTurnOn(soar, pcp, ['A', 'C'], '05-a-and-c', /4 playbooks/);
      expectState('A and C', readBox(), { collections: ['00 - Policy Request Automation', 'ServiceNow Asset Threat Feeds'], schedule: false, guard: false });
    },
    'nocw01-06-overview': async (ctx: StepCtx) => {
      arrangeBox({ collections: ['00 - Policy Request Automation'], schedule: false, guard: false });
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openTabs(soar);
      await pcp.click('tab-overview');
      await pcp.loc('metric-num-A-0').waitFor({ state: 'visible', timeout: 30_000 });
      await pcp.loc('metric-num-A-0').filter({ hasNotText: '...' }).waitFor({ timeout: 30_000 });
      await soar.shot('06-overview', { expect: 'Policy Requests' });
    },
    'nocw01-06b-dashboard': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openTabs(soar);
      await pcp.click('tab-overview');
      await pcp.loc('dash-kpis').waitFor({ state: 'visible', timeout: 60_000 });
      await pcp.loc('dash-heatmap').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('06b-dashboard', { expect: 'Run outcomes by day' });
      await pcp.loc('dash-heatmap').scrollIntoViewIfNeeded();
      await soar.shot('06c-dashboard-lower', { expect: 'Playbook activity' });
    },
    'nocw01-06c-dashboard-links': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openTabs(soar);
      await pcp.click('tab-overview');
      await pcp.loc('kpi-link-failed').waitFor({ state: 'visible', timeout: 60_000 });
      await pcp.click('kpi-link-failed');
      await pcp.loc('panel-runs').waitFor({ state: 'visible', timeout: 30_000 });
      if ((await pcp.loc('runs-status').inputValue()) !== 'failed') throw new Error('Failed tile did not filter Runs to failed');
      await soar.shot('06d-dashboard-link-failed', { expect: 'failed' });
    },
    'nocw01-06e-dashboard-schedules': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.dashboards.gotoDashboards();
      await soar.ui.dashboards.selectDashboard(IOC_DASHBOARD);
      const pcp = await soar.widget('pcp');
      await pcp.ready({ spinner: '.pcp-rd-spin' });
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-overview');
      await pcp.loc('dash-schedules').waitFor({ state: 'visible', timeout: 60_000 });
      await pcp.loc('sched-0').waitFor({ state: 'visible', timeout: 30_000 });
      await pcp.loc('dash-schedules').scrollIntoViewIfNeeded();
      await soar.shot('06e-dashboard-schedules', { expect: 'Schedules' });
    },
    'nocw01-06f-two-collections': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.dashboards.gotoDashboards();
      await soar.ui.dashboards.selectDashboard('PCP Two Collections');
      const pcp = await soar.widget('pcp');
      await pcp.ready({ spinner: '.pcp-rd-spin' });
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-overview');
      await pcp.loc('dash-heatmap').waitFor({ state: 'visible', timeout: 60_000 });
      await soar.shot('06f-two-collections-overview', { expect: 'IOC Auto-Block + NOC Pack Setup' });
      await pcp.loc('dash-heatmap').scrollIntoViewIfNeeded();
      await pcp.loc('heat-0').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('06i-two-collections-heatmap', { expect: 'Playbook activity' });
      await pcp.click('tab-actions');
      await pcp.loc('panel-actions').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('06g-two-collections-actions', { expect: 'IOC Auto-Block + NOC Pack Setup' });
    },
    'nocw01-06h-two-collections-settings': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.dashboards.gotoDashboards();
      await soar.ui.dashboards.selectDashboard('PCP Two Collections');
      const pcp = await soar.widget('pcp');
      await pcp.ready({ spinner: '.pcp-rd-spin' });
      await soar.ui.dashboards.enterEditMode();
      await soar.ui.dashboards.openWidgetEditDialog('PCP Two Collections');
      await pcp.loc('cfg-collection', { within: 'dialog' }).waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('06h-two-collections-settings', { expect: 'Playbook collection' });
      await pcp.loc('cfg-close', { within: 'dialog' }).evaluate((el: HTMLElement) => el.click());
      await pcp.loc('cfg-collection', { within: 'dialog' }).waitFor({ state: 'detached', timeout: 15_000 });
      await soar.ui.dashboards.discardDashboardEdits('PCP Two Collections');
    },
    'nocw01-07-actions-follow': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openTabs(soar);
      await pcp.click('tab-actions');
      await pcp.loc('panel-actions').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('07-actions-follow', { expect: 'Create policy from Request' });
    },
    'nocw01-08-overview-demo': async (ctx: StepCtx) => {
      arrangeBox({ collections: ['00 - Policy Request Automation'], schedule: false, guard: false });
      const soar = await ctx.open(fortisoar, 'soar');
      const wiz = await openWizard(soar);
      await planAndTurnOn(soar, wiz, ['A', 'E'], '08-demo-on', /12 playbooks/);
      const pcp = await openTabs(soar);
      await pcp.click('tab-overview');
      await pcp.loc('overview-run-0').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('08-overview-demo', { expect: 'Reset' });
    },
    'nocw01-09-control-room': async (ctx: StepCtx) => {
      arrangeBox({ collections: ['00 - Policy Request Automation'], schedule: false, guard: false });
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.dashboards.gotoDashboards();
      await soar.ui.dashboards.selectDashboard('NOC Control Room');
      const pcp = await soar.widget('pcp');
      await pcp.ready({ spinner: '.pcp-rd-spin' });
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-overview');
      await pcp.loc('metric-num-A-0').filter({ hasNotText: '...' }).waitFor({ timeout: 30_000 });
      await soar.shot('09-control-room', { expect: 'Policy Requests by status' });
    },
    'nocw02-01-tabs-pills': async (ctx: StepCtx) => {
      arrangeBox({ collections: ['00 - Policy Request Automation'], schedule: false, guard: false });
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'top');
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-overview');
      await pcp.loc('metric-num-A-0').filter({ hasNotText: '...' }).waitFor({ timeout: 30_000 });
      await soar.shot('tabs-pills', { expect: 'Policy Requests' });
    },
    'nocw02-02-tabs-underline': async (ctx: StepCtx) => {
      arrangeBox({ collections: ['00 - Policy Request Automation'], schedule: false, guard: false });
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'underline', 'top');
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-overview');
      await pcp.loc('metric-num-A-0').filter({ hasNotText: '...' }).waitFor({ timeout: 30_000 });
      await soar.shot('tabs-underline', { expect: 'Policy Requests' });
    },
    'nocw02-03-tabs-rail': async (ctx: StepCtx) => {
      arrangeBox({ collections: ['00 - Policy Request Automation'], schedule: false, guard: false });
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'rail', 'top');
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-overview');
      await pcp.loc('metric-num-A-0').filter({ hasNotText: '...' }).waitFor({ timeout: 30_000 });
      await soar.shot('tabs-rail', { expect: 'Policy Requests' });
    },
    'nocw02-04-wizard-top': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'top');
      if (await pcp.has('gate-resume')) await pcp.click('gate-resume');
      await pcp.loc('wizard').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('wizard-top', { expect: 'Set up the pack first' });
    },
    'nocw02-05-wizard-side': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'side');
      if (await pcp.has('gate-resume')) await pcp.click('gate-resume');
      await pcp.loc('wizard').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('wizard-side', { expect: 'Set up the pack first' });
    },
    'nocw02-06-wizard-bar': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'bar');
      if (await pcp.has('gate-resume')) await pcp.click('gate-resume');
      await pcp.loc('wizard').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('wizard-bar', { expect: 'Set up the pack first' });
    },
    'nocw02-07-wizard-stages': async (ctx: StepCtx) => {
      // Every wizard style at each of its screens: the check screen it lands on, the use-case choice and the summary.
      const soar = await ctx.open(fortisoar, 'soar');
      for (const style of ['top', 'side', 'bar']) {
        const pcp = await openWithLook(soar, 'pills', style);
        if (await pcp.has('gate-resume')) await pcp.click('gate-resume');
        await pcp.loc('wizard').waitFor({ state: 'visible', timeout: 30_000 });
        await soar.shot(`wizard-${style}-check`, { expect: 'Set up' });
        if (style === 'bar') continue;
        if (await pcp.has('step-node-usecases')) { await pcp.click('step-node-usecases'); await pcp.loc('usecase-toggle-A').waitFor({ state: 'visible', timeout: 30_000 }); await soar.shot(`wizard-${style}-choose`, { expect: 'Use cases' }); }
        if (await pcp.has('step-node-summary')) { await pcp.click('step-node-summary'); await pcp.loc('summary-title').waitFor({ state: 'visible', timeout: 30_000 }); await soar.shot(`wizard-${style}-summary`, { expect: 'Summary' }); }
      }
    },
    'nocw03-01-view-overview': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'top');
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-overview');
      await pcp.loc('metric-num-A-0').filter({ hasNotText: '...' }).waitFor({ timeout: 30_000 });
      await pcp.loc('look-overview').selectOption('cards');
      await soar.shot('view-overview-cards');
      await pcp.loc('look-overview').selectOption('tiles');
      await soar.shot('view-overview-tiles');
      await pcp.loc('look-overview').selectOption('compact');
      await soar.shot('view-overview-compact');
    },
    'nocw03-02-view-readiness': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'top', IOC_DASHBOARD);
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-readiness');
      await pcp.loc('look-readiness').selectOption('table');
      await soar.shot('view-readiness-table');
      await pcp.loc('look-readiness').selectOption('compact');
      await soar.shot('view-readiness-compact');
      await pcp.loc('look-readiness').selectOption('cards');
      await soar.shot('view-readiness-cards');
    },
    'nocw03-03-view-settings': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'top', IOC_DASHBOARD);
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-settings');
      await pcp.loc('look-settings').selectOption('table');
      await soar.shot('view-settings-table');
      await pcp.loc('look-settings').selectOption('compact');
      await soar.shot('view-settings-compact');
      await pcp.loc('look-settings').selectOption('cards');
      await soar.shot('view-settings-cards');
    },
    'nocw03-04-view-actions': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'top', IOC_DASHBOARD);
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-actions');
      await pcp.loc('look-actions').selectOption('list');
      await soar.shot('view-actions-list');
      await pcp.loc('look-actions').selectOption('grid');
      await soar.shot('view-actions-grid');
      await pcp.click('action-more-0');
      await soar.shot('view-actions-grid-open');
      await pcp.click('action-more-0');
      await pcp.loc('look-actions').selectOption('compact');
      await soar.shot('view-actions-compact');
    },
    'nocw03-05-view-runs': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'top', IOC_DASHBOARD);
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-runs');
      await pcp.loc('look-runs').selectOption('table');
      await soar.shot('view-runs-table');
      await pcp.loc('look-runs').selectOption('compact');
      await soar.shot('view-runs-compact');
      await pcp.loc('look-runs').selectOption('cards');
      await soar.shot('view-runs-cards');
    },
    'nocw03-06-view-records': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'top', IOC_DASHBOARD);
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-records');
      await pcp.loc('look-records').selectOption('table');
      await soar.shot('view-records-table');
      await pcp.loc('look-records').selectOption('compact');
      await soar.shot('view-records-compact');
      await pcp.loc('look-records').selectOption('cards');
      await soar.shot('view-records-cards');
    },
    'nocw03-07-view-inputs': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'top', IOC_DASHBOARD);
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-inputs');
      await pcp.loc('look-inputs').selectOption('cards');
      await soar.shot('view-inputs-cards');
      await pcp.loc('look-inputs').selectOption('compact');
      await soar.shot('view-inputs-compact');
    },
    'nocw03-08-view-history': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'top', IOC_DASHBOARD);
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-history');
      await pcp.loc('look-history').selectOption('table');
      await soar.shot('view-history-table');
      await pcp.loc('look-history').selectOption('compact');
      await soar.shot('view-history-compact');
      await pcp.loc('look-history').selectOption('cards');
      await soar.shot('view-history-cards');
    },
    'nocw04-01-global-variables': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'top');
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-readiness');
      await soar.shot('global-variables-empty');
      await pcp.loc('global-input-noc-var-noc_fmg_manager').fill('fmg-lab');
      await pcp.click('global-save-noc-var-noc_fmg_manager');
      await pcp.loc('readiness-detail-noc-var-noc_fmg_manager').filter({ hasText: 'Set to fmg-lab' }).waitFor({ timeout: 30_000 });
      await soar.shot('global-variables-saved');
    },
    'nocw04-02-proven-checks': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      let pcp = await openWithLook(soar, 'pills', 'top');
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-readiness');
      await pcp.loc('readiness-recheck').click();
      await soar.shot('proven-first-load');
      pcp = await openWithLook(soar, 'pills', 'top');
      if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
      await pcp.click('tab-readiness');
      await pcp.loc('proven-count').waitFor({ timeout: 30_000 });
      await soar.shot('proven-second-load');
    },
    'nocw05-01-usecase-details': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWizard(soar);
      await pcp.click('usecase-card-A');
      await pcp.loc('usecase-detail-A').waitFor({ state: 'visible', timeout: 15_000 });
      await soar.shot('usecase-details-open', { expect: 'Playbooks turned on' });
    },
    'nocw05-02-wizard-bar-progress': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWithLook(soar, 'pills', 'bar');
      if (await pcp.has('gate-resume')) await pcp.click('gate-resume');
      await pcp.loc('wizard').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('wizard-bar-progress', { expect: 'Set up the pack first' });
    },
    'nocw01-99-teardown': async (ctx: StepCtx) => {
      arrangeBox({ collections: ['00 - Policy Request Automation', 'ServiceNow Asset Threat Feeds', 'NOC Demo - Setup and Reset'], schedule: false, guard: false });
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openWizard(soar);
      await choose(pcp, ['A']);
      await pcp.click('usecase-apply');
      await pcp.loc('usecase-result').waitFor({ state: 'visible', timeout: 120_000 });
      expectState('teardown', readBox(), { collections: ['00 - Policy Request Automation'], schedule: false, guard: false });
    },
  },
});
