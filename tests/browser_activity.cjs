// Verify the machinery activity timeline UI. Synthetic fixtures never represent detector accuracy.
let chromium;
try { ({chromium} = require('/qa/node_modules/playwright')); } catch { ({chromium} = require('playwright')); }
const assert = require('node:assert/strict');

const base = process.env.OBRA_BASE_URL || 'http://127.0.0.1:8000/maquinaria/';

(async () => {
  const browser = await chromium.launch({headless: true, args: ['--no-sandbox']});
  const page = await browser.newPage({viewport: {width: 1280, height: 900}});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(new URL('#analisis', base).href, {waitUntil: 'domcontentloaded'});
  const api = new URL('api/activity', base).href;
  const data = await (await page.request.get(api)).json();
  assert.ok(data.classes.length, 'La colección necesita detecciones de draga o vagoneta.');
  const active = data.days.filter(day => data.classes.some(name => day.by_class[name].photos));
  await page.getByRole('heading', {name: 'Línea de tiempo de maquinaria'}).waitFor();
  assert.equal(await page.locator('.activity-row:not(.head)').count(), active.length);
  assert.equal(await page.locator('.activity-row:not(.head)').first().locator('.hour').count(), 24);

  const rows = count => page.waitForFunction(n => document.querySelectorAll('.activity-row:not(.head)').length === n, count);
  await page.getByLabel('Solo días con maquinaria').uncheck();
  await rows(data.days.length);
  await page.getByLabel('Solo días con maquinaria').check();
  await rows(active.length);

  if (active.length) {
    const [y, m, d] = active[0].date.split('-');
    await page.getByRole('button', {name: `Ver fotos del ${d}/${m}/${y}`}).click();
    await page.locator('.viewer-heading h2', {hasText: `${d}/${m}/${y}`}).waitFor();
    // The heading may already show that date before the click, so wait for the select itself.
    await page.waitForFunction(date => document.querySelector('select[aria-label="Fecha"]')?.value === date, active[0].date);
  }

  const csv = await page.request.get(new URL('api/activity.csv', base).href);
  assert.equal(csv.status(), 200);
  assert.match(await csv.text(), /^﻿fecha;fotos;fotos_procesadas/);

  await page.setViewportSize({width: 390, height: 900});
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= 390), 'Sin desplazamiento horizontal de la página.');
  assert.deepEqual(errors, []);
  await browser.close();
  console.log(`Línea de tiempo de maquinaria verificada: ${active.length} días con maquinaria de ${data.days.length}.`);
})().catch(error => { console.error(error); process.exit(1); });
