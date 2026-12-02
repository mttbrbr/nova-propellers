import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { confirmProjectType } from './helpers.mjs';

// Rotors workspace (Cp–λ, corrections, VAWT DMST, marine) and block workflows.
const browser = await chromium.launch({ executablePath: process.env.NOVA_CHROMIUM_PATH === 'managed' ? undefined : process.env.NOVA_CHROMIUM_PATH || '/usr/bin/chromium', headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
try {
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto(process.env.NOVA_UI_TEST_URL || 'http://127.0.0.1:5174');
  const rail = page.getByRole('navigation', { name: 'Workspaces' });
  const shot = async (name) => { if (process.env.NOVA_SCREENSHOT_DIR) await page.screenshot({ path: `${process.env.NOVA_SCREENSHOT_DIR}/${name}.png` }); };

  const sheet = page.getByRole('navigation', { name: 'Design stages' });
  // Open a design-sheet section as the active view (a second click on the active one folds it).
  const stages = { getByRole: (_role, { name }) => ({ click: async () => {
    const title = sheet.getByRole('button', { name, exact: true });
    await title.click();
    if (await title.getAttribute('aria-expanded') !== 'true') await title.click();
  } }) };
  const family = (name) => page.getByRole('group', { name: 'Rotor type' }).getByRole('button', { name, exact: true }).click();
  const correctionBoxes = async () => page.getByRole('combobox', { name: /^Correction / }).evaluateAll((items) => items.map((i) => i.getAttribute('aria-label')));

  // The app opens on the Library: start a new project (its type preselects the family; Sizing can still change it).
  const projectAction = async (name) => {
    const control = page.getByRole('button', { name, exact: true });
    if (!await control.isVisible()) await page.getByRole('button', { name: 'More actions', exact: true }).click();
    await control.click();
  };
  // Every rotor family is a project of its own type: create it, open the Rotor section (Sizing) and name it.
  const stamp = Date.now();
  const newProject = async (type, name) => {
    await projectAction('New project');
    await confirmProjectType(page, type);
    // a draft with unsaved changes (e.g. an adopted sweep value) is asked about next: the journey discards it
    const unsaved = page.getByRole('button', { name: 'Discard changes', exact: true });
    if (await unsaved.waitFor({ timeout: 3000 }).then(() => true, () => false)) await unsaved.click();
    await rail.getByRole('button', { name: 'Rotor', exact: true }).click({ timeout: 15000 }).catch(async (error) => {
      await shot(`new-project-${name.replaceAll(' ', '-')}`);
      throw error;
    });
    await stages.getByRole('button', { name: 'Sizing', exact: true }).click();
    await page.getByRole('textbox', { name: 'Project name' }).fill(`${name} ${stamp}`);
  };
  await newProject('Wind turbine \\(horizontal', 'Rotor families HAWT');
  await family('HAWT');
  await page.getByRole('spinbutton', { name: 'Rated power' }).fill('20000');
  await page.getByRole('button', { name: 'Apply to geometry' }).click();
  await page.getByRole('button', { name: /Continue to Geometry/ }).click();
  await page.getByRole('img', { name: /Chord in c\/R/ }).waitFor({ timeout: 30000 });
  await page.getByRole('button', { name: /Continue to Analysis/ }).click();
  assert.deepEqual(await correctionBoxes(), ['Correction tip_loss', 'Correction hub_loss', 'Correction high_induction', 'Correction rotational_augmentation',
    'Correction dynamic_stall']);
  assert.match(await page.getByRole('region', { name: 'Not applicable' }).innerText(), /Compressibility/);
  await page.getByRole('button', { name: 'Run analysis' }).click();
  await page.getByRole('dialog', { name: /^Run / }).getByRole('button', { name: 'Start run', exact: true }).click();
  await page.getByRole('img', { name: 'Power coefficient Cp versus λ' }).waitFor({ timeout: 60000 });
  assert.match(await page.getByRole('region', { name: 'Performance' }).innerText(), /Cp max/);
  await shot('rotors-hawt');

  // Change a correction, run again and compare the two runs of the same simulation.
  await stages.getByRole('button', { name: 'Analysis', exact: true }).click();
  await page.getByRole('combobox', { name: 'Correction tip_loss' }).selectOption('none');
  await page.getByRole('button', { name: 'Run analysis' }).click();
  await page.getByRole('dialog', { name: /^Run / }).getByRole('button', { name: 'Start run', exact: true }).click();
  await page.getByRole('img', { name: 'Power coefficient Cp versus λ' }).waitFor({ timeout: 60000 });
  const compare = page.getByRole('combobox', { name: 'Compare with run' });
  await page.waitForFunction(() => document.querySelector('select[aria-label="Compare with run"]')?.options.length > 1);
  await compare.selectOption({ index: 1 });
  await page.getByText('Compared run').first().waitFor();

  // VAWT: double-multiple streamtube with dynamic stall, in a project of its own.
  await newProject('Wind turbine \\(vertical', 'Rotor families VAWT');
  await stages.getByRole('button', { name: 'Analysis', exact: true }).click();
  assert.ok((await correctionBoxes()).includes('Correction dynamic_stall'));
  await page.getByRole('combobox', { name: 'VAWT method' }).selectOption('double_multiple_streamtube');
  await page.getByRole('combobox', { name: 'Correction dynamic_stall' }).selectOption('gormont_berg');
  await page.getByRole('button', { name: 'Run analysis' }).click();
  await page.getByRole('dialog', { name: /^Run / }).getByRole('button', { name: 'Start run', exact: true }).click();
  await page.getByRole('img', { name: /Blade torque/ }).waitFor({ timeout: 90000 });
  assert.match(await page.getByRole('region', { name: 'Performance' }).innerText(), /Cp – λ/);
  await shot('rotors-vawt');

  // Sweep lens: explore with the single streamtube, refine feasible points with DMST, adopt one value.
  await stages.getByRole('button', { name: 'Sweep', exact: true }).click();
  await page.getByRole('combobox', { name: 'Sweep model' }).selectOption('single_streamtube');
  await page.getByRole('button', { name: 'Run sweep' }).click();
  const sweepTable = page.getByRole('table', { name: 'Sweep results' });
  await sweepTable.waitFor({ timeout: 60000 });
  assert.equal(await sweepTable.getByRole('row').count(), 8);
  await page.getByRole('button', { name: /^Refine \d+ feasible/ }).click();
  await page.getByText('Mean Δ power').waitFor({ timeout: 120000 });
  await sweepTable.getByRole('button', { name: 'Select' }).nth(4).click();
  await page.getByRole('button', { name: 'Adopt 1.2 into the design' }).click();
  await page.locator('#sheet-geometry-summary').filter({ hasText: /^R 1\.2 ·/ }).waitFor();
  // The same study opens as an editable block workflow and runs there.
  await stages.getByRole('button', { name: 'Sweep', exact: true }).click();
  await page.getByRole('button', { name: 'Open as workflow' }).click();
  await page.locator('.react-flow__node', { hasText: 'sweep' }).first().waitFor();
  await page.getByRole('button', { name: 'Run workflow', exact: true }).click();
  await page.getByText(/^succeeded/).first().waitFor({ timeout: 90000 });
  await rail.getByRole('button', { name: 'Rotor', exact: true }).click();

  // Marine propeller: only tip and hub loss apply; open-water diagram and cavitation.
  await newProject('Marine propeller', 'Rotor families marine');
  await page.getByRole('button', { name: 'Apply to geometry' }).click();
  await stages.getByRole('button', { name: 'Analysis', exact: true }).click();
  assert.deepEqual(await correctionBoxes(), ['Correction tip_loss', 'Correction hub_loss']);
  await page.getByRole('button', { name: 'Run analysis' }).click();
  await page.getByRole('dialog', { name: /^Run / }).getByRole('button', { name: 'Start run', exact: true }).click();
  await page.getByRole('region', { name: 'Marine assessment' }).waitFor({ timeout: 60000 });
  assert.ok(await page.getByRole('img', { name: 'Open-water diagram versus J' }).isVisible());
  assert.match(await page.getByRole('region', { name: 'Requirement check' }).innerText(), /Propeller thrust required/);
  await shot('rotors-marine');

  // An air propeller project: the native actuator-disk sizing.
  await newProject('Air propeller', 'Rotor families air');
  await page.getByRole('img', { name: /Ideal actuator disk/ }).waitFor();

  // Block workflows: canvas first. Load the marine template, run, tighten a limit and stop downstream.
  await rail.getByRole('button', { name: 'Workflow', exact: true }).click();
  assert.equal(await page.getByRole('group', { name: 'Workflow type' }).count(), 0);
  await page.getByRole('button', { name: 'Templates', exact: true }).click();
  await page.getByRole('button', { name: /marine/i }).first().click();
  await page.getByRole('button', { name: 'Run workflow', exact: true }).click();
  await page.getByText('hard constraints met').waitFor({ timeout: 60000 });
  assert.match(await page.getByRole('region', { name: 'Run summary' }).innerText(), /Constraints · cavitation/);
  await shot('blocks-marine');

  await page.locator('.react-flow__node', { hasText: 'cavitation' }).click();
  await page.getByRole('button', { name: 'JSON view' }).click();
  await page.getByRole('textbox', { name: 'Block configuration JSON' }).fill(JSON.stringify({
    checks: [{ preset: 'burrill', value: 0.1 }], on_violation: 'stop' }));
  await page.getByRole('button', { name: 'Run workflow', exact: true }).click();
  await page.getByText('constraint violation').first().waitFor({ timeout: 60000 });
  await page.locator('.react-flow__node', { hasText: 'cavitation' }).click();
  assert.match(await page.getByRole('region', { name: 'Block result' }).innerText(), /violated/);
  // Dragging the canvas closes the settings card.
  const pane = await page.locator('.react-flow__pane').boundingBox();
  await page.mouse.move(pane.x + pane.width / 2, pane.y + pane.height - 120); await page.mouse.down(); await page.mouse.move(pane.x + pane.width / 2 + 80, pane.y + pane.height - 150, { steps: 4 }); await page.mouse.up();
  assert.equal(await page.getByRole('button', { name: 'Close settings' }).count(), 0);

  // Save the workflow, then add a general block with the double-click search.
  await page.getByRole('textbox', { name: 'Workflow name' }).fill('Browser block workflow');
  await page.getByRole('button', { name: 'Save workflow', exact: true }).click();
  await page.getByText('Saved revision 1').waitFor();
  await page.mouse.dblclick(pane.x + pane.width / 2, pane.y + pane.height - 120);
  await page.getByRole('textbox', { name: 'Search blocks' }).fill('expression');
  await page.keyboard.press('Enter');
  assert.ok(await page.locator('.react-flow__node', { hasText: 'expression_1' }).isVisible());
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'Validate' }).click();
  await page.getByRole('alert').filter({ hasText: 'Unconnected required input: expression_1.values' }).waitFor();
  // Templates: the saved workflow is offered as a template.
  await page.getByRole('button', { name: 'Templates', exact: true }).click();
  await page.getByRole('button', { name: /Browser block workflow/ }).first().waitFor();
  assert.deepEqual(errors, []);
  console.log('Rotors and block workflow journey passed');
} finally {
  await browser.close();
}
