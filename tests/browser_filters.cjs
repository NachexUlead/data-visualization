// Verify that the viewer hides filtered detections, explains why and can show them all.
let chromium;
try { ({chromium} = require('/qa/node_modules/playwright')); } catch { ({chromium} = require('playwright')); }
const assert = require('node:assert/strict');

const base = process.env.OBRA_BASE_URL || 'http://127.0.0.1:8000/';
const shot = process.env.OBRA_SCREENSHOT;

(async () => {
  const browser = await chromium.launch({headless: true, args: ['--no-sandbox']});
  const page = await browser.newPage({viewport: {width: 1280, height: 1000}, deviceScaleFactor: shot ? 2 : 1});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(base, {waitUntil: 'domcontentloaded'});
  const state = await (await page.request.get(new URL('api/timeline', base).href)).json();
  assert.equal(state.detection.filters.configured, true, 'La colección necesita detection_filters.');

  // Second capture: a van on the road (outside the zone) and a lone draga.
  await page.getByRole('button', {name: /Ver captura 2/}).click();
  await page.locator('.image-surface img:not(.pending-image)').waitFor();
  const status = page.locator('.detection-status');
  await status.getByText('2 detecciones filtradas').waitFor();
  assert.equal(await page.locator('.detection-box').count(), 0);
  assert.equal(await page.locator('.zone-outline').count(), 0);

  await page.getByLabel('Ver también lo filtrado').check();
  await page.waitForFunction(() => document.querySelectorAll('.detection-box.filtered').length === 2);
  assert.equal(await page.locator('.zone-outline').count(), 1);
  await status.getByText(/fuera de la zona de obra de la vista «calzada»/).waitFor();
  await status.getByText(/Solo aparece en esta foto/).waitFor();
  assert.match(await page.locator('.box-label.filtered').first().textContent(), /fuera de zona|foto aislada/);

  // The timeline counts only what survived, and can include everything on request.
  await page.getByRole('link', {name: 'Análisis', exact: true}).click();
  const note = page.locator('.activity-filter-note');
  await note.getByText(/Sin las detecciones filtradas/).waitFor();
  await page.getByLabel('Incluir lo filtrado').check();
  await note.getByText(/Incluye las detecciones filtradas/).waitFor();
  assert.match(await page.locator('.activity').getByRole('link', {name: 'Descargar CSV'}).getAttribute('href'), /include_filtered=true/);
  await page.getByLabel('Incluir lo filtrado').uncheck();
  await note.getByText(/Sin las detecciones filtradas/).waitFor();
  if (shot) {
    await page.getByRole('link', {name: 'Fotos', exact: true}).click();
    await page.locator('.viewer').waitFor();
    await page.screenshot({path: shot, fullPage: true});
  }

  await page.setViewportSize({width: 390, height: 900});
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= 390), 'Sin desplazamiento horizontal de la página.');
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('Filtro de detecciones verificado en el visor y la línea de tiempo.');
})().catch(error => { console.error(error); process.exit(1); });
