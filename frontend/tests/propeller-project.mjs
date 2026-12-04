import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { confirmProjectType } from './helpers.mjs';

// An air-propeller project: the blade designed and run in Rotor creates the version, then the requirements (System),
// the motor map (Power), the installation at an angle to the flow (Dynamics) and its noise (Acoustics).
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
  await confirmProjectType(page, 'Air propeller');

  await rail.getByRole('button', { name: 'Rotor', exact: true }).click();
  const sheet = page.getByRole('navigation', { name: 'Design stages' });
  await sheet.getByRole('button', { name: 'Analysis', exact: true }).click().catch(() => page.getByRole('button', { name: 'Analysis', exact: true }).first().click());
  await page.getByRole('button', { name: 'Use synthetic demonstration', exact: true }).click();
  await page.getByRole('button', { name: 'Run simulation', exact: true }).click();
  await page.getByRole('dialog', { name: /^Run / }).getByRole('button', { name: 'Start run', exact: true }).click();
  await page.getByRole('button', { name: 'Export CSV', exact: true }).waitFor({ timeout: 60000 });

  await rail.getByRole('button', { name: 'System', exact: true }).click();
  await page.getByRole('button', { name: 'Check requirements', exact: true }).click();
  await page.getByText('Points met', { exact: true }).waitFor({ timeout: 60000 });
  await shot('propeller-system');
  await rail.getByRole('button', { name: 'Power', exact: true }).click();
  await page.getByRole('button', { name: 'Compute motor map', exact: true }).click();
  await page.getByText(/^Thrust against current/).first().waitFor({ timeout: 60000 });
  await rail.getByRole('button', { name: 'Dynamics', exact: true }).click();
  await page.getByRole('button', { name: 'Solve installation', exact: true }).click();
  await page.getByText('Blade thrust, once per revolution', { exact: true }).waitFor({ timeout: 60000 });
  await shot('propeller-dynamics');
  await rail.getByRole('button', { name: 'Acoustics', exact: true }).click();
  await page.getByRole('button', { name: 'Compute noise', exact: true }).click();
  await page.getByText('Noise, loudest direction', { exact: true }).waitFor({ timeout: 60000 });
  await page.getByText(/^Spectrum at /).first().waitFor({ timeout: 10000 });
  await shot('propeller-acoustics');
  assert.deepEqual(errors, []);
  console.log('propeller project journey passed');
} finally {
  await browser.close();
}
