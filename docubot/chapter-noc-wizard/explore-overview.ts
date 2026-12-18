// Read the widget's Overview, Actions and Runs tabs on the NOC Pack Setup dashboard (BOX=92).
//   make explore T=<noc docs repo> BOX=92 DEVICE=soar SCRIPT=<abs path>/explore-overview.ts
import { exploreScript } from '../../../docubot/src/index';
import { fortisoar } from '../../../docubot/src/products/fortisoar/product';

export default exploreScript(async ({ open, page, log }) => {
  const soar = await open(fortisoar);
  await soar.ui.dashboards.gotoDashboards();
  await soar.ui.dashboards.selectDashboard('NOC Pack Setup');
  await page.waitForSelector('[data-testid="pcp-tabs"], [data-testid="pcp-wizard-go"], [data-testid^="pcp-step-node"]', { timeout: 40000 });
  for (const id of ['pcp-wizard-close', 'pcp-gate-skip', 'pcp-gate-skip-anyway']) {
    const b = page.locator(`[data-testid="${id}"]`);
    if (await b.count()) { await b.first().click(); await page.waitForTimeout(800); log('clicked ' + id); }
  }
  const tabs = await page.locator('[data-testid^="pcp-tab-"]').evaluateAll((els) => els.map((e) => (e.getAttribute('data-testid') ?? '') + ' | ' + (e.textContent ?? '').trim()));
  log('TABS ' + JSON.stringify(tabs));
  for (const id of ['overview', 'actions', 'runs']) {
    const tab = page.locator(`[data-testid="pcp-tab-${id}"]`);
    if (!(await tab.count())) { log(`NO TAB ${id}`); continue; }
    await tab.click();
    await page.waitForTimeout(2500);
    const t = await page.locator(`[data-testid="pcp-panel-${id}"]`).innerText().catch(() => 'no panel');
    log(`--- ${id}\n` + t.replace(/\n+/g, ' | ').slice(0, 1200));
  }
  return { ok: true };
});
