// Verify the timelapse export: plan figures, options, background job, download and delete.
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
  await page.goto(new URL('#exportar', base).href, {waitUntil: 'domcontentloaded'});
  const panel = page.locator('section.timelapse');
  await panel.getByRole('heading', {name: 'Video timelapse'}).waitFor();
  const frames = panel.locator('.activity-card').first();
  // 48 fotos de día de 56: las 8 de las 22 h quedan fuera.
  await frames.getByText(/^\s*48\s+de 56/).waitFor();
  await panel.getByText(/8 de noche o fuera del horario diurno/).waitFor();

  // Espaciado de 3 h: 06, 10 y 14 h de cada día (más la de las 16 h si cae a 2 h no entra).
  await panel.getByLabel('Espaciado entre fotos').selectOption('180');
  await frames.getByText(/^\s*24\s+de 56/).waitFor();
  await panel.getByLabel('Espaciado entre fotos').selectOption('0');
  await frames.getByText(/^\s*48\s+de 56/).waitFor();
  await panel.getByLabel('Incluir fotos de noche').check();
  await frames.getByText(/^\s*56\s+de 56/).waitFor();
  await panel.getByLabel('Incluir fotos de noche').uncheck();
  await frames.getByText(/^\s*48\s+de 56/).waitFor();

  await panel.getByLabel('Mostrar si la draga trabaja o está parada').check();
  await panel.getByLabel('Velocidad').selectOption('12');
  await panel.getByText('4 s', {exact: true}).waitFor();
  await panel.getByRole('button', {name: 'Generar video'}).click();
  await panel.getByRole('heading', {name: 'Videos generados'}).waitFor({timeout: 120000});
  const item = panel.locator('.timelapse-list li').first();
  await item.getByText(/Listo · 48 fotos · 4 s/).waitFor();
  await item.getByText(/trabajando\/parada/).waitFor();
  const link = item.getByRole('link', {name: 'Descargar MP4'});
  const href = await link.getAttribute('href');
  const video = await page.request.get(new URL(href.replace(/^\//, ''), base).href);
  assert.equal(video.status(), 200);
  assert.equal(video.headers()['content-type'], 'video/mp4');
  const body = await video.body();
  assert.ok(body.length > 10000, 'El MP4 no puede estar vacío.');
  assert.equal(body.subarray(4, 8).toString(), 'ftyp');
  assert.equal(await panel.locator('video.timelapse-video').count(), 1);
  if (shot) await panel.screenshot({path: shot});

  await item.getByRole('button', {name: /Borrar video/}).click();
  await panel.getByRole('heading', {name: 'Videos generados'}).waitFor({state: 'detached'});

  // Teléfono: sin desbordes horizontales.
  await page.setViewportSize({width: 390, height: 844});
  await panel.getByRole('heading', {name: 'Video timelapse'}).waitFor();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(overflow <= 1, `La página se desborda ${overflow}px en teléfono.`);
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('timelapse: OK');
})().catch(error => { console.error(error); process.exit(1); });
