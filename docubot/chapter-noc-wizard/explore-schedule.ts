// Click "Turn these on" with the plan that has only the schedule left, and log every scheduled-task request and answer.
import type { Response } from '@playwright/test';
import { exploreScript } from '../../../docubot/src/index';
import { fortisoar } from '../../../docubot/src/products/fortisoar/product';

export default exploreScript(async ({ open, page, log }) => {
  const soar = await open(fortisoar);
  await soar.ui.dashboards.gotoDashboards();
  await soar.ui.dashboards.selectDashboard('NOC Pack Setup');
  const pcp = await soar.widget('pcp');
  await pcp.ready({ spinner: '.pcp-rd-spin' });
  log('has change: ' + (await pcp.has('usecase-change')) + ' toggle A: ' + (await pcp.has('usecase-toggle-A')) + ' summary: ' + (await pcp.has('summary-title')));
  if (await pcp.has('wizard-go')) await pcp.click('wizard-go');
  await pcp.loc('usecase-toggle-A').waitFor({ state: 'visible', timeout: 30000 });
  const seen: string[] = [];
  page.on('response', (r: Response) => {
    if (r.url().includes('/scheduled/')) void r.text().then((t) => seen.push(`${r.request().method()} ${r.url().replace(/.*\/api\//, '/api/').slice(0, 120)} -> ${r.status()} ${t.slice(0, 300)}`)).catch(() => undefined);
  });
  page.on('request', (r) => { if (r.method() === 'PUT') seen.push('REQ PUT ' + r.url().slice(-80) + ' body ' + (r.postData() ?? '').slice(0, 200)); });
  page.on('requestfailed', (r) => seen.push('FAILED ' + r.method() + ' ' + r.url().slice(-80) + ' ' + (r.failure()?.errorText ?? '')));
  log('plan: ' + (await pcp.text('usecase-plan-text')));
  await pcp.click('usecase-apply');
  await pcp.loc('usecase-result').waitFor({ state: 'visible', timeout: 60_000 }).catch(() => undefined);
  await page.waitForTimeout(3000);
  for (const s of seen) log('NET ' + s);
  return { result: await pcp.text('usecase-result').catch(() => '') };
});
