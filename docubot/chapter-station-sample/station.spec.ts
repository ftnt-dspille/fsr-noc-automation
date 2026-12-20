// Space Station sample pack: the setup wizard and every tab of the Playbook Control Panel, for review.
//
// Box 92 with the Station Ops and Station Crew Desk collections and the "Station Control Room" dashboard. Each step
// opens the dashboard itself, so ONLY=<id> runs alone.
//
// make chapter T=<repo> CH=chapter-station-sample BOX=92 [ONLY=<ids>]
import { chapter, fortisoarPolicy, type StepCtx } from 'docubot';
import { fortisoar, type FortisoarSession } from 'docubot/products/fortisoar';

const DASHBOARD = 'Station Control Room';

async function open(soar: FortisoarSession) {
  await soar.ui.dashboards.gotoDashboards();
  await soar.ui.dashboards.selectDashboard(DASHBOARD);
  const pcp = await soar.widget('pcp');
  await pcp.ready({ spinner: '.pcp-rd-spin' });
  return pcp;
}

/** Past the setup gate (the checks are not all ticked on a demo box). */
async function openTabs(soar: FortisoarSession) {
  const pcp = await open(soar);
  if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
  await pcp.loc('tab-overview').waitFor({ state: 'visible', timeout: 30_000 });
  return pcp;
}

export default chapter('chapter-station-sample', {
  devices: ['soar'],
  policy: { ...fortisoarPolicy },
  steps: {
    'stn01-01-choose': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await open(soar);
      if (await pcp.has('gate-resume')) await pcp.click('gate-resume');
      if (!(await pcp.has('usecase-toggle-A'))) await pcp.click('step-node-usecases');
      await pcp.loc('usecase-toggle-A').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('01-choose', { expect: 'What do you want to set up?' });
    },
    'stn01-01b-turn-on': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await open(soar);
      if (await pcp.has('gate-resume')) await pcp.click('gate-resume');
      if (!(await pcp.has('usecase-toggle-A'))) await pcp.click('step-node-usecases');
      await pcp.loc('usecase-toggle-A').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('01b-plan', { expect: 'Will turn' });
      await pcp.click('usecase-apply');
      await pcp.loc('usecase-result').waitFor({ state: 'visible', timeout: 120_000 });
      await soar.shot('01c-turned-on', { expect: (await pcp.text('usecase-result')).split(' ').slice(0, 2).join(' ') });
    },
    'stn01-02-checks': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await open(soar);
      if (await pcp.has('gate-resume')) await pcp.click('gate-resume');
      for (let i = 1; i <= 4; i += 1) {
        if (!(await pcp.has(`step-node-${i}`))) break;
        await pcp.loc(`step-node-${i}`).evaluate((el: HTMLElement) => el.click());
        await pcp.loc(`step-${i}`).waitFor({ state: 'visible', timeout: 30_000 });
        await soar.shot(`02-check-${i}`);
      }
    },
    'stn01-03-summary': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await open(soar);
      if (await pcp.has('gate-resume')) await pcp.click('gate-resume');
      await pcp.click('step-node-summary');
      await pcp.loc('summary-title').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('03-summary', { expect: 'Summary' });
    },
    'stn01-04-overview': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openTabs(soar);
      await pcp.click('tab-overview');
      await pcp.loc('dash-kpis').waitFor({ state: 'visible', timeout: 60_000 });
      await soar.shot('04-overview', { expect: 'Station Ops + Station Crew Desk' });
      await pcp.loc('dash-heatmap').scrollIntoViewIfNeeded();
      await soar.shot('04b-overview-lower', { expect: 'Playbook activity' });
    },
    'stn01-05-actions': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openTabs(soar);
      await pcp.click('tab-actions');
      await pcp.loc('panel-actions').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('05-actions', { expect: 'Raise a fault alert' });
    },
    'stn01-06-runs': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openTabs(soar);
      await pcp.click('tab-runs');
      await pcp.loc('panel-runs').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('06-runs', { expect: 'Self-test' });
    },
    'stn01-07-records': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openTabs(soar);
      await pcp.click('tab-records');
      await pcp.loc('panel-records').waitFor({ state: 'visible', timeout: 30_000 });
      await pcp.loc('records-table').locator('tbody tr').first().waitFor({ state: 'visible', timeout: 60_000 });
      await soar.shot('07-records', { expect: 'Station' });
    },
    'stn01-08-inputs': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openTabs(soar);
      await pcp.click('tab-inputs');
      await pcp.loc('panel-inputs').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('08-inputs', { expect: 'Approve spacewalk' });
    },
    'stn01-08b-inputs-conditional': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openTabs(soar);
      await pcp.click('tab-inputs');
      await pcp.loc('panel-inputs').waitFor({ state: 'visible', timeout: 30_000 });
      const level = pcp.loc('panel-inputs').locator('[data-testid^="pcp-input-field-"][data-testid$="-level"]').first();
      await level.waitFor({ state: 'visible', timeout: 30_000 });
      await level.scrollIntoViewIfNeeded();
      await soar.shot('08b-inputs-select-closed', { expect: 'Ration oxygen' });
    },
    'stn01-09-history': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openTabs(soar);
      await pcp.click('tab-history');
      await pcp.loc('panel-history').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('09-history');
    },
  },
});
