// Record every distinct thing the widget shows while it loads (BOX=92):
//   make explore T=<noc docs repo> BOX=92 DEVICE=soar SCRIPT=docubot/chapter-noc-wizard/explore-boot.ts
import { exploreScript } from '../../../docubot/src/index';
import { fortisoar } from '../../../docubot/src/products/fortisoar/product';

export default exploreScript(async ({ open, page, log }) => {
  const soar = await open(fortisoar);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
  await soar.ui.dashboards.gotoDashboards();
  await page.evaluate(() => {
    const w = window as unknown as { __pcpSamples: string[] };
    w.__pcpSamples = [];
    const sample = () => {
      const root = document.querySelector('[data-testid="pcp-root"]') as HTMLElement | null;
      if (!root) return;
      const shown = (id: string) => { const e = root.querySelector(`[data-testid="${id}"]`) as HTMLElement | null; return !!e && e.offsetParent !== null; };
      const cs = getComputedStyle(root.querySelector('[data-testid="pcp-tabs"]') || root).display;
      const sig = [
        'cls=' + (root.className.includes('pcp-booting') ? 'BOOTING' : 'not-booting') + '/v=' + (root.className.match(/pcp-v-/g) || []).length,
        'tabs-display=' + cs,
        shown('pcp-booting') ? 'loading-line' : '',
        shown('pcp-tabs') ? 'tabs' : '',
        shown('pcp-wizard') ? 'wizard' : '',
        /No readiness checks are declared/.test(root.innerText) ? 'EMPTY-MESSAGE' : '',
        /Checking the box/.test(root.innerText) ? 'checking-the-box' : '',
        /Not ready for any use case/.test(root.innerText) ? 'not-ready-line' : '',
      ].filter(Boolean).join('+') || 'blank';
      if (w.__pcpSamples[w.__pcpSamples.length - 1] !== sig) w.__pcpSamples.push(sig);
    };
    new MutationObserver(sample).observe(document.body, { subtree: true, childList: true, attributes: true, characterData: true });
  });
  await soar.ui.dashboards.selectDashboard('NOC Pack Setup');
  await page.waitForFunction(() => /Set up the pack first|Readiness/.test(document.body.innerText), undefined, { timeout: 45000 });
  await page.waitForTimeout(3000);
  const samples = await page.evaluate(() => (window as unknown as { __pcpSamples: string[] }).__pcpSamples);
  log('STATES: ' + samples.join('  ->  '));
  return { samples };
});
