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

test.describe('Vouch Golden UI & Navigation Suite', () => {
  test.beforeEach(async ({ page }) => {
    // Authenticate via the central auth layer before visiting protected workbench routes
    const res = await page.request.post('/api/auth/dev-skip', {
      data: { name: 'Golden Test Auditor' },
    });
    expect(res.ok()).toBeTruthy();
    // Existing golden suite verifies the populated Practice API dossiers, badges & false-accusations view.
    await page.addInitScript(() => {
      localStorage.setItem('vouch_hide_api_accusations', 'false');
    });
  });
  test('01 — Leads Queue: clean goal header, tabs, inline expansion, no modal clutter', async ({ page }) => {
    const errors = await attachErrorGuard(page);

    await page.goto('/practice/leads');
    await expect(page.getByRole('heading', { name: /Anron Manufacturing/i })).toBeVisible();
    // Goal counter visible in header
    await expect(page.getByText(/6\/6 confirmed/i)).toBeVisible();
    // Status tabs visible
    await expect(page.getByRole('button', { name: /To Review/i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Fraud Leads/i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Cleared/i })).toBeVisible();

    await captureGolden(page, '01-leads-queue');

    // Interactive check: switch to Fraud Leads tab & verify 7 leads vs 6 API-confirmed accusations clarity + tooltip
    await page.getByRole('button', { name: /Fraud Leads/i }).click();
    await expect(page.getByText(/linked across/i)).toBeVisible();
    await expect(page.getByText(/→ Lucas K\. Fairmore/i).first()).toBeVisible();
    // Hover over a Confirmed badge to verify the API correct: true explanation tooltip renders visibly
    const secondConfirmed = page.getByText(/^Confirmed$/).nth(1);
    await secondConfirmed.hover();
    await expect(page.getByRole('tooltip', { name: /correct: true/i }).first()).toBeVisible();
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
    await expect(page.getByText(/6\/6 confirmed/i)).toBeVisible();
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
    await expect(page.getByText(/6\/6 confirmed/i)).toBeVisible();
    await expect(page.getByText(/Fraud Indicated/i)).toBeVisible();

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
    await expect(page.getByRole('button', { name: /2 false accusations/i })).toBeVisible();

    await captureGolden(page, '05-dossier-filed');

    // Verify "+N more" button expands all cited entries inline and collapses cleanly
    const moreEntriesBtn = page.getByRole('button', { name: /^\+\d+ more$/ }).first();
    await expect(moreEntriesBtn).toBeVisible();
    await moreEntriesBtn.click();
    await expect(page.getByRole('button', { name: /^Show less$/ }).first()).toBeVisible();
    await page.getByRole('button', { name: /^Show less$/ }).first().click();

    // Scroll to the False Accusations section to verify count, accused names, and submitted reasoning
    const falseHeading = page.getByRole('heading', { name: /False Accusations \(2\)/i });
    await falseHeading.scrollIntoViewIfNeeded();
    await expect(falseHeading).toBeVisible();
    await expect(page.getByRole('heading', { name: /Leslie K\. Dunman/i })).toBeVisible();
    await expect(page.getByRole('heading', { name: /Mei P\. Hartson/i })).toBeVisible();
    await captureGolden(page, '05b-dossier-false-accusations');

    await page.getByRole('button', { name: /Draft Verdict/i }).click();
    await expect(page).toHaveURL(/\/practice\/dossier\/draft$/);
    await expect(page.getByText(/Pre-Submission Sign-Off/i)).toBeVisible();

    await captureGolden(page, '06-dossier-draft');

    // Verify Pre-Submission False-Accusation Safety Gate warns on Mei P. Hartson + Torwick entry
    await page.getByPlaceholder(/Search staff by name/i).fill('Mei P. Hartson');
    await page.getByRole('button', { name: /Mei P\. Hartson/i }).click();
    await page.getByPlaceholder(/GJ-2025-0000884/i).fill('GJ-2025-0032522');
    await expect(page.getByText(/High False-Accusation Risk/i)).toBeVisible();
    await expect(page.getByText(/Keyer Only/i)).toBeVisible();
    await captureGolden(page, '06b-draft-safety-gate');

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

  test('07 — 3-Dots Tools Menu & Dev Pipeline Inspector (Rows -> 20 Methods -> Leads)', async ({ page }) => {
    const errors = await attachErrorGuard(page);

    await page.goto('/practice/leads');
    await expect(page.getByRole('heading', { name: /Anron Manufacturing/i })).toBeVisible();
    await expect(page.getByText(/6\/6 confirmed/i)).toBeVisible();

    // Open the 3-dots menu
    const menuBtn = page.getByRole('button', { name: /Tools and developer menu/i });
    await expect(menuBtn).toBeVisible();
    await menuBtn.click();

    await expect(page.getByRole('menuitem', { name: /Ledger Explorer/i })).toBeVisible();
    await expect(page.getByRole('menuitem', { name: /Company Records/i })).toBeVisible();
    await expect(page.getByRole('menuitem', { name: /Pipeline Inspector/i })).toBeVisible();
    await expect(page.getByRole('menuitemcheckbox', { name: /Hide API Accusations/i })).toBeVisible();
    await captureGolden(page, '07a-tools-menu');

    // Open Dev Pipeline Inspector
    await page.getByRole('menuitem', { name: /Pipeline Inspector/i }).click();
    await expect(page).toHaveURL(/drawer=dev/);
    await expect(page.getByRole('heading', { name: /Dev Pipeline Inspector/i })).toBeVisible();
    await expect(page.getByText(/All Methods \(20\)/i)).toBeVisible();

    // Expand method #01 to inspect its sample outputs (and assert zero detector errors!)
    await page.getByRole('button', { name: /3-Way Match Bypass/i }).click();
    await expect(page.getByText(/_detect_goods_three_way_match_failures\(\)/i)).toBeVisible();
    await expect(page.getByText(/Error:/i)).toHaveCount(0);
    await captureGolden(page, '07b-dev-pipeline-inspector');

    expect(errors).toEqual([]);
  });

  test('08 — Autonomy Settings (Manual Co-Pilot, Assisted Investigation, Full Autopilot)', async ({ page }) => {
    const errors = await attachErrorGuard(page);

    await page.goto('/practice/leads');
    await expect(page.getByRole('heading', { name: /Anron Manufacturing/i })).toBeVisible();
    // Default Manual Co-Pilot shows proposed next document & evidence chain
    await expect(page.getByText(/Manual Co-Pilot/i)).toBeVisible();
    const proposedTrigger = page.getByText(/Proposed Next Document/i);
    await expect(proposedTrigger).toBeVisible();
    await expect(page.getByRole('button', { name: /Load Next Document/i })).toBeVisible();

    // Hovering Proposed Next Document reveals the ledger line preview (Memo, Preparer, Journal Lines)
    await proposedTrigger.hover();
    const entryTooltip = page.getByRole('tooltip').filter({ hasText: /Journal Lines/i });
    await expect(entryTooltip).toBeVisible();
    await captureGolden(page, '08c-proposed-doc-hover');

    // Open Autonomy Settings via the "Change mode" button
    await page.getByRole('button', { name: /Change mode/i }).click();
    await expect(page.getByRole('dialog', { name: /Autonomy Settings/i })).toBeVisible();

    // Select Assisted Investigation (middle mode: auto-docs, human approves accusations)
    await page.getByRole('radio', { name: /Assisted Investigation/i }).click();
    await expect(page.getByText('Safety Guardrails', { exact: true })).toBeVisible();
    await captureGolden(page, '08a-autonomy-settings');

    // Close modal -> Leads page reflects Assisted mode cleanly
    await page.getByRole('button', { name: /^Done$/i }).click();
    await expect(page.getByRole('button', { name: /^Run Assisted$/i })).toBeVisible();
    await captureGolden(page, '08b-assisted-mode');

    // Switch to Full Autopilot and verify strict multi-doc guardrail option appears
    await page.getByRole('button', { name: /Change mode/i }).click();
    await page.getByRole('radio', { name: /Full Autopilot/i }).click();
    await expect(page.getByText(/Require ≥2 independent document types/i)).toBeVisible();
    await page.getByRole('button', { name: /^Done$/i }).click();
    await expect(page.getByRole('button', { name: /^Start Autopilot$/i })).toBeVisible();

    expect(errors).toEqual([]);
  });
});

test.describe('Developer Option: Hide API Accusations & Units', () => {
  test.beforeEach(async ({ page }) => {
    const res = await page.request.post('/api/auth/dev-skip', {
      data: { name: 'Golden Test Auditor' },
    });
    expect(res.ok()).toBeTruthy();
    await page.addInitScript(() => {
      localStorage.setItem('vouch_hide_api_accusations', 'true');
    });
  });

  test('09 — Hides prior API accusations and unit count when enabled, toggleable in ⋮ menu', async ({ page }) => {
    const errors = await attachErrorGuard(page);

    // Fresh session with Hide API Accusations & Units ON -> 0/6 confirmed & 0 units
    await page.goto('/practice/leads');
    await expect(page.getByRole('heading', { name: /Anron Manufacturing/i })).toBeVisible();
    await expect(page.getByRole('link', { name: /0\/6 confirmed · 0 units/i })).toBeVisible();
    await expect(page.getByText(/Goal Complete/i)).toHaveCount(0);

    // Fraud Leads tab should NOT show stale API Confirmed badges
    await page.getByRole('button', { name: /Fraud Leads/i }).click();
    await expect(page.getByText(/^Confirmed$/)).toHaveCount(0);

    // Inspecting a lead in this session increments the session unit counter from 0 -> 1 unit
    const inspectBtn = page.getByRole('button', { name: /^Inspect/i }).first();
    await expect(inspectBtn).toBeVisible();
    await inspectBtn.click();
    await expect(page.getByRole('link', { name: /0\/6 confirmed · 1 unit$/i })).toBeVisible();

    // Dossiers page hides prior confirmed + false accusations and shows clean current-session state
    await page.goto('/practice/dossier');
    await expect(page.getByRole('heading', { name: /Filed Dossiers/i })).toBeVisible();
    await expect(page.getByText(/No accusations filed in this session/i)).toBeVisible();
    await expect(page.getByText(/Showing current session results only/i)).toBeVisible();
    await expect(page.getByRole('heading', { name: /False Accusations/i })).toHaveCount(0);

    // Open ⋮ menu -> verify Hide API Accusations & Units is ON, then toggle OFF
    await page.getByRole('button', { name: /Tools and developer menu/i }).click();
    const hideToggle = page.getByRole('menuitemcheckbox', { name: /Hide API Accusations/i });
    await expect(hideToggle).toBeVisible();
    await expect(hideToggle).toHaveAttribute('aria-checked', 'true');
    await hideToggle.click();

    // Immediately shows all prior API accusations (confirmed + false) and non-zero live API unit count
    await expect(page.getByRole('link', { name: /6\/6 confirmed · [1-9]\d* units/i })).toBeVisible();
    await expect(page.getByText(/CASE 01/i)).toBeVisible();
    await expect(page.getByRole('button', { name: /2 false accusations/i })).toBeVisible();

    expect(errors).toEqual([]);
  });

  test('10 — Developer Option: Block All API Requests blocks outbound API calls with 423 & shows header pill', async ({
    page,
  }) => {
    const errors = await attachErrorGuard(page);

    await page.goto('/practice/leads');
    await expect(page.getByRole('heading', { name: /Anron Manufacturing/i })).toBeVisible();

    // Open ⋮ menu and turn Block All API Requests ON
    await page.getByRole('button', { name: /Tools and developer menu/i }).click();
    const blockToggle = page.getByRole('menuitemcheckbox', { name: /Block All API Requests/i });
    await expect(blockToggle).toBeVisible();
    await expect(blockToggle).toHaveAttribute('aria-checked', 'false');
    await blockToggle.click();

    // Header pill appears immediately
    await expect(page.getByRole('button', { name: /API Blocked/i })).toBeVisible();

    // Verify backend actually blocks an uncached PBC request with HTTP 423 Locked
    const pbcRes = await page.request.post('/api/datasets/practice/pbc', {
      data: { transaction_ids: ['GJ-2025-9999999'] },
    });
    expect(pbcRes.status()).toBe(423);
    expect(await pbcRes.text()).toContain('Block All API Requests');

    // Toggle back OFF via the header pill so backend state is clean
    await page.getByRole('button', { name: /API Blocked/i }).click();
    await expect(page.getByRole('button', { name: /API Blocked/i })).toHaveCount(0);

    expect(errors).toEqual([]);
  });

  test('11 — Document Line Highlighting: fraud HTML highlights, ON/OFF toggle & cleared CSV highlights', async ({
    page,
  }) => {
    const errors = await attachErrorGuard(page);

    // 1. Fraud case (Nora Keston / Ostmark) -> HTML document shows rose highlight bar + <mark> inside iframe
    await page.goto('/practice/inspect/GJ-2025-0010262');
    await expect(page.getByText(/highlighted line/i).first()).toBeVisible();
    const toggleBtn = page.getByRole('button', { name: /Highlights ON/i });
    await expect(toggleBtn).toBeVisible();

    const frame = page.frameLocator('iframe[title]').first();
    await expect(frame.locator('mark.fp-hl-mark').first()).toBeVisible();

    ensureReviewDir();
    await page.waitForTimeout(300);
    await page.screenshot({ path: path.join(REVIEW_DIR, '11-doc-highlights-fraud-html.png'), fullPage: false });

    // Toggle Highlights OFF -> marks removed cleanly, toggle back ON -> marks restored
    await toggleBtn.click();
    await expect(page.getByRole('button', { name: /Highlights OFF/i })).toBeVisible();
    await expect(frame.locator('mark.fp-hl-mark')).toHaveCount(0);
    await page.getByRole('button', { name: /Highlights OFF/i }).click();
    await expect(frame.locator('mark.fp-hl-mark').first()).toBeVisible();

    // 2. Innocent look-alike (Torwick) -> CSV/Text document shows emerald cleared line highlight
    await page.goto('/practice/inspect/GJ-2025-0032522');
    await expect(page.getByText(/highlighted line/i).first()).toBeVisible();
    const csvItem = page.getByText(/entry_change_history-32522\.csv/i).first();
    if (await csvItem.isVisible()) {
      await csvItem.click();
      await expect(page.locator('[data-fp-text-hit-idx="0"]')).toBeVisible();
      await page.waitForTimeout(300);
      await page.screenshot({ path: path.join(REVIEW_DIR, '11b-doc-highlights-cleared-csv.png'), fullPage: false });
    }

    expect(errors).toEqual([]);
  });

  test('12 — Manual Step 2 load shows New unread doc badges, clears on view & shows multi-entry switcher', async ({
    page,
  }) => {
    const errors = await attachErrorGuard(page);

    // Go to Step 2 for a cached multi-entry lead (no API units spent)
    await page.goto('/practice/inspect/GJ-2025-0010262');
    await expect(page.getByRole('heading', { name: /GJ-2025-0010262/i })).toBeVisible();
    await page.getByRole('button', { name: /Request another/i }).click();
    await expect(page).toHaveURL(/\/practice\/request/);

    // Open Documents -> Step 3 marks newly opened docs as "New" with unread count bar
    const openBtn = page.getByRole('button', { name: /Open Documents/i });
    await expect(openBtn).toBeVisible();
    await openBtn.click();

    await expect(page).toHaveURL(/\/practice\/inspect\//);
    const unviewedBanner = page.getByText(/\d+ new documents? unviewed/i);
    await expect(unviewedBanner).toBeVisible();
    const initialBannerText = (await unviewedBanner.textContent()) || '';
    const initialNewCount = Number(initialBannerText.match(/(\d+)/)?.[1] || 0);
    expect(initialNewCount).toBeGreaterThan(0);

    ensureReviewDir();
    await page.waitForTimeout(300);
    await page.screenshot({ path: path.join(REVIEW_DIR, '12-new-doc-badges.png'), fullPage: false });

    // Click Mark all seen -> unread New banner clears cleanly
    await page.getByRole('button', { name: /Mark all seen/i }).click();
    await expect(unviewedBanner).toHaveCount(0);

    expect(errors).toEqual([]);
  });

  test('13 — Cross-referenced Linked docs appear in rail & clicking person opens full-screen Person Profile', async ({
    page,
  }) => {
    const errors = await attachErrorGuard(page);

    await page.goto('/practice/inspect/GJ-2025-0010262');
    await expect(page.getByRole('heading', { name: /GJ-2025-0010262/i })).toBeVisible();

    // Cross-referenced personnel_file-p-00105.html is listed right in the Documents rail with a Linked badge
    const personnelRow = page.getByText(/personnel_file-p-00105/i).first();
    await expect(personnelRow).toBeVisible();
    await personnelRow.click();
    const frame = page.frameLocator('iframe[title]').first();
    await expect(frame.locator('mark.fp-hl-mark').first()).toBeVisible();

    // Switch to People & Entry tab and click Nora S. Keston -> full-screen Person Profile dialog opens
    await page.getByRole('button', { name: /People & Entry/i }).click();
    const noraBtn = page.getByRole('complementary').getByRole('button', { name: /Nora S\. Keston/i }).first();
    await expect(noraBtn).toBeVisible();
    await noraBtn.click();

    const dialog = page.getByRole('dialog', { name: /Person profile: Nora S\. Keston/i });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText(/Approval Limit/i)).toBeVisible();
    await expect(dialog.getByText(/Home Address/i)).toBeVisible();
    await expect(dialog.getByText(/2613 Station Street/i)).toBeVisible();

    ensureReviewDir();
    await page.waitForTimeout(300);
    await page.screenshot({ path: path.join(REVIEW_DIR, '13-person-profile-modal.png'), fullPage: false });

    // Switch to Held Documents tab inside the dialog and verify inline preview renders
    await dialog.getByRole('button', { name: /Held Documents/i }).click();
    await expect(dialog.getByText(/personnel_file-p-00105/i).first()).toBeVisible();

    await dialog.getByRole('button', { name: /Close person profile/i }).click();
    await expect(dialog).toHaveCount(0);

    expect(errors).toEqual([]);
  });
});

async function openPalette(page: Page, query: string) {
  await page.keyboard.press('Control+k');
  const palette = page.getByRole('dialog', { name: /Command palette/i });
  await expect(palette).toBeVisible();
  await palette.getByRole('textbox').fill(query);
  return palette;
}

async function reviewShot(page: Page, name: string) {
  ensureReviewDir();
  await page.waitForTimeout(600);
  await page.screenshot({ path: path.join(REVIEW_DIR, `${name}.png`), fullPage: false });
}

async function signIn(page: Page, hideApiAccusations: boolean) {
  const res = await page.request.post('/api/auth/dev-skip', { data: { name: 'Golden Test Auditor' } });
  expect(res.ok()).toBeTruthy();
  await page.addInitScript((hide) => {
    localStorage.setItem('vouch_hide_api_accusations', String(hide));
  }, hideApiAccusations);
}

test.describe('Full-text file search', () => {
  test.beforeEach(async ({ page }) => signIn(page, false));

  test('14 — ⌘K finds files by name & content and opens the matched text', async ({ page }) => {
    const errors = await attachErrorGuard(page);
    const spent: string[] = [];
    page.on('request', (r) => {
      if (r.method() === 'POST' && /\/pbc$/.test(new URL(r.url()).pathname)) spent.push(r.url());
    });
    const frame = page.frameLocator('iframe[title]').first();
    const searchBar = page.getByTestId('doc-search-bar');

    await page.goto('/practice/leads');
    await expect(page.getByRole('heading', { name: /Anron Manufacturing/i })).toBeVisible();

    // Both groups, and arrow keys move one selection across rows
    let palette = await openPalette(page, 'agreement');
    await expect(palette.getByRole('group', { name: 'Documents' })).toBeVisible();
    await expect(palette.getByRole('group', { name: 'Company records' })).toBeVisible();
    await expect(palette.locator('mark[data-search-mark]').first()).toBeVisible();
    await expect(palette.locator('[aria-selected="true"]')).toHaveAttribute('data-row-index', '0');
    await page.keyboard.press('ArrowDown');
    await expect(palette.locator('[aria-selected="true"]')).toHaveAttribute('data-row-index', '1');
    await page.keyboard.press('ArrowUp');
    await page.keyboard.press('ArrowUp');
    await expect(palette.locator('[aria-selected="true"]')).not.toHaveAttribute('data-row-index', '0');
    await reviewShot(page, '14-palette-file-search');

    // Enter opens the document on Stage 3 with the term marked and scrolled into the viewer
    await palette.getByRole('textbox').fill('"Home address"');
    await expect(palette.getByRole('group', { name: 'Documents' })).toBeVisible();
    await expect(palette.getByRole('group', { name: 'Company records' })).toHaveCount(0);
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/\/practice\/inspect\/GJ-[\d-]+\?doc=doc-\w+&find=/);
    await expect(frame.locator('mark.fp-find').first()).toBeVisible();
    await expect(searchBar).toContainText(/\d+ match/);
    await expect(frame.locator('mark.fp-find').first()).toBeInViewport();
    await reviewShot(page, '14b-search-hit-html');
    expect(await page.evaluate(() => window.scrollY)).toBe(0);

    // Clearing removes the marks; Back returns to where the search started
    await searchBar.getByRole('button', { name: /Clear search highlight/i }).click();
    await expect(page).not.toHaveURL(/find=/);
    await expect(frame.locator('mark.fp-find')).toHaveCount(0);
    await page.goBack();
    await expect(page).toHaveURL(/\/practice\/leads/);

    // A record hit opens that record in the drawer, survives refresh, and Escape closes it
    palette = await openPalette(page, 'lease agreement');
    const recordRow = palette.getByRole('group', { name: 'Company records' }).getByRole('button').first();
    await recordRow.click();
    await expect(page).toHaveURL(/drawer=records&record=.+&recordFind=lease/);
    const drawerMark = page.locator('pre mark[data-search-mark]').first();
    await expect(drawerMark).toBeInViewport();
    await reviewShot(page, '14c-search-hit-record');
    await page.reload();
    await expect(drawerMark).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page).not.toHaveURL(/record/);

    expect(spent).toEqual([]);
    expect(errors).toEqual([]);
  });

  test('15 — Search marks stay separate from evidence highlights in HTML, CSV, PDF and image files', async ({
    page,
  }) => {
    const errors = await attachErrorGuard(page);
    const frame = page.frameLocator('iframe[title]').first();
    const searchBar = page.getByTestId('doc-search-bar');

    // HTML: a term that evidence already highlights keeps both layers
    await page.goto(
      '/practice/inspect/GJ-2025-0010262?doc=doc-15b10ff06aa39e1ec7f1&find=ACCT-606419815288',
    );
    // (the first match sits in a print-only header, so the viewer must pick the first one on screen)
    await expect(frame.locator('mark.fp-find-active')).toBeInViewport();
    await expect(frame.locator('mark.fp-hl-mark:visible').first()).toBeVisible();
    await expect(page.getByText(/highlighted line/i).first()).toBeVisible();
    const onScreen = await frame.locator('mark.fp-find:visible').count();
    await expect(searchBar).toContainText(new RegExp(`${onScreen} match`));
    await reviewShot(page, '15-search-over-evidence');

    // Highlights OFF removes evidence marks only
    await page.getByRole('button', { name: /Highlights ON/i }).click();
    await expect(frame.locator('mark.fp-hl-mark')).toHaveCount(0);
    await expect(frame.locator('mark.fp-find:visible').first()).toBeVisible();
    await page.getByRole('button', { name: /Highlights OFF/i }).click();

    // Picking another document drops the search
    await page.getByText(/purchase_order-10262\.html/i).first().click();
    await expect(page).not.toHaveURL(/find=/);
    await expect(searchBar).toHaveCount(0);

    // CSV: text viewer scrolls to the match
    await page.goto(
      '/practice/inspect/GJ-2025-0010262?doc=doc-0628fd0eb33c24961553&find=GJ-2025-0010418',
    );
    await expect(page.locator('[data-fp-find-idx="0"]')).toBeInViewport();
    await expect(searchBar).toContainText(/\d+ match/);
    await reviewShot(page, '15b-search-csv');

    // PDF original cannot be marked, so the extracted text opens; the next document is an original again
    let palette = await openPalette(page, 'R-IN363730');
    await palette.getByRole('button', { name: /supplier_invoice-28564\.pdf/i }).click();
    await expect(page.locator('[data-fp-find-idx="0"]')).toBeVisible();
    await expect(searchBar).toContainText(/\d+ match/);
    await reviewShot(page, '15c-search-pdf-text');
    const otherHtml = page.getByText(/\.html$/).first();
    await otherHtml.click();
    await expect(page.locator('iframe[title$=".html"]')).toBeVisible();

    // Image: same rule
    palette = await openPalette(page, '"DRIVEWELL CAR RENTAL" R7987094');
    await palette.getByRole('button', { name: /expense_receipt-2721\.3\.jpg/i }).click();
    await expect(page.locator('[data-fp-find-idx="0"]')).toBeVisible();

    // A name-only hit opens the original and adds no search highlight
    palette = await openPalette(page, 'supplier_invoice-28564.pdf');
    await palette.getByRole('button', { name: /supplier_invoice-28564\.pdf/i }).first().click();
    await expect(page).not.toHaveURL(/find=/);
    await expect(page.locator('iframe[title="supplier_invoice-28564.pdf"]')).toBeVisible();

    expect(errors).toEqual([]);
  });
});

test.describe('Full-text file search in a hidden (fresh) session', () => {
  test.beforeEach(async ({ page }) => signIn(page, true));

  test('16 — Hide mode searches only this session’s documents plus free records', async ({ page }) => {
    const errors = await attachErrorGuard(page);
    await page.goto('/practice/leads');
    await expect(page.getByRole('link', { name: /0\/6 confirmed · 0 units/i })).toBeVisible();

    // Empty session: records only
    let palette = await openPalette(page, 'agreement');
    await expect(palette.getByRole('group', { name: 'Company records' })).toBeVisible();
    await expect(palette.getByRole('group', { name: 'Documents' })).toHaveCount(0);
    await expect(palette).toContainText(/documents limited to this session/i);
    await palette.getByRole('textbox').fill('"Home address"');
    await expect(palette.getByRole('status')).toContainText(/this session/i);
    await reviewShot(page, '16-hide-mode-empty-session');

    // Opening a lead from the palette counts its entry, and only that entry becomes searchable
    const { leads } = await (await page.request.get('/api/datasets/practice/leads')).json();
    const lead = leads.find((l: { cached_total_count: number }) => l.cached_total_count > 0);
    await palette.getByRole('textbox').fill(lead.title);
    await expect(palette.locator('[data-row-index="0"]')).toContainText('Inspect');
    await palette.locator('[data-row-index="0"]').click();
    await expect(page).toHaveURL(/\/practice\/inspect\//);
    const entry = new URL(page.url()).pathname.split('/').pop() as string;
    await expect(page.getByRole('link', { name: /0\/6 confirmed · 1 unit$/i })).toBeVisible();

    palette = await openPalette(page, '.html');
    const rows = palette.getByRole('group', { name: 'Documents' }).getByRole('button');
    await expect(rows.first()).toBeVisible();
    for (const row of await rows.all()) {
      await expect(row).toContainText(entry);
      await expect(row).not.toContainText(/\+\d+$/);
    }

    expect(errors).toEqual([]);
  });
});
