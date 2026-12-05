import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { confirmProjectType } from './helpers.mjs';

// A drone project: type chosen at creation, its own sections in the rail, the propeller designed in the Propeller
// section and used by the Vehicle (performance) and Control (closed-loop flight) sections.
const browser = await chromium.launch({ executablePath: process.env.NOVA_CHROMIUM_PATH === 'managed' ? undefined : process.env.NOVA_CHROMIUM_PATH || '/usr/bin/chromium',
  headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto(process.env.NOVA_UI_TEST_URL || 'http://127.0.0.1:5174');
  const rail = page.getByRole('navigation', { name: 'Workspaces', exact: true });
  const shot = (name) => (process.env.NOVA_DEBUG_DIR ? page.screenshot({ path: `${process.env.NOVA_DEBUG_DIR}/${name}.png` }) : null);
  const projectAction = async (name) => {
    const control = page.getByRole('button', { name, exact: true });
    if (!await control.isVisible()) await page.getByRole('button', { name: 'More actions', exact: true }).click();
    await control.click();
  };
  await projectAction('New project');
  await page.getByRole('dialog', { name: 'What are you designing?' }).getByRole('button', { name: /^Drone/ }).click();
  await shot('drone-type');
  await confirmProjectType(page, 'Drone');
  for (const name of ['System', 'Rotor', 'Power', 'Structure', 'Dynamics', 'Acoustics', 'Workflow']) {
    await rail.getByRole('button', { name, exact: true }).waitFor();
  }
  assert.equal(await rail.getByRole('button', { name: 'Vehicle', exact: true }).count(), 0);  // same sections for every type
  await page.getByText('save the project', { exact: false }).waitFor();

  // the first run of the propeller creates the project version
  await rail.getByRole('button', { name: 'Rotor', exact: true }).click();
  await page.getByLabel('Project name', { exact: true }).fill('Drone browser project');
  await page.getByRole('navigation', { name: /^(Design stages|Workspaces)$/ }).first().getByRole('button', { name: 'Analysis', exact: true }).click()
    .catch(() => page.getByRole('button', { name: 'Analysis', exact: true }).first().click());
  await page.getByRole('button', { name: 'Use synthetic demonstration', exact: true }).click();
  await page.getByRole('button', { name: 'Run simulation', exact: true }).click();
  await page.getByRole('dialog', { name: /^Run / }).getByRole('button', { name: 'Start run', exact: true }).click();
  await page.getByRole('button', { name: 'Export CSV', exact: true }).waitFor({ timeout: 60000 });

  await rail.getByRole('button', { name: 'System', exact: true }).click();
  await page.getByText(/propeller Ø \d+ mm/).first().waitFor();
  await page.getByRole('button', { name: 'Compute performance', exact: true }).click();
  await page.getByText('Hover endurance', { exact: true }).waitFor({ timeout: 90000 });
  await page.getByText('Control authority at hover', { exact: true }).waitFor();
  await page.getByText('Rotor failure tolerance', { exact: true }).waitFor();
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export to Gazebo (SDF)', exact: true }).click();
  assert.equal((await download).suggestedFilename(), 'nova_drone.sdf');
  await shot('drone-vehicle');
  await page.getByRole('tab', { name: 'Aerodynamics', exact: true }).click();
  await page.getByText('Vortex-ring state, vertical', { exact: true }).waitFor();
  await page.getByText(/^Extra downwash per rotor at /).waitFor();
  await shot('drone-aerodynamics');
  await page.getByRole('button', { name: 'Wing (VTOL)', exact: true }).click();
  await page.getByRole('group', { name: 'Wing', exact: true }).getByRole('button', { name: 'Quadplane', exact: true }).click();
  await page.getByRole('button', { name: 'Compute performance', exact: true }).click();
  await page.getByRole('tab', { name: 'Cruise (wing)', exact: true }).click();
  await page.getByText('Mission range', { exact: true }).waitFor({ timeout: 90000 });
  await shot('drone-cruise');

  // runs are saved: leaving the page and coming back shows the last result without computing again
  await rail.getByRole('button', { name: 'Acoustics', exact: true }).click();
  await rail.getByRole('button', { name: 'System', exact: true }).click();
  await page.getByRole('tab', { name: 'Cruise (wing)', exact: true }).click();
  await page.getByText('Mission range', { exact: true }).waitFor({ timeout: 15000 });

  await rail.getByRole('button', { name: 'Structure', exact: true }).click();
  await page.getByRole('button', { name: 'Compute frame', exact: true }).click();
  await page.getByText(/^Campbell diagram/).first().waitFor({ timeout: 90000 });
  await page.getByText('Modes in a rotor band', { exact: true }).waitFor();
  await shot('drone-structure');

  await rail.getByRole('button', { name: 'Power', exact: true }).click();
  await page.getByLabel('Kv', { exact: true }).waitFor();

  // Optimise from the section, run the workflow, apply the optimum: back in Power the battery has the optimised capacity
  await page.getByRole('button', { name: 'Optimise', exact: true }).click();
  await page.getByRole('button', { name: 'Run workflow', exact: true }).click();
  const apply = page.getByRole('button', { name: 'Apply optimum to Drone', exact: true });
  await apply.waitFor({ timeout: 180000 });
  await page.getByRole('region', { name: 'Optimisation advice' }).getByText(/^Change /).first().waitFor();
  await shot('drone-optimum-advice');
  // leaving the workflow and coming back keeps it and its result
  await rail.getByRole('button', { name: 'Acoustics', exact: true }).click();
  await page.getByRole('region', { name: 'Kept optimisation' }).getByText('Open in workflow', { exact: true }).waitFor({ timeout: 30000 });  // kept in the section too
  await page.getByRole('region', { name: 'Kept optimisation' }).getByRole('button', { name: 'Open in workflow', exact: true }).click();
  await apply.waitFor({ timeout: 15000 });
  const applied = page.waitForResponse((r) => r.url().endsWith('/drone/apply') && r.request().method() === 'POST');
  await apply.click();
  const optimum = await (await applied).json();
  assert.ok(optimum.applied.includes('battery.capacity_mah'), JSON.stringify(optimum.applied));
  await page.getByLabel('Kv', { exact: true }).waitFor({ timeout: 30000 });
  await page.getByRole('button', { name: /^Battery/ }).first().click();
  assert.equal(Number(await page.getByLabel('Capacity', { exact: true }).inputValue()).toFixed(0), optimum.config.battery.capacity_mah.toFixed(0));
  assert.equal(await page.getByRole('region', { name: 'Kept optimisation' }).count(), 0);  // applied: the card goes
  await shot('drone-optimum-applied');

  await rail.getByRole('button', { name: 'Dynamics', exact: true }).click();
  await page.getByRole('button', { name: /^Scenario/ }).click();
  await page.getByLabel('Duration', { exact: true }).fill('3');
  await page.getByLabel('Duration', { exact: true }).blur();
  await page.getByRole('button', { name: 'Simulate', exact: true }).click();
  await page.getByText('Roll rate phase margin', { exact: true }).waitFor({ timeout: 120000 }).catch(async (error) => {
    if (process.env.NOVA_DEBUG_DIR) await page.screenshot({ path: `${process.env.NOVA_DEBUG_DIR}/drone-control.png` });
    throw new Error(`${error.message}\n${(await page.locator('main').innerText()).slice(0, 600)}`);
  });
  await page.getByRole('button', { name: 'Architecture', exact: true }).click();
  await page.getByRole('group', { name: 'Controller architecture' }).getByRole('button', { name: 'LQR', exact: true }).click();
  await page.getByLabel('Also fly the PID cascade and compare').check();
  await page.getByRole('button', { name: 'Simulate', exact: true }).click();
  await page.getByText(/^Same scenario, both architectures/).waitFor({ timeout: 120000 });
  await page.getByText('Roll input phase margin', { exact: true }).waitFor();
  await shot('drone-control');

  // waypoint scenario: the default square, flown through the reference model with speed feed-forward
  await page.getByRole('button', { name: 'Scenario', exact: true }).click();
  await page.getByRole('group', { name: 'Scenario', exact: true }).getByRole('button', { name: 'Waypoints', exact: true }).click();
  await page.getByLabel('t s 5', { exact: true }).waitFor();
  await page.getByLabel('Duration', { exact: true }).fill('18');
  await page.getByLabel('Duration', { exact: true }).blur();
  await page.getByRole('button', { name: 'Simulate', exact: true }).click();
  await page.getByText('Tracking error (RMS)', { exact: true }).first().waitFor({ timeout: 180000 });
  await page.getByText(/^Ground track \(north against east\)/).first().waitFor();
  await shot('drone-waypoints');
  await rail.getByRole('button', { name: 'Acoustics', exact: true }).click();
  await page.getByRole('button', { name: 'Compute noise', exact: true }).click();
  await page.getByText('Straight below', { exact: true }).waitFor({ timeout: 60000 });
  await page.getByText(/^Level against distance/).first().waitFor();
  await shot('drone-acoustics');
  assert.deepEqual(errors, []);
  console.log('drone project journey passed');
} finally {
  await browser.close();
}
