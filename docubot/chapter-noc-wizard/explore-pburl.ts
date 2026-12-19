import { exploreScript } from '../../../docubot/src/index';
import { fortisoar } from '../../../docubot/src/products/fortisoar/product';
export default exploreScript(async ({ open, page, log }) => {
  await open(fortisoar);
  const base = new URL(page.url()).origin;
  const coll = '142e62fc-3c25-5b13-a55d-b4955662d5de';
  const out: Record<string, string> = {};
  await page.goto(`${base}/playbooks/collections/${coll}`); await page.waitForTimeout(7000);
  out.collection = page.url() + ' | ' + (await page.title());
  out.body = (await page.locator('body').innerText()).slice(0, 400).replace(/\s+/g, ' ');
  const links = await page.locator('a[href*="/playbooks/"]').evaluateAll((as) => as.slice(0, 8).map((a) => (a as HTMLAnchorElement).getAttribute('href')));
  out.links = JSON.stringify(links);
  const first = page.getByText('Policy Request', { exact: false }).first();
  out.firstCount = String(await first.count());
  const rows = page.locator('.playbook-list-item, [class*="playbook"] a, .playbook-name').first();
  out.rowCount = String(await rows.count());
  const cand = page.getByText(/NOC - Pack setup/).first();
  out.cand = String(await cand.count());
  if (await cand.count()) { await cand.click(); await page.waitForTimeout(5000); out.afterClick = page.url(); out.afterTitle = await page.title(); }
  log('PBURL ' + JSON.stringify(out));
  return out;
});
