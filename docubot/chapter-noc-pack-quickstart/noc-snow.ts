// Mock ServiceNow helpers shared by the chapter 8d specs.
//
// The reset seeds each scenario change in state New with approval requested, and its number changes on every reset, so a
// step finds its change by the short description. Approving is the change manager's click in ServiceNow: the Mock ITSM
// change form's Approve button (approval approved, state Scheduled, a work note "Approved by ..."). The result is read
// back through the Table API with the snow device's own login.
import type { Page } from '@playwright/test';
import type { StepCtx } from 'docubot';

/** Short descriptions of the seeded scenario changes (prep.py NOC_SCENARIOS). */
export const SCENARIO = {
  success: 'NOC demo: user PC to reporting app, new policy',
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

/** Approve change `number` in the mock ServiceNow with the change form's Approve button, then read it back. */
export async function approveChange(ctx: StepCtx, page: Page, number: string): Promise<void> {
  await page.goto(new URL('/change_request_list.do', page.url()).toString(), { waitUntil: 'domcontentloaded' });
  await page.getByRole('link', { name: number, exact: true }).first().click();
  await page.getByText(`Change Request ${number}`).first().waitFor({ timeout: 30_000 });
  const approve = page.locator('form[action="/change_request_approve.do"] button[type="submit"]');
  if (!(await approve.isVisible().catch(() => false))) throw new Error(`${number} shows no Approve button (not awaiting approval)`);
  await Promise.all([page.waitForURL(/\/change_request\.do\?sys_id=/, { timeout: 30_000 }), approve.click()]);
  await page.getByText(/Approved by /).first().waitFor({ timeout: 30_000 });
  const dev = ctx.lab.devices.snow as { url: string; user: string; pass: string };
  const headers = {
    Accept: 'application/json',
    Authorization: 'Basic ' + Buffer.from(`${dev.user}:${dev.pass}`).toString('base64'),
  };
  const url = new URL(`/api/now/table/change_request?sysparm_query=number=${number}`, page.url()).toString();
  const back = ((await (await page.request.get(url, { headers, ignoreHTTPSErrors: true })).json()).result ?? [])[0];
  if (back?.approval !== 'approved' || String(back?.state) !== '-2') {
    throw new Error(`${number} reads back approval=${back?.approval} state=${back?.state}, not approved and Scheduled`);
  }
}
