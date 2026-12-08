// Verify «Comparar dos fechas»: same-view pairs, slider and side by side, per-view 180° turn,
// shareable link, in Maquinaria and in the registro. Run against tests/browser_compare_fixture.py.
let chromium;
try { ({chromium} = require('/qa/node_modules/playwright')); } catch { ({chromium} = require('playwright')); }
const assert = require('node:assert/strict');

const root = process.env.OBRA_BASE_URL || 'http://127.0.0.1:8000/';
const shots = process.env.OBRA_SCREENSHOT_DIR;

async function expectRotated(page, count, message) {
  await page.waitForFunction(n => document.querySelectorAll('.compare img.rotated').length === n, count, {timeout: 3000})
    .catch(async () => assert.equal(await page.locator('.compare img.rotated').count(), count, message));
}

(async () => {
  const browser = await chromium.launch({headless: true, args: ['--no-sandbox']});
  const context = await browser.newContext({viewport: {width: 1280, height: 1000}, deviceScaleFactor: shots ? 2 : 1});
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));

  // Maquinaria: two detection-filter views, «norte» is mounted upside down.
  await page.goto(new URL('?coleccion=maquinaria#comparar', root).href, {waitUntil: 'domcontentloaded'});
  const compare = page.locator('section.compare');
  await compare.waitFor();
  const view = page.getByLabel('Vista a comparar');
  assert.deepEqual(await view.locator('option').allTextContents(), ['Cámara norte (montada al revés) (6)', 'Cámara sur (6)']);
  await view.selectOption({label: 'Cámara norte (montada al revés) (6)'});
  // Default pair: first and last date of the view, at the same hour; oldest on the left.
  assert.equal(await page.getByLabel('Primera fecha').inputValue(), '2026-03-02');
  assert.equal(await page.getByLabel('Segunda fecha').inputValue(), '2026-03-30');
  assert.equal(await page.getByLabel('Primera hora').locator('option:checked').textContent(), '08:00');
  assert.equal(await page.getByLabel('Segunda hora').locator('option:checked').textContent(), '08:00');
  await compare.getByText('Pasaron 28 días (unas 4 semanas) entre las dos fotos.').waitFor();
  await compare.getByText('Antes · 02/03/2026 08:00').waitFor();
  await compare.getByText('Después · 30/03/2026 08:00').waitFor();

  // Changing a date keeps the closest hour of the day.
  await page.getByLabel('Segunda hora').selectOption({label: '14:00'});
  await page.getByLabel('Segunda fecha').selectOption('2026-03-16');
  assert.equal(await page.getByLabel('Segunda hora').locator('option:checked').textContent(), '14:00');
  await compare.getByText('Pasaron 14 días (unas 2 semanas) entre las dos fotos.').waitFor();
  // Picking the later photo as «primera» still shows the older one as «Antes».
  await page.getByLabel('Primera fecha').selectOption('2026-03-30');
  await compare.getByText(/^Antes · 16\/03\/2026/).waitFor();

  // Slider: keyboard/range and pointer drag move the cut.
  const slider = compare.locator('.compare-slider');
  await page.getByLabel('Mover el corte entre antes y después').fill('20');
  assert.match(await slider.getAttribute('style'), /--split:\s*20%/);
  const box = await slider.boundingBox();
  await page.mouse.move(box.x + box.width * 0.75, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.70, box.y + box.height / 2);
  await page.mouse.up();
  assert.match(await slider.getAttribute('style'), /--split:\s*70%/);

  // The 180° turn belongs to the view: turn «norte», «sur» stays upright, «norte» keeps it after reload.
  await expectRotated(page, 0);
  await compare.getByRole('button', {name: 'Girar esta vista 180°'}).click();
  await expectRotated(page, 2);
  if (shots) {
    await page.getByLabel('Primera fecha').selectOption('2026-03-02');
    await page.getByLabel('Segunda fecha').selectOption('2026-03-30');
    await page.getByLabel('Mover el corte entre antes y después').fill('50');
    await compare.getByText('Pasaron 28 días (unas 4 semanas) entre las dos fotos.').waitFor();
    await page.waitForTimeout(300);
    await compare.screenshot({path: `${shots}/comparar-deslizador.png`});
  }
  await view.selectOption({label: 'Cámara sur (6)'});
  await expectRotated(page, 0);
  await view.selectOption({label: 'Cámara norte (montada al revés) (6)'});
  await expectRotated(page, 2);

  // Side by side with the kept detections, drawn on the turned photo.
  await compare.getByRole('button', {name: 'Lado a lado'}).click();
  await compare.locator('image-panel').nth(1).waitFor();
  assert.equal(await compare.locator('image-panel').count(), 2);
  await page.waitForFunction(() => document.querySelectorAll('.compare .detection-box').length === 2);
  const x = +(await compare.locator('.detection-box').first().getAttribute('x'));
  assert.ok(Math.abs(x - 40) < 1, `La caja debe quedar en la esquina girada (x=${x}).`);
  if (shots) await compare.screenshot({path: `${shots}/comparar-lado-a-lado.png`});
  await compare.getByLabel('Mostrar detecciones').uncheck();
  await page.waitForFunction(() => !document.querySelector('.compare .detection-box'));

  // From the viewer: «Comparar con otra fecha» starts with the photo on screen.
  await page.getByRole('link', {name: 'Detección de maquinaria', exact: true}).click();
  await page.getByRole('button', {name: /norte\/20260316-140000/}).click();
  await page.locator('.viewer .image-caption span', {hasText: 'norte/20260316-140000'}).waitFor();
  const shown = await page.locator('.viewer .image-caption span').textContent();
  await page.getByRole('button', {name: 'Comparar con otra fecha'}).click();
  await compare.waitFor();
  const state = await (await page.request.get(new URL('api/deteccion/timeline', root).href)).json();
  const shownId = state.inventory.entries.find(e => e.path === shown).id;
  await page.waitForFunction(id => document.querySelector('[aria-label="Primera hora"]')?.value === id, shownId, {timeout: 3000});
  assert.equal(await page.getByLabel('Vista a comparar').inputValue(), 'vista:norte');

  // A shareable link opens the same comparison.
  await compare.getByRole('button', {name: 'Copiar enlace a esta comparación'}).click();
  await compare.getByRole('button', {name: 'Enlace copiado'}).waitFor();
  const link = page.url();
  assert.match(link, /#comparar=/);
  const pair = [await page.getByLabel('Primera hora').inputValue(), await page.getByLabel('Segunda hora').inputValue()];
  const other = await context.newPage();
  await other.goto(link, {waitUntil: 'domcontentloaded'});
  await other.locator('section.compare').waitFor();
  assert.deepEqual([await other.getByLabel('Primera hora').inputValue(), await other.getByLabel('Segunda hora').inputValue()], pair);
  await expectRotated(other, 2, 'El giro de la vista se recuerda al recargar.');
  await other.close();

  // Phone width: no horizontal scroll, pickers stacked.
  await page.setViewportSize({width: 390, height: 900});
  await compare.getByRole('button', {name: 'Deslizador'}).click();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= 390), 'Sin desplazamiento horizontal de la página.');
  if (shots) await compare.screenshot({path: `${shots}/comparar-telefono.png`});
  await page.setViewportSize({width: 1280, height: 1000});

  // Registro: no detection, so the view is the camera folder.
  await page.goto(new URL('#comparar', root).href, {waitUntil: 'domcontentloaded'});
  await compare.waitFor();
  assert.deepEqual(await page.getByLabel('Vista a comparar').locator('option').allTextContents(), ['camara-a (6)', 'camara-b (6)']);
  await compare.getByText('Pasaron 28 días (unas 4 semanas) entre las dos fotos.').waitFor();
  await expectRotated(page, 0, 'El giro de Maquinaria no se aplica al registro.');
  await compare.locator('.compare-slider img').nth(1).waitFor({state: 'attached'});

  // Multiple tracking days retain their filter without introducing a dropdown.
  await page.route('**/api/deteccion/unidades', route => route.fulfill({json: {
    confirmed: [], probable: [], tracks: ['2026-03-02', '2026-03-16'].map(date => {
      const entry = state.inventory.entries.find(e => e.captured_date === date);
      const member = {image_id: entry.id, detection_id: '0'};
      return {id: date, camera: 'norte', start: date + 'T08:00', end: date + 'T08:05', photos: 2,
        unit_ids: [], cover: member, first: member};
    }),
  }}));
  await page.getByRole('link', {name: 'Detección de maquinaria'}).click();
  const trackingDays = page.getByRole('group', {name: 'Día de las estancias'});
  await trackingDays.getByRole('button', {name: '16/03/2026'}).click();
  await page.locator('.track-list li').filter({hasText: '02/03/2026'}).waitFor({state: 'detached'});
  assert.equal(await page.locator('.track-list li').count(), 1);
  assert.equal(await page.getByRole('combobox').count(), 0);

  assert.deepEqual(errors, []);
  await browser.close();
  console.log('Comparar dos fechas verificado en Maquinaria y en el registro.');
})().catch(error => { console.error(error); process.exit(1); });
