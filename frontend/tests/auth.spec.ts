import { expect, test } from '@playwright/test';

test.describe('Central Auditor OAuth Login Gate', () => {
  test('blocks unauthenticated users, supports bottom-left dev skip auth, and signs out cleanly', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(`pageerror: ${err.message}`));

    // Visiting a protected deep link shows the Central Auditor Login Gate instead of workbench content
    await page.goto('/practice/leads');
    await expect(page.getByText(/Vonage OAuth · Central Auditor Gate/i)).toBeVisible();
    await expect(page.getByLabel(/Auditor Full Name/i)).toBeVisible();
    await expect(page.getByLabel(/Phone Number/i)).toBeVisible();
    await expect(page.getByRole('button', { name: /Continue with Vonage 2FA/i })).toBeVisible();

    // Workbench heading must not be rendered while unauthenticated
    await expect(page.getByRole('button', { name: /To Review/i })).toHaveCount(0);

    // Bottom-left dev side door button is visible and positioned at bottom-left
    const skipBtn = page.getByTestId('dev-skip-auth');
    await expect(skipBtn).toBeVisible();
    const box = await skipBtn.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x).toBeLessThan(120);
    expect(box!.y).toBeGreaterThan(700);

    // Clicking Skip auth unlocks the workbench as an Auditor
    await skipBtn.click();
    await expect(page.getByRole('button', { name: /Sign out/i })).toBeVisible();
    await expect(page.getByText('Dev Auditor')).toBeVisible();

    // Reloading preserves the HttpOnly session cookie
    await page.reload();
    await expect(page.getByRole('button', { name: /Sign out/i })).toBeVisible();

    // Signing out returns immediately to the Login Gate
    await page.getByRole('button', { name: /Sign out/i }).click();
    await expect(page.getByText(/Vonage OAuth · Central Auditor Gate/i)).toBeVisible();

    expect(errors).toEqual([]);
  });
});
