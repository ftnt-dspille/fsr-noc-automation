import { exploreScript } from '../../../docubot/src/index';
import { fortisoar } from '../../../docubot/src/products/fortisoar/product';
export default exploreScript(async ({ open, page, log }) => {
  const soar = await open(fortisoar);
  await soar.ui.dashboards.gotoDashboards();
  await soar.ui.dashboards.selectDashboard('IOC Auto-Block Control');
  const pcp = await soar.widget('pcp');
  await pcp.ready({ spinner: '.pcp-rd-spin' });
  if (await pcp.has('gate-skip')) { await pcp.click('gate-skip'); await pcp.click('gate-skip-anyway'); }
  await pcp.click('tab-settings');
  await pcp.click('edit-settings');
  const input = page.locator('[data-testid="pcp-setting-approved_block_days"] input').first();
  const before = await input.inputValue();
  await input.fill(before === '45' ? '30' : '45');
  await input.blur();
  await pcp.click('save');
  const confirm = page.locator('[data-testid="pcp-confirm-save"]');
  await confirm.waitFor({ state: 'visible', timeout: 15000 });
  await confirm.click();
  await pcp.loc('save-result').waitFor({ state: 'visible', timeout: 30000 });
  const res = await pcp.text('save-result');
  log('EDIT ' + JSON.stringify({ before, res: res.slice(0, 160) }));
  return { before };
});
