// NOC demo talk track pictures (box 159): FortiSOAR Policy Requests and playbook runs, the FortiManager demo package,
// and the FortiAgent answer to the presenter prompt in a fresh chat.
//   make chapter T=<this repo> CH=noc-talk ONLY=<step id>
// Read-only in FortiSOAR and FortiManager. The FortiAgent step starts a new chat and sends one read-only prompt.
// Labconfig (gitignored docubot/labconfig.local.yaml): soar (pyfsr instance 159), fmg, fgt.
import { chapter, promptFor, type StepCtx } from 'docubot';
import { FortiagentApp } from 'docubot/agents';
import { fortisoar } from 'docubot/products/fortisoar';
import { fortimanager } from 'docubot/products/fortimanager';

// Presenter prompt (talk track wording 1). Asked in a fresh chat, so no earlier context is carried in.
const PRESENTER_PROMPT =
  "pc-1 can't reach the Payroll app (https://payroll) since today's firewall change went in through FortiSOAR. " +
  "Check the FortiGate traffic logs and the newest change in FortiManager, find why, and propose the fix. " +
  "Don't apply it until I say so.";

export default chapter('noc-talk', {
  devices: ['soar', 'fmg'],
  policy: { scrubSkip: ['date-or-time'] },
  stepTimeoutMs: 15 * 60_000,
  steps: {
    'noc01-01-soar-policy-requests': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.goToModuleList('policy_requests');
      await soar.shot('noc01-01-soar-policy-requests');
    },

    'noc01-02-soar-playbook-runs': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.go('main.workflow.running');
      await soar.shot('noc01-02-soar-playbook-runs');
    },

    'noc01-03-fmg-demo-policy-package': async (ctx: StepCtx) => {
      const fmg = await ctx.open(fortimanager, 'fmg');
      await fmg.selectAdom('root');
      await fmg.go('Policy & Objects', { item: 'Policy Packages', waitFor: 'Install Wizard' });
      const page = await ctx.gui('fmg');
      await page.getByText('demo_snow_policy', { exact: true }).first().click();
      await page.getByText('snow-feed-quarantine-block').first().waitFor({ timeout: 30_000 });
      await fmg.shot('noc01-03-fmg-demo-policy-package');
    },

    'noc01-05-fa-apply-fix': async (ctx: StepCtx) => {
      const app = await FortiagentApp.open({ launch: true, dismissUpdateNotice: true, log: (m: string) => console.log(`[noc-talk] ${m}`) });
      try {
        await app.enterSpace('NOC demo');   // a fresh chat in the NOC demo space
        const first = await app.turn(PRESENTER_PROMPT, { decision: 'decline', timeoutMs: 10 * 60_000 });
        if (first !== 'idle') throw new Error(`proposal turn ended in state "${first}"`);
        const proposal = await app.lastReply();
        if (!/host-172-16-30-20/.test(proposal) || !/172\.16\.30\.20\b/.test(proposal) || !/172\.16\.30\.2\b/.test(proposal))
          throw new Error('proposal does not name the destination object and both subnets');
        // The approval line (Dylan's): the same chat, so the fix is the one just proposed.
        const apply = await app.turn(
          'Yes, apply the fix: repoint host-172-16-30-20 to 172.16.30.2, install the demo package to the FortiGate, and retest pc-1 to https://payroll.',
          { decision: 'approve', timeoutMs: 15 * 60_000 });
        if (apply !== 'idle') throw new Error(`apply turn ended in state "${apply}"`);
        const done = await app.windowText();   // the whole chat: lastReply can read the sidebar once a turn ends
        if (!/172\.16\.30\.2\b/.test(done) || !/install/i.test(done))
          throw new Error('apply reply does not confirm the object fix and the install');
        // Scroll every scrollable pane to its end, so the newest reply (the fix line) is in the picture.
        await app.page.evaluate(() => {
          document.querySelectorAll('*').forEach((el) => {
            const e = el as HTMLElement;
            if (e.scrollHeight > e.clientHeight + 4 && getComputedStyle(e).overflowY !== 'visible') e.scrollTop = e.scrollHeight;
          });
        });
        await app.page.waitForTimeout(1500);
        await ctx.capture.shot(app.page, 'noc01-05-fa-apply-fix', { scrubSkip: ['date-or-time'] });
      } finally {
        // never quit FortiAgent: the window stays open for the next run
      }
    },

    'noc01-04-fa-presenter-answer': async (ctx: StepCtx) => {
      const app = await FortiagentApp.open({ launch: true, dismissUpdateNotice: true, log: (m: string) => console.log(`[noc-talk] ${m}`) });
      try {
        await app.enterSpace('NOC demo');   // opens a new chat in the NOC demo space (its connectors)
        const state = await app.turn(PRESENTER_PROMPT, { decision: 'decline', timeoutMs: 10 * 60_000 });
        if (state !== 'idle') throw new Error(`FortiAgent turn ended in state "${state}"`);
        const reply = await app.lastReply();
        if (!/host-172-16-30-20/.test(reply) || !/172\.16\.30\.2\b/.test(reply) || !/172\.16\.30\.20\b/.test(reply))
          throw new Error('FortiAgent reply does not name the destination object and both subnets');
        const pill = app.page.getByText(/new message/i);
        if (await pill.count()) await pill.first().click();   // show the newest part of the reply
        await app.page.waitForTimeout(1500);
        await ctx.capture.shot(app.page, 'noc01-04-fa-presenter-answer', { scrubSkip: ['date-or-time'] });
      } finally {
        // never quit FortiAgent: the window stays open for the next run
      }
    },
  },
});
