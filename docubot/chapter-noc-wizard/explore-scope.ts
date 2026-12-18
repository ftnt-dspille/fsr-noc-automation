import { exploreScript } from '../../../docubot/src/index';
import { fortisoar } from '../../../docubot/src/products/fortisoar/product';
export default exploreScript(async ({ open, page, log }) => {
  const soar = await open(fortisoar);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
  await soar.ui.dashboards.gotoDashboards();
  await soar.ui.dashboards.selectDashboard('NOC Pack Setup');
  await page.waitForSelector('[data-testid="pcp-root"]', { timeout: 45000 });
  await page.waitForTimeout(6000);
  const r = await page.evaluate(() => {
    const el = document.querySelector('[data-testid="pcp-root"]') as HTMLElement;
    const w = window as unknown as { angular: any };
    const sc = w.angular.element(el).scope();
    let vc: unknown; try { vc = sc.viewClasses(); } catch (e) { vc = 'THROWS ' + (e as Error).message; }
    return { cls: el.className, ngclass: el.getAttribute('data-ng-class'), vc, booted: sc.booted, hasLook: !!sc.look, vcs: typeof sc.viewClassString === 'function' ? sc.viewClassString().slice(0,60) : 'NO viewClassString', html: el.outerHTML.slice(0,200), ver: document.querySelector('script[src*="playbookControlPanel"]')?.getAttribute('src') ?? '' };
  });
  log('SCOPE ' + JSON.stringify(r));
  return r;
});
