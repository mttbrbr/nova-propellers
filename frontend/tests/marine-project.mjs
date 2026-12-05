import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { confirmProjectType } from './helpers.mjs';

// A marine project: the same seven sections as every type; the propeller run in Rotor creates the version, then the
// hull (System), the propulsion with the B-series comparison and the optimisation workflow (Power), the wake (Dynamics).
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
  await confirmProjectType(page, 'Marine propeller');
  for (const name of ['System', 'Rotor', 'Power', 'Structure', 'Dynamics', 'Acoustics', 'Workflow']) await rail.getByRole('button', { name, exact: true }).waitFor();
  await page.getByText(/run the propeller\s+in the Rotor section/).waitFor();

  await rail.getByRole('button', { name: 'Rotor', exact: true }).click();
  await page.getByRole('button', { name: 'Run simulation', exact: true }).click();
  await page.getByRole('dialog', { name: /^Run / }).getByRole('button', { name: 'Start run', exact: true }).click();
  await page.waitForTimeout(3000);

  await rail.getByRole('button', { name: 'System', exact: true }).click();
  await page.getByRole('button', { name: 'Add a point', exact: true }).waitFor({ timeout: 30000 });
  await shot('marine-system');
  await rail.getByRole('button', { name: 'Power', exact: true }).click();
  await page.getByRole('button', { name: 'Compute propulsion', exact: true }).click();
  await page.getByText('Top speed (trial)', { exact: true }).waitFor({ timeout: 60000 });
  await page.getByRole('region', { name: 'Latest run' }).getByText('Top speed', { exact: true }).waitFor();
  await page.getByRole('img', { name: '3-D view of the propeller' }).or(page.locator('canvas')).first().waitFor();
  await shot('marine-power');
  await page.getByRole('tab', { name: 'Open water', exact: true }).click();
  await page.getByText(/^Open water: B-series/).waitFor();
  await page.getByRole('tab', { name: 'Speed–power', exact: true }).click();
  await page.getByRole('button', { name: 'Optimise', exact: true }).click();
  await page.getByText('Design optimiser', { exact: true }).first().waitFor({ timeout: 30000 });  // the section, as a workflow
  await page.getByRole('button', { name: 'Run workflow', exact: true }).click();
  await page.getByRole('button', { name: 'Apply optimum to Marine', exact: true }).waitFor({ timeout: 240000 });
  await shot('marine-optimise');
  // the optimisation is kept in the section it came from: back in Power, its card applies the optimum
  await rail.getByRole('button', { name: 'Power', exact: true }).click();
  const kept = page.getByRole('region', { name: 'Kept optimisation' });
  await kept.waitFor({ timeout: 30000 });
  await shot('marine-kept-optimisation');
  const applied = page.waitForResponse((r) => r.url().endsWith('/marine/apply') && r.request().method() === 'POST');
  await kept.getByRole('button', { name: 'Apply', exact: true }).click();
  assert.equal((await applied).status(), 200);
  await kept.waitFor({ state: 'detached', timeout: 30000 });
  // the lifting line (finite blades, helical wake) on the same page
  await rail.getByRole('button', { name: 'Power', exact: true }).click();
  await page.getByRole('group', { name: 'Propeller model', exact: true }).getByRole('button', { name: 'Lifting line', exact: true }).click();
  await page.getByRole('button', { name: 'Compute propulsion', exact: true }).click();
  await page.getByText(/propeller lifting line/).first().waitFor({ timeout: 120000 });

  await rail.getByRole('button', { name: 'Dynamics', exact: true }).click();
  await page.getByRole('button', { name: 'Analyse in the wake', exact: true }).click();
  await page.getByText('Blade-rate thrust', { exact: true }).waitFor({ timeout: 60000 });
  await shot('marine-dynamics');
  await page.getByRole('button', { name: /^Model around the revolution/ }).click();
  await page.getByRole('group', { name: 'Unsteady model', exact: true }).getByRole('button', { name: 'Sears lag', exact: true }).click();
  await page.getByRole('button', { name: 'Analyse in the wake', exact: true }).click();
  await page.getByText(/\|S\| /).waitFor({ timeout: 60000 });

  // underwater radiated noise: tones, cavitation, ICES limit; a shallow shaft and thicker blades make the propeller cavitate
  await rail.getByRole('button', { name: 'Acoustics', exact: true }).click();
  await page.getByRole('button', { name: 'Compute noise', exact: true }).click();
  await page.getByText('Source level', { exact: true }).waitFor({ timeout: 60000 });
  await page.getByText(/^Source spectrum in decidecade bands/).first().waitFor();
  await page.getByText(/^Blade-rate tone ×1/).waitFor();
  await page.getByLabel('Shaft immersion', { exact: true }).fill('2.2');
  await page.getByLabel('Shaft immersion', { exact: true }).blur();
  await page.getByRole('button', { name: /^Blade and cavitation/ }).click();
  await page.getByLabel('Thickness t/c', { exact: true }).fill('0.12');
  await page.getByLabel('Thickness t/c', { exact: true }).blur();
  await page.getByRole('button', { name: 'Compute noise', exact: true }).click();
  await page.getByText(/^over \d/).first().waitFor({ timeout: 60000 });
  await shot('marine-acoustics');
  await page.getByRole('tab', { name: 'Cavitation around the revolution', exact: true }).click();
  await page.getByText(/^Where the blades cavitate/).first().waitFor();
  await shot('marine-acoustics-cavitation');
  assert.deepEqual(errors, []);
  console.log('marine project journey passed');
} finally {
  await browser.close();
}
