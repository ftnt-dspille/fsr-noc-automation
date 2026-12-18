// Look at the NOC Pack Setup dashboard on the box the run points at (BOX=92): the widget's text and its buttons.
//   make explore T=<noc docs repo> BOX=92 DEVICE=soar SCRIPT=docubot/chapter-noc-wizard/explore-look.ts
import { exploreScript } from '../../../docubot/src/index';
import { fortisoar } from '../../../docubot/src/products/fortisoar/product';

export default exploreScript(async ({ open, page, log }) => {
  const soar = await open(fortisoar);
  await soar.ui.dashboards.gotoDashboards();
  await soar.ui.dashboards.selectDashboard('NOC Pack Setup');
  await page.waitForFunction(() => /What do you want to set up|Setup|Ready/i.test(document.body.innerText), undefined, { timeout: 30000 });
  const text = await soar.ui.dashboards.dashboardText();
  log(text.slice(0, 1500));
  const controls = await page.locator('.widget-placement').first().locator('button, a, input[type=checkbox], [role=switch], label').evaluateAll((els) =>
    els.map((e) => `${e.tagName.toLowerCase()}${(e as HTMLElement).id ? '#' + (e as HTMLElement).id : ''}.${(e.getAttribute('class') ?? '').split(' ').slice(0, 2).join('.')} | ${(e.textContent ?? '').trim().replace(/\s+/g, ' ').slice(0, 50)} | ${e.getAttribute('data-ng-click') ?? e.getAttribute('ng-click') ?? e.getAttribute('ng-model') ?? e.getAttribute('data-ng-model') ?? ''}`));
  for (const c of controls) log("CTL " + c);
  return { n: controls.length };
});
