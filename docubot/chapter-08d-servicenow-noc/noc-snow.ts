// Mock ServiceNow helpers shared by the chapter 8d specs.
//
// The reset seeds each scenario change in state New with approval requested, and its number changes on every reset, so a
// step finds its change by the short description. Approving is the change manager's click in ServiceNow; the mock ITSM
// console used in the lab is read-only, so the approval is written through its Table API with the snow device's own login
// (labconfig), which is what the Approve button does in ServiceNow: approval approved, state Scheduled.
import type { Page } from '@playwright/test';
import type { StepCtx } from 'docubot';

/** Short descriptions of the seeded scenario changes (prep.py NOC_SCENARIOS). */
export const SCENARIO = {
  success: 'NOC demo: user to Payroll app, new policy',
  reuse: 'NOC demo: reuse existing objects',
  guard: 'NOC demo: no open change window',
  hold: 'NOC demo: reviewer holds the policy',
  wrongIp: 'NOC demo: user to Payroll app, wrong destination IP',
} as const;

/** The newest change whose short description is `title` (the list is newest first). */
export async function changeNumber(page: Page, title: string): Promise<string> {
  await page.goto(new URL('/change_request_list.do', page.url()).toString(), { waitUntil: 'domcontentloaded' });
  const row = page.locator('tr').filter({ hasText: title }).first();
  await row.waitFor({ timeout: 30_000 });
  const match = (await row.innerText()).match(/CHG\d{7}/);
  if (!match) throw new Error(`no change number on the row of "${title}"`);
  return match[0];
}

/** Approve change `number` in the mock ServiceNow: approval approved, state Scheduled (-2). Reads it back. */
export async function approveChange(ctx: StepCtx, page: Page, number: string): Promise<void> {
  const dev = ctx.lab.devices.snow as { url: string; user: string; pass: string };
  const base = new URL(page.url());
  const headers = {
    Accept: 'application/json',
    'Content-Type': 'application/json',
    Authorization: 'Basic ' + Buffer.from(`${dev.user}:${dev.pass}`).toString('base64'),
  };
  const table = (q: string) => new URL(`/api/now/table/change_request${q}`, base).toString();
  const found = await page.request.get(table(`?sysparm_query=number=${number}`), { headers, ignoreHTTPSErrors: true });
  if (!found.ok()) throw new Error(`mock ServiceNow lookup of ${number}: HTTP ${found.status()}`);
  const rec = ((await found.json()).result ?? [])[0];
  if (!rec?.sys_id) throw new Error(`mock ServiceNow has no change ${number}`);
  const put = await page.request.patch(table(`/${rec.sys_id}`), {
    headers, ignoreHTTPSErrors: true, data: { approval: 'approved', state: '-2' },
  });
  if (!put.ok()) throw new Error(`approving ${number}: HTTP ${put.status()} ${(await put.text()).slice(0, 200)}`);
  const back = (await (await page.request.get(table(`/${rec.sys_id}`), { headers, ignoreHTTPSErrors: true })).json()).result;
  if (back?.approval !== 'approved' || String(back?.state) !== '-2') {
    throw new Error(`${number} reads back approval=${back?.approval} state=${back?.state}, not approved and Scheduled`);
  }
}
