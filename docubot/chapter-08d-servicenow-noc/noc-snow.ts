// Mock ServiceNow helpers shared by the chapter 8d specs.
//
// The reset seeds each scenario change in state New with approval requested, and its number changes on every reset, so a
// step finds its change by the short description. Approving is the change manager's click in ServiceNow: the
// portal's approval menu, Approve (approval approved, state Scheduled, a work note "Approved from the portal"). The result is read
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

/** Open a list of the stand-in's portal (`change_request`, `cmdb_ci?view=network`), narrowed by its search box. */
export async function openSnowList(page: Page, list: string, search = ''): Promise<void> {
  const url = new URL(`/portal/servicenow#/${list}`, page.url()).toString();
  // A change of the hash alone does not load the page again: leave it first, so the list is read fresh.
  await page.goto('about:blank');
  await page.goto(url, { waitUntil: 'domcontentloaded' });
  const rows = page.locator('table.grid tbody tr');
  await rows.first().waitFor({ timeout: 30_000 });
  if (!search) return;
  await page.locator('input.search').first().fill(search);
  await rows.filter({ hasNotText: search }).first().waitFor({ state: 'detached', timeout: 15_000 });
  await rows.filter({ hasText: search }).first().waitFor({ timeout: 15_000 });
}

/** The newest change whose short description is `title` (the list is newest first). */
export async function changeNumber(page: Page, title: string): Promise<string> {
  await openSnowList(page, 'change_request');
  const row = page.locator('table.grid tbody tr').filter({ hasText: title }).first();
  await row.waitFor({ timeout: 30_000 });
  const match = (await row.innerText()).match(/CHG\d{7}/);
  if (!match) throw new Error(`no change number on the row of "${title}"`);
  return match[0];
}

/** Open change `number` from the change list. */
export async function openChange(page: Page, number: string): Promise<void> {
  await openSnowList(page, 'change_request');
  await page.locator('table.grid tbody tr').getByText(number, { exact: true }).first().click();
  await page.locator('.crumbs .c-cur').filter({ hasText: number }).waitFor({ timeout: 30_000 });
  await page.locator('.main-col').waitFor({ timeout: 30_000 });
}

/** Whether the open change shows `text` in its fields or its activity. */
export async function showsText(page: Page, text: string): Promise<boolean> {
  return page.locator('.left, .comments').getByText(text).first().waitFor({ timeout: 3_000 }).then(() => true, () => false);
}

/** Open the approval menu of the open change (its button shows the approval now), so Approve is on the page. */
export async function openApprovalMenu(page: Page): Promise<void> {
  await page.locator('button.tb.status').click();
  await page.getByRole('menuitem', { name: 'Approve', exact: true }).waitFor({ timeout: 10_000 });
}

/** Approve change `number` in the stand-in with the change's approval menu, then read it back. */
export async function approveChange(ctx: StepCtx, page: Page, number: string): Promise<void> {
  await openChange(page, number);
  if (!/Requested/.test(await page.locator('button.tb.status').innerText())) throw new Error(`${number} is not awaiting approval`);
  await openApprovalMenu(page);
  await page.getByRole('menuitem', { name: 'Approve', exact: true }).click();
  await page.locator('.comments').getByText(/Approved from the portal/).first().waitFor({ timeout: 30_000 });
  const dev = ctx.lab.devices.snow as { url: string; user: string; pass: string };
  const headers = {
    Accept: 'application/json',
    Authorization: 'Basic ' + Buffer.from(`${dev.user}:${dev.pass}`).toString('base64'),
  };
  const url = new URL(`/servicenow/api/now/table/change_request?sysparm_query=number=${number}`, page.url()).toString();
  const back = ((await (await page.request.get(url, { headers, ignoreHTTPSErrors: true })).json()).result ?? [])[0];
  if (back?.approval !== 'approved' || String(back?.state) !== '-2') {
    throw new Error(`${number} reads back approval=${back?.approval} state=${back?.state}, not approved and Scheduled`);
  }
}
