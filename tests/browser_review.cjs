// Revisión rápida: aceptar, cambiar clase, borrar, dibujar, marcar vacía y foto mala; el manifiesto se actualiza.
let chromium;
try { ({chromium} = require('/qa/node_modules/playwright')); } catch { ({chromium} = require('playwright')); }
const assert = require('node:assert/strict');

const base = process.env.OBRA_BASE_URL || 'http://127.0.0.1:8000/';
const shot = process.env.OBRA_SCREENSHOT;

(async () => {
  const browser = await chromium.launch({headless: true, args: ['--no-sandbox']});
  const page = await browser.newPage({viewport: {width: 1280, height: 1100}, deviceScaleFactor: shot ? 2 : 1});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(base + '#revision', {waitUntil: 'domcontentloaded'});
  await page.getByRole('heading', {name: 'Revisión rápida'}).waitFor();
  await page.locator('.review-surface img').waitFor();
  await page.waitForFunction(() => { const i = document.querySelector('.review-surface img'); return i && i.complete && i.naturalWidth > 0; });

  // Sin nombre no guarda.
  await page.keyboard.press('Enter');
  await page.getByText('Escribe tu nombre').waitFor();
  await page.getByLabel('Tu nombre').fill('Prueba');
  await page.locator('h1').click();

  const api = async path => (await page.request.get(new URL('api/' + path, base).href)).json();
  const queue = await api('review-queue');
  const batch = await api('review-queue/' + queue.batches[0].id);
  const first = batch.items[0];

  // 1) Cambiar la clase de la primera caja con el teclado y agregar una caja dibujada.
  const labels = page.locator('.review-label');
  const before = await labels.count();
  if (before) {
    await labels.first().dispatchEvent('pointerdown');
    await page.keyboard.press('2');
    await page.getByText('Retroexcavadora', {exact: false}).first().waitFor();
  }
  const surface = await page.locator('.review-surface').boundingBox();
  await page.mouse.move(surface.x + surface.width * .05, surface.y + surface.height * .05);
  await page.mouse.down();
  await page.mouse.move(surface.x + surface.width * .2, surface.y + surface.height * .25, {steps: 4});
  await page.mouse.up();
  await page.waitForFunction(n => document.querySelectorAll('.review-label').length === n, before + 1);
  if (shot) await page.screenshot({path: shot, fullPage: false});
  await page.keyboard.press('Enter');
  await page.locator('.review-strip .done').first().waitFor();
  let saved = (await api('review-queue/' + batch.id)).items.find(i => i.image_id === first.image_id).label;
  assert.equal(saved.status, 'corrected');
  assert.equal(saved.edits.added, 1);
  if (before) assert.equal(saved.edits.reclassified, 1);

  // 2) Borrar todas las cajas y guardar como vacía; 3) marcar la siguiente como foto mala.
  await page.keyboard.press('v');
  await page.waitForFunction(() => document.querySelectorAll('.review-strip .done').length === 2);
  await page.keyboard.press('m');
  await page.waitForFunction(() => document.querySelectorAll('.review-strip .done').length === 3);
  // 4) Aceptar tal cual.
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.querySelectorAll('.review-strip .done').length === 4);

  const statuses = (await api('review-queue/' + batch.id)).items.filter(i => i.label).map(i => i.label.status).sort();
  assert.deepEqual(statuses.filter(s => s === 'bad_photo').length, 1);
  assert.ok(statuses.includes('empty'));
  const manifest = await api('review-queue/manifest.json');
  assert.equal(manifest.summary.images, 3, 'La foto mala no entra al manifiesto.');
  assert.deepEqual(manifest.classes, ['draga', 'retroexcavadora', 'manipulador', 'grúa', 'vagoneta']);
  await page.getByText(/3 fotos etiquetadas en la cola/).waitFor();

  // Volver atrás muestra lo guardado, no la pre-etiqueta.
  await page.locator('.review-strip button').first().click();
  await page.locator('.chip.saved').waitFor();

  // Teléfono: sin desbordes horizontales.
  await page.setViewportSize({width: 390, height: 900});
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(overflow <= 1, 'La revisión no debe desbordar en el teléfono: ' + overflow);
  if (shot) await page.screenshot({path: shot.replace('.png', '-telefono.png'), fullPage: false});

  assert.deepEqual(errors, []);
  await browser.close();
  console.log('browser_review OK');
})().catch(error => { console.error(error); process.exit(1); });
