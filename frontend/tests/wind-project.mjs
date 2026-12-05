import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { confirmProjectType } from './helpers.mjs';

// A wind-turbine project: the rotor run in Rotor creates the version, then the site (System), the power curve and
// energy (Power) and the pitch control through rated (Dynamics).
const browser = await chromium.launch({ executablePath: process.env.NOVA_CHROMIUM_PATH === 'managed' ? undefined : process.env.NOVA_CHROMIUM_PATH || '/usr/bin/chromium',
  headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const shot = (name) => (process.env.NOVA_DEBUG_DIR ? page.screenshot({ path: `${process.env.NOVA_DEBUG_DIR}/${name}.png` }) : null);
  await page.goto(process.env.NOVA_UI_TEST_URL || 'http://127.0.0.1:5174');
  const rail = page.getByRole('navigation', { name: 'Workspaces', exact: true });
  const control = page.getByRole('button', { name: 'New project', exact: true });
  if (!await control.isVisible()) await page.getByRole('button', { name: 'More actions', exact: true }).click();
  await control.click();
  await confirmProjectType(page, 'Wind turbine \\(horizontal');
  await rail.getByRole('button', { name: 'System', exact: true }).click();
  await page.getByText(/run the\s+rotor in the Rotor section/).waitFor();

  await rail.getByRole('button', { name: 'Rotor', exact: true }).click();
  await page.getByRole('button', { name: 'Run simulation', exact: true }).click();
  await page.getByRole('dialog', { name: /^Run / }).getByRole('button', { name: 'Start run', exact: true }).click();
  await page.waitForTimeout(3000);

  await rail.getByRole('button', { name: 'System', exact: true }).click();
  await page.getByRole('button', { name: 'Compute site', exact: true }).click();
  await page.getByText('Mean wind at hub', { exact: true }).waitFor({ timeout: 60000 });
  await shot('wind-system');
  await rail.getByRole('button', { name: 'Power', exact: true }).click();
  await page.getByRole('button', { name: 'Compute power curve', exact: true }).click();
  await page.getByText('Annual energy', { exact: true }).waitFor({ timeout: 60000 });
  await page.getByRole('region', { name: 'Latest run' }).getByText('Energy', { exact: true }).waitFor();
  await page.locator('canvas').first().waitFor();
  await shot('wind-power');
  await page.getByRole('tab', { name: 'Energy', exact: true }).click();
  await page.getByText(/^Energy by wind speed/).first().waitFor();
  // leaving and coming back shows the saved run (and its time)
  await rail.getByRole('button', { name: 'System', exact: true }).click();
  await rail.getByRole('button', { name: 'Power', exact: true }).click();
  await page.getByText('Annual energy', { exact: true }).waitFor({ timeout: 15000 });
  await page.getByRole('button', { name: /^Operating strategy/ }).click();
  await page.getByLabel('Minimum rotor speed', { exact: true }).waitFor();
  await rail.getByRole('button', { name: 'Dynamics', exact: true }).click();
  await page.getByRole('button', { name: 'Simulate', exact: true }).click();
  await page.getByText('Pitch-loop phase margin', { exact: true }).waitFor({ timeout: 120000 });
  await page.getByText('Pitch PI', { exact: true }).waitFor();
  await shot('wind-dynamics');
  await rail.getByRole('button', { name: 'Acoustics', exact: true }).click();
  await page.getByRole('button', { name: 'Compute noise', exact: true }).click();
  await page.getByText('Apparent sound power', { exact: true }).waitFor({ timeout: 60000 });
  await page.getByText(/^Spectrum at /).first().waitFor();
  await shot('wind-acoustics');
  await page.getByRole('button', { name: 'Optimise', exact: true }).click();
  await page.getByText('Design optimiser', { exact: true }).first().waitFor({ timeout: 30000 }).catch(() => page.locator('.react-flow__node').first().waitFor());
  assert.deepEqual(errors, []);
  console.log('wind project journey passed');
} finally {
  await browser.close();
}
