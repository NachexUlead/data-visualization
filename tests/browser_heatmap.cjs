// Verify the land-use heatmap: image, figures, date range, class filter and PNG download.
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
  await page.goto(new URL('#analisis', base).href, {waitUntil: 'domcontentloaded'});
  const panel = page.locator('section.heatmap');
  await panel.getByRole('heading', {name: 'Mapa de calor de maquinaria'}).waitFor();
  const img = panel.locator('.heatmap-figure img');
  await page.waitForFunction(() => {
    const el = document.querySelector('.heatmap-figure img');
    return el && el.complete && el.naturalWidth > 0;
  });
  const caption = panel.locator('figcaption');
  await caption.getByText(/fotos procesadas/).waitFor();
  const all = await (await page.request.get(new URL('api/heatmap', base).href)).json();
  assert.ok(all.summary.peak_photos > 0, 'El mapa debe tener celdas ocupadas.');

  // Narrow to two days and only dragas: the image URL and figures follow.
  await panel.getByLabel('Desde').fill('2026-03-02');
  await panel.getByLabel('Hasta').fill('2026-03-03');
  await panel.getByLabel('Desde').dispatchEvent('change');
  await panel.getByLabel('Hasta').dispatchEvent('change');
  await panel.getByLabel('Máquinas').selectOption('draga');
  await caption.getByText(/^\s*10 fotos procesadas, 8 con dragas/).waitFor();
  const src = await img.getAttribute('src');
  assert.match(src, /date_from=2026-03-02/);
  assert.match(src, /classes=draga/);
  const png = await page.request.get(new URL(src.replace(/^\//, ''), base).href);
  assert.equal(png.headers()['content-type'], 'image/png');

  // Counting filtered boxes adds the road vagonetas back.
  await panel.getByLabel('Máquinas').selectOption('');
  await panel.getByLabel('Contar también lo filtrado').check();
  await caption.getByText(/10 con dragas o vagonetas/).waitFor();
  await panel.getByLabel('Contar también lo filtrado').uncheck();
  await panel.getByLabel('Desde').fill('');
  await panel.getByLabel('Desde').dispatchEvent('change');
  await panel.getByLabel('Hasta').fill('');
  await panel.getByLabel('Hasta').dispatchEvent('change');
  await caption.getByText(/^\s*50 fotos procesadas/).waitFor();
  await page.waitForFunction(() => { const el = document.querySelector('.heatmap-figure img'); return el && el.complete && !el.classList.contains('loading'); });

  // The background photo link opens that capture in the viewer.
  await caption.getByRole('button', {name: /foto del/}).click();
  await page.locator('.viewer').waitFor();

  if (shot) await panel.screenshot({path: shot});
  await page.setViewportSize({width: 390, height: 900});
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= 390), 'Sin desplazamiento horizontal en el teléfono.');
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('Mapa de calor: OK');
})().catch(error => { console.error(error); process.exit(1); });
