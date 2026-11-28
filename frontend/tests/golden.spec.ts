import { expect, test, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const REVIEW_DIR = path.resolve(process.cwd(), 'tests/golden-screenshots');

function ensureReviewDir() {
  fs.mkdirSync(REVIEW_DIR, { recursive: true });
}

async function attachErrorGuard(page: Page) {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(`pageerror: ${err.message}`));
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      const txt = msg.text();
      // Sandboxed static HTML document previews intentionally block any script execution
      if (txt.includes("Blocked script execution in 'about:srcdoc'")) return;
      errors.push(`console.error: ${txt}`);
    }
  });
  return errors;
}

async function captureGolden(page: Page, name: string) {
  ensureReviewDir();
  await page.waitForTimeout(350);
  await page.screenshot({ path: path.join(REVIEW_DIR, `${name}.png`), fullPage: false });
  await expect(page).toHaveScreenshot(`${name}.png`);
}

test.describe('ForensicPulse Golden UI & Navigation Suite', () => {
  test.beforeEach(async ({ page }) => {
    // Authenticate via the central auth layer before visiting protected workbench routes
    const res = await page.request.post('/api/auth/dev-skip', {
      data: { name: 'Golden Test Auditor' },
    });
    expect(res.ok()).toBeTruthy();
  });

  test('01 — Leads Queue: clean goal header, tabs, inline expansion, no modal clutter', async ({ page }) => {
    const errors = await attachErrorGuard(page);

    await page.goto('/practice/leads');
    await expect(page.getByRole('heading', { name: /Anron Manufacturing/i })).toBeVisible();
    // Goal counter visible in header
    await expect(page.getByText(/6\/6 found/i)).toBeVisible();
    // Status tabs visible
    await expect(page.getByRole('button', { name: /To Review/i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Fraud Found/i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Cleared/i })).toBeVisible();

    await captureGolden(page, '01-leads-queue');

    // Interactive check: switch to Fraud Found tab
    await page.getByRole('button', { name: /Fraud Found/i }).click();
    await expect(page.getByText(/Confirmed/i).first()).toBeVisible();
    await captureGolden(page, '01b-leads-fraud-tab');

    expect(errors).toEqual([]);
  });

  test('02 — Request Gate: calm 1-unit confirmation & collapsible cluster picker', async ({ page }) => {
    const errors = await attachErrorGuard(page);

    await page.goto('/practice/leads');
    await expect(page.getByRole('heading', { name: /Anron Manufacturing/i })).toBeVisible();

    // Click the first "Request" button in the To Review list
    const firstRequestBtn = page.getByRole('button', { name: /^Request$/i }).first();
    await expect(firstRequestBtn).toBeVisible();
    await firstRequestBtn.click();

    await expect(page).toHaveURL(/\/practice\/request\?lead=/);
    await expect(page.getByText(/Recommended 1-Unit Request/i)).toBeVisible();
    await expect(page.getByRole('button', { name: /Request 1 Unit & Inspect/i })).toBeVisible();

    await captureGolden(page, '02-request-gate');

    // Expand secondary entry chooser if present
    const moreBtn = page.getByRole('button', { name: /Choose a different or additional entry/i });
    if (await moreBtn.isVisible()) {
      await moreBtn.click();
      await captureGolden(page, '02b-request-gate-expanded');
    }

    expect(errors).toEqual([]);
  });

  test('03 — Inspect Innocent Look-Alike (Torwick): emerald verdict, clickable check pills & People tab', async ({
    page,
  }) => {
    const errors = await attachErrorGuard(page);

    await page.goto('/practice/inspect/GJ-2025-0032522');
    await expect(page.getByRole('heading', { name: 'GJ-2025-0032522' })).toBeVisible();
    await expect(page.getByText(/6\/6 found/i)).toBeVisible();
    await expect(page.getByText(/Likely Not Fraud/i)).toBeVisible();

    // Click the first passing check pill to reveal its inline detail & jump to the document
    const bankCheck = page.getByRole('button', { name: /Bank Account Unchanged & Verified/i });
    await expect(bankCheck).toBeVisible();
    await bankCheck.click();
    await expect(page.getByText(/Opened:/i)).toBeVisible();

    await captureGolden(page, '03-inspect-innocent-torwick');

    // Switch left rail to People & Entry tab -> shows innocent clerk attribution
    await page.getByRole('button', { name: /People & Entry/i }).click();
    await expect(page.getByText(/Keyer Only/i).first()).toBeVisible();

    await captureGolden(page, '03b-inspect-people-tab');

    expect(errors).toEqual([]);
  });

  test('04 — Inspect True Fraud (Cyrus / Jorbrook): rose verdict, failed check & document viewer', async ({ page }) => {
    const errors = await attachErrorGuard(page);

    await page.goto('/practice/inspect/GJ-2025-0000884');
    await expect(page.getByRole('heading', { name: 'GJ-2025-0000884' })).toBeVisible();
    await expect(page.getByText(/6\/6 found/i)).toBeVisible();
    await expect(page.getByText(/Fraud Indicators Confirmed/i)).toBeVisible();

    // Click the failed approval override check pill to highlight detail
    const spoofCheck = page.getByRole('button', { name: /Spoofed \/ Out-of-Workflow Approval Override/i });
    await expect(spoofCheck).toBeVisible();
    await spoofCheck.click();
    await expect(page.getByText(/Opened:/i)).toBeVisible();

    await captureGolden(page, '04-inspect-fraud-cyrus');

    expect(errors).toEqual([]);
  });

  test('05 — Filed Dossiers & Draft Verdict: conclusion to source & clean form', async ({ page }) => {
    const errors = await attachErrorGuard(page);

    await page.goto('/practice/dossier');
    await expect(page.getByRole('heading', { name: /Filed Dossiers/i })).toBeVisible();
    await expect(page.getByText(/CASE 01/i)).toBeVisible();
    await expect(page.getByText(/Confirmed/i).first()).toBeVisible();

    await captureGolden(page, '05-dossier-filed');

    await page.getByRole('button', { name: /Draft Verdict/i }).click();
    await expect(page).toHaveURL(/\/practice\/dossier\/draft$/);
    await expect(page.getByText(/Pre-Submission Sign-Off/i)).toBeVisible();

    await captureGolden(page, '06-dossier-draft');

    expect(errors).toEqual([]);
  });

  test('06 — Browser Back/Forward history navigation works cleanly across all steps', async ({ page }) => {
    const errors = await attachErrorGuard(page);

    await page.goto('/practice/leads');
    await expect(page).toHaveURL(/\/practice\/leads$/);

    // Navigate via top nav links
    await page.getByRole('link', { name: /3\s*Inspect/i }).click();
    await expect(page).toHaveURL(/\/practice\/inspect\//);

    await page.getByRole('link', { name: /4\s*Dossiers/i }).click();
    await expect(page).toHaveURL(/\/practice\/dossier$/);
    await expect(page.getByRole('heading', { name: /Filed Dossiers/i })).toBeVisible();

    // Browser Back -> Inspect
    await page.goBack();
    await expect(page).toHaveURL(/\/practice\/inspect\//);

    // Browser Back -> Leads
    await page.goBack();
    await expect(page).toHaveURL(/\/practice\/leads$/);
    await expect(page.getByRole('heading', { name: /Anron Manufacturing/i })).toBeVisible();

    // Browser Forward -> Inspect
    await page.goForward();
    await expect(page).toHaveURL(/\/practice\/inspect\//);

    expect(errors).toEqual([]);
  });
});
