// Chapter 8d, sections 2 and 4: install the solution pack, choose the use cases in the setup wizard, fill in the settings.
//
// Run in order on a box with the pack freshly installed (every playbook off, the settings still placeholders):
//   make chapter T=<repo> CH=chapter-08d-servicenow-noc BOX=92 ONLY=nocd08-42-pack-installed,...
// 45 turns the chosen playbooks on, 46 saves the settings: a retake of either needs no fresh install, 44 does.
import { chapter, fortisoarPolicy, pollUntil, type StepCtx } from 'docubot';
import { fortisoar, pyfsrJson, type FortisoarSession } from 'docubot/products/fortisoar';

const PACK_NAME = 'ServiceNow NOC Change to FortiManager Policy';
const PACK_VERSION = '1.0.14';
const DASHBOARD = 'NOC Control Room';
/** The values this lab uses, by the start of each check's label. */
const SETTINGS: [RegExp, string][] = [
  [/FortiManager connector configuration name/, 'lab-fmg'],
  [/FortiManager policy package/, 'demo_snow_policy'],
  [/FortiGate device name/, 'fgt-mcp'],
  [/ServiceNow standard change template/, 'c3f8a2d6e1b94f07a5d9c2e8b4f1a763'],
];

async function openPcp(soar: FortisoarSession) {
  await soar.ui.dashboards.gotoDashboards();
  await soar.ui.dashboards.selectDashboard(DASHBOARD);
  const pcp = await soar.widget('pcp');
  await pcp.ready({ spinner: '.pcp-rd-spin' });
  if (await pcp.has('gate-resume')) await pcp.click('gate-resume');
  return pcp;
}

export default chapter('chapter-08d-servicenow-noc', {
  devices: ['soar'],
  policy: { ...fortisoarPolicy },
  steps: {
    'nocd08-42-pack-installed': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.contentHub.openManage({ type: 'solutionpack' });
      // The box the pack is built on also holds its draft (version 1.0.0): open the installed one, by its version.
      const tile = await soar.ui.contentHub.searchContentHub(PACK_NAME, { title: new RegExp(`Version:?\\s*${PACK_VERSION.replace(/\./g, '\\.')}`) });
      await tile.click({ timeout: 10_000 });
      await pollUntil('the pack reads installed', async () => ((await soar.ui.contentHub.contentHubItemState()) === 'installed' ? true : null), { timeoutMs: 30_000, intervalMs: 500 });
      await soar.shot('42-pack-installed', { expect: 'ServiceNow NOC' });
    },
    'nocd08-43-role-policy-requests': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.iam.openRole('NOC Policy Request Operator');
      await soar.ui.iam.showRoleModulePermissions('Policy Requests');
      await soar.shot('43-role-policy-requests', { expect: 'Policy Requests' });
      await soar.ui.iam.cancelRoleEdit();
    },
    // The first screen of a fresh install: nothing chosen yet.
    'nocd08-44-control-room': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openPcp(soar);
      await pcp.loc('usecase-toggle-A').waitFor({ state: 'visible', timeout: 30_000 });
      await soar.shot('44-control-room', { expect: 'Policy Requests by status' });
    },
    'nocd08-45-wizard-use-cases': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openPcp(soar);
      if (!(await pcp.has('usecase-toggle-A'))) await pcp.click('step-node-usecases');
      const demo = pcp.loc('usecase-toggle-E');
      await demo.waitFor({ state: 'visible', timeout: 30_000 });
      if (!(await demo.isChecked())) await pcp.click('usecase-toggle-E');
      // The demo kit needs A, B and C, so one switch turns on all four.
      for (const id of ['A', 'B', 'C']) if (!(await pcp.loc(`usecase-toggle-${id}`).isChecked())) throw new Error(`the demo kit did not turn on ${id}`);
      await pcp.loc('usecase-plan').scrollIntoViewIfNeeded();
      await soar.shot('45-wizard-use-cases', { expect: 'Turn these on' });
      if (await pcp.loc('usecase-apply').isEnabled()) {
        await pcp.click('usecase-apply');
        await pcp.loc('usecase-result').waitFor({ state: 'visible', timeout: 120_000 });
      }
    },
    'nocd08-46-wizard-global-variables': async (ctx: StepCtx) => {
      // The last setting goes back to the pack's placeholder, so the wizard stops on it.
      pyfsrJson(`import json
from pyfsr import FortiSOAR
c = FortiSOAR.from_env()
c.wf_tools.set_dynamic_variable("NOC_SNOW_Std_Template_ID", "<sys_id of the Firewall rule request (standard) template>")
print(json.dumps({"ok": True}))`, []);
      const soar = await ctx.open(fortisoar, 'soar');
      const pcp = await openPcp(soar);
      let shot = false;
      for (let i = 0; i < 24 && !shot; i++) {
        const text = (await pcp.has('wizard-step')) ? await pcp.text('wizard-step') : '';
        const hit = SETTINGS.find(([re]) => re.test(text));
        if (hit && (await pcp.has('wizard-global-input'))) {
          await pcp.loc('wizard-global-input').fill(hit[1]);
          await pollUntil('Save is enabled', async () => ((await pcp.loc('wizard-global-save').isEnabled()) ? true : null), { timeoutMs: 20_000, intervalMs: 200 });
          await pcp.click('wizard-global-save');
          await pcp.loc('wizard-step').filter({ hasText: `Set to ${hit[1]}` }).waitFor({ timeout: 30_000 });
          if (hit === SETTINGS[SETTINGS.length - 1]) { await pcp.loc('wizard-step').scrollIntoViewIfNeeded(); await soar.shot('46-wizard-global-variables', { expect: 'Set to' }); shot = true; break; }
        }
        // The step as it reads now: a save changes its text, and that is not yet the next step.
        const before = (await pcp.has('wizard-title')) ? await pcp.text('wizard-title') : '';
        await pcp.click('wizard-next');
        await pollUntil('the wizard moved on', async () => ((await pcp.has('wizard-title')) && (await pcp.text('wizard-title')) !== before ? true : null), { timeoutMs: 20_000, intervalMs: 300 });
      }
      if (!shot) throw new Error('the wizard never reached the ServiceNow template setting');
    },
  },
});
