// Chapter 8c, section 8 - the IOC Auto-Block pictures on box 92.
//
// Pictures (ids are the file names the page embeds):
//   28-ioc-generate-form        Generate IOC Test Alert dialog, Scenario = Random
//   29-ioc-generate-specify     the same dialog with Specify chosen (Attacker IP field)
//   32-ioc-reputation-canvas    the Reputation, Block, Approve playbook canvas
//   26-ioc-alert-timeline       approve run: critical verdict, then SOC admin APPROVED
//   30-ioc-alert-timeline-deny  deny run: critical verdict, then SOC admin DENIED
//
// Content policy: fortisoarPolicy with redaction ON, so the scrub backstop applies to every category. Its ip-address
// refusal is a lab-range check (the lab address ranges): the test range (185.220.100.0/22) and the alert text's
// 10.20.30.x addresses are not refused, so the pictures carry them unmasked. No allow list, no mask.
//
// The alerts the two timeline steps open are test alerts generated on box 92 for this chapter (the Random scenario,
// approved and denied by hand with the reasons below). Their uuids are lab state, so they live in this local spec only.
// Regenerate the two alerts and update the constants when they are gone.
import { chapter, fortisoarPolicy, type StepCtx } from 'docubot';
import { fortisoar, type FortisoarSession } from 'docubot/products/fortisoar';
import { reloadAppRoot } from 'docubot/products/fortisoar';

const APPROVE_ALERT = '40dfb3dc-a693-4642-9edc-5797a617991e';   // approve run, reason "Confirmed Tor exit node ..."
const DENY_ALERT = 'eb3e2b54-7541-436b-975f-360ee886cf6e';      // deny run, reason "Authorised external pentest source; release."
const REPUTATION = 'IOC Auto-Block - Reputation, Block, Approve';
const GENERATE = 'Generate IOC Test Alert';
const ALERT_NAME = 'IOC-POC FortiGate IPS';   // both test alerts' names start with it

/** The Generate dialog, opened from the alerts list's Execute menu, with a Scenario chosen. Left open for the picture. */
async function openGenerateDialog(soar: FortisoarSession, scenario: 'Random' | 'Specify'): Promise<void> {
  await soar.ui.modules.openModuleList('alerts');
  const picked = await soar.ui.recordActions.pickExecutePlaybook(GENERATE, { from: 'list' });
  if (picked.kind !== 'dialog') throw new Error(`${GENERATE} ran without its input dialog: ${picked.notice}`);
  await soar.ui.recordActions.fillExecuteInputs(GENERATE, { scenario });
}

export default chapter('chapter-08c-fortisase-policy', {
  devices: ['soar'],
  policy: { ...fortisoarPolicy, redact: true },
  steps: {
    'nocc08-01-generate-form': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openGenerateDialog(soar, 'Random');
      await soar.shot('28-ioc-generate-form', { waitFor: GENERATE });
      await soar.ui.dialogs.dismissDialog({ via: 'escape' });
    },
    'nocc08-02-generate-specify': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openGenerateDialog(soar, 'Specify');
      await soar.shot('29-ioc-generate-specify', { waitFor: 'Attacker IP' });
      await soar.ui.dialogs.dismissDialog({ via: 'escape' });
    },
    'nocc08-03-reputation-canvas': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.ui.designer.openPlaybookDetail(REPUTATION);
      await soar.shot('32-ioc-reputation-canvas', { waitFor: 'Verdict' });
    },
    'nocc08-04-approve-timeline': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      // The alert's name is the arrival proof (the record takes 11-14 s to settle on this box, sometimes more); the
      // decision is a comment, so it shows only once the comments panel is open.
      await soar.ui.modules.openRecordShowing('alerts', APPROVE_ALERT, ALERT_NAME);
      await soar.ui.recordActions.openCommentsWith('SOC admin APPROVED');
      await soar.shot('26-ioc-alert-timeline', { waitFor: 'SOC admin APPROVED' });
    },
    'nocc08-05-deny-timeline': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      // A same-state move from another detail record leaves the view blank (the FortiSOAR overlay hazard): full page load first.
      await reloadAppRoot(soar.page);
      await soar.ui.modules.openRecordShowing('alerts', DENY_ALERT, ALERT_NAME);
      await soar.ui.recordActions.openCommentsWith('SOC admin DENIED');
      await soar.shot('30-ioc-alert-timeline-deny', { waitFor: 'SOC admin DENIED' });
    },
  },
});
