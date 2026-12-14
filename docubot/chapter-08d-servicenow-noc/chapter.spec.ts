// Chapter 8d (ServiceNow NOC demo) - setup pictures on box 159 and the mock ServiceNow.
//
// Pictures (file names the page embeds):
//   01-content-hub-manage        Content Hub > Manage, searched for ServiceNow
//   02-servicenow-configurations the ServiceNow connector's Configurations tab
//   03-servicenow-health-check   the configuration's health badge after Health Check
//   05-fmg-configuration-available FortiManager JSON RPC configuration demo-fmg-mypod, health Available
//   06-import-collections-dialog Import dialog for playbook collections
//   04-mock-change-requests      mock ServiceNow change list
//   05-mock-cmdb-cis             mock ServiceNow CMDB CI list
//   10-setup-collection          NOC Demo - Setup and Reset collection (00 Setup, 10 Reset, 20 Verify)
//   11-settings-subroutine       the "> NOC demo settings" subroutine in the designer
//   12-execute-menu              Alerts list Execute menu listing the three NOC demo entries
//   13-standard-change-template  a seeded standard change on the mock, showing its template
//
// Read-only except where a step says otherwise. The 00 Setup run is a separate step.
import { chapter, fortisoarPolicy, type StepCtx } from 'docubot';
import { fortisoar, type FortisoarSession } from 'docubot/products/fortisoar';
import { openImportDialog, openModuleList, openExecuteMenu } from 'docubot/products/fortisoar';
import * as ch from 'docubot/products/fortisoar';
import { SCENARIO, changeNumber } from './noc-snow';

const SETUP_COLLECTION = 'NOC Demo - Setup and Reset';

/** The reader's path to Content Hub > Manage: expand the menu, Orchestration, Connectors (lands on /content-hub/my-content). */
async function openContentHubManage(soar: FortisoarSession): Promise<void> {
  const page = soar.page;
  await soar.closeModals();
  await page.mouse.click(68, 23);
  await page.getByText('Orchestration', { exact: true }).filter({ visible: true }).first().click();
  await page.getByText('Connectors', { exact: true }).filter({ visible: true }).first().click();
  await page.waitForURL(/\/content-hub\/my-content/, { timeout: 60_000 });
}

/** Orchestration > Playbooks (the collections page). */
async function openPlaybooks(soar: FortisoarSession): Promise<void> {
  const page = soar.page;
  await soar.closeModals();
  await page.mouse.click(68, 23);
  await page.getByText('Orchestration', { exact: true }).filter({ visible: true }).first().click();
  await page.getByText('Playbooks', { exact: true }).filter({ visible: true }).first().click({ timeout: 15000 });
  await page.getByText(SETUP_COLLECTION, { exact: false }).filter({ visible: true }).first().waitFor({ timeout: 60_000 });
}

/** Open the NOC demo collection and wait for its playbooks to list. */
async function openSetupCollection(soar: FortisoarSession): Promise<void> {
  await openPlaybooks(soar);
  await soar.page.getByText(SETUP_COLLECTION, { exact: false }).filter({ visible: true }).first().click({ timeout: 20000 });
  await soar.page.getByText('NOC Demo - 00 Setup', { exact: true }).filter({ visible: true }).first().waitFor({ timeout: 60_000 });
}

export default chapter('chapter-08d-servicenow-noc', {
  devices: ['soar', 'snow'],
  policy: { ...fortisoarPolicy, redact: true },
  steps: {
    'nocd08-01-manage-servicenow': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openContentHubManage(soar);
      await soar.ui.contentHub.searchInstalledContent('ServiceNow', { expectCount: 2 });
      await soar.shot('01-content-hub-manage', { waitFor: 'Manage Installed Content' });
    },
    'nocd08-02-servicenow-configurations': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openContentHubManage(soar);
      await soar.ui.contentHub.searchInstalledContent('ServiceNow', { expectCount: 2 });
      await soar.ui.contentHub.openConnector('ServiceNow', { fromResults: true });
      await soar.ui.contentHub.openConnectorTab('Configurations');
      await soar.shot('02-servicenow-configurations', { waitFor: 'Configurations', mask: [soar.page.locator('#csForm-server_url'), soar.page.locator('#csForm-username')] });
    },
    'nocd08-03-servicenow-health-check': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openContentHubManage(soar);
      await soar.ui.contentHub.searchInstalledContent('ServiceNow', { expectCount: 2 });
      await soar.ui.contentHub.openConnector('ServiceNow', { fromResults: true });
      await soar.ui.contentHub.openConnectorTab('Configurations');
      const { status } = await soar.ui.contentHub.checkConnectorHealth('mock-snow-159');
      if (status !== 'Available') throw new Error(`ServiceNow health is "${status}", not Available`);
      await soar.shot('03-servicenow-health-check', { waitFor: 'Available', mask: [soar.page.locator('#csForm-server_url'), soar.page.locator('#csForm-username')] });
    },
    'nocd08-05-fmg-configuration-available': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openContentHubManage(soar);
      await ch.searchInstalledContent(soar.page, 'Fortinet FortiManager JSON RPC', { expectCount: 1 });
      await ch.openConnector(soar.page, 'Fortinet FortiManager JSON RPC', { fromResults: true });
      await ch.openConnectorTab(soar.page, 'Configurations');
      if (!(await ch.selectConfig(soar.page, 'demo-fmg-mypod'))) throw new Error('configuration demo-fmg-mypod not listed');
      const { status } = await ch.checkConnectorHealth(soar.page, 'demo-fmg-mypod');
      if (status !== 'Available') throw new Error(`FortiManager health is "${status}", not Available`);
      await soar.shot('05-fmg-configuration-available', { waitFor: 'Available', mask: [soar.page.locator('#csForm-address'), soar.page.locator('#csForm-username')] });
    },
    'nocd08-06-import-collections-dialog': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      // /playbooks reopens the last collection visited: visit the NOC demo collection first so the dialog
      // does not sit over a leftover scratch playbook name from another run (the privacy scan refuses it).
      await openSetupCollection(soar);
      await openImportDialog(soar.page);
      await soar.shot('06-import-collections-dialog', { waitFor: 'Drag file to import here', crop: soar.page.locator('.modal-dialog:visible').first(), cropPadding: 12 });
      await soar.closeModals();
    },
    'nocd08-10-setup-collection': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await openSetupCollection(soar);
      await soar.shot('10-setup-collection', { waitFor: 'NOC Demo - 00 Setup' });
    },
    'nocd08-11-settings-subroutine': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      // The designer opener waits for the canvas steps to draw.
      await soar.ui.designer.openPlaybookDetail('> NOC demo settings');
      await soar.shot('11-settings-subroutine', { waitFor: '> NOC demo settings' });
    },
    'nocd08-12-execute-menu': async (ctx: StepCtx) => {
      const soar = await ctx.open(fortisoar, 'soar');
      await soar.closeModals();
      await openModuleList(soar.page, 'alerts');
      await openExecuteMenu(soar.page, 'NOC Demo', { from: 'list' });
      await soar.shot('12-execute-menu', { waitFor: 'NOC Demo - 00 Setup' });
      await soar.page.keyboard.press('Escape');
    },
    'nocd08-13-standard-change-template': async (ctx: StepCtx) => {
      const page = await ctx.gui('snow');
      // The reset re-seeds the scenario changes (new numbers each time): open the success change by its short description.
      const number = await changeNumber(page, SCENARIO.success);
      await page.getByRole('link', { name: number, exact: true }).first().click({ timeout: 20000 });
      await page.getByText(`Change Request ${number}`).first().waitFor({ timeout: 30_000 });
      await ctx.shot(page, '13-standard-change-template', { expect: 'Standard template' });
    },
    'nocd08-04-mock-change-requests': async (ctx: StepCtx) => {
      const page = await ctx.gui('snow');
      await page.goto(new URL('/change_request_list.do', page.url()).toString(), { waitUntil: 'domcontentloaded' });
      await ctx.shot(page, '04-mock-change-requests', { expect: 'Change Requests' });
    },
    'nocd08-05-mock-cmdb-cis': async (ctx: StepCtx) => {
      const page = await ctx.gui('snow');
      await page.goto(new URL('/cmdb_ci_list.do', page.url()).toString(), { waitUntil: 'domcontentloaded' });
      await ctx.shot(page, '05-mock-cmdb-cis', { expect: 'CMDB CIs' });
    },
  },
});
