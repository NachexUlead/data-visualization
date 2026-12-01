// Verify UI mechanics. Synthetic fixtures never represent detector accuracy.
let chromium;
try { ({chromium} = require('/qa/node_modules/playwright')); } catch { ({chromium} = require('playwright')); }
const assert = require('node:assert/strict');

(async () => {
  const fixture = process.env.OBRA_BROWSER_MODE === 'fixture';
  const browser = await chromium.launch({headless:true, args:['--no-sandbox']});
  const page = await browser.newPage({viewport:{width:1440,height:1000}});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('http://127.0.0.1:8000/', {waitUntil:'domcontentloaded'});
  await page.locator('.page-head h1').waitFor();
  const data = await (await page.request.get('http://127.0.0.1:8000/api/timeline')).json();
  const entries = [...data.inventory.entries].sort((a,b) => (a.captured_at||a.captured_date||'~').localeCompare(b.captured_at||b.captured_date||'~') || a.path.localeCompare(b.path) || a.id.localeCompare(b.id));
  const waitImage = async () => page.waitForFunction(() => {const image=document.querySelector('image-panel img'); return image && image.complete && image.naturalWidth>0 && !image.classList.contains('pending-image');}, null, {timeout:60000});
  await waitImage();
  assert.equal(await page.locator('multicamera-panel').count(), 0);
  assert.equal(await page.locator('.filmstrip button').count(), fixture?4:12);
  assert.equal(await page.locator('.detection-box').count(), data.detection.images[entries[0].id].boxes.length);
  const original = page.getByRole('link', {name:'Abrir original ↗'});
  const originalResponse = await page.request.get('http://127.0.0.1:8000'+await original.getAttribute('href'));
  assert.equal(originalResponse.status(), 200);
  assert.ok(originalResponse.headers()['content-type'].startsWith('image/'));
  if (fixture) {
    // Geometric correctness after the 180-degree display correction.
    assert.equal(await page.locator('.detection-box').first().getAttribute('x'), '600');
    await page.getByRole('button', {name:'Girar vista 180°'}).click();
    await page.waitForFunction(() => document.querySelector('.detection-box')?.getAttribute('x')==='100');
    await page.getByRole('button', {name:'Girar vista 180°'}).click();
  }
  await page.getByLabel('Mostrar detecciones', {exact:true}).uncheck();
  await page.waitForFunction(() => !document.querySelector('.detection-box'));
  assert.equal(await page.locator('.detection-box').count(), 0);
  await page.getByLabel('Mostrar detecciones', {exact:true}).check();
  await page.locator('.detection-box').first().waitFor();
  // Selecting a date that retains the same first image must not stall playback.
  await page.getByLabel('Fecha', {exact:true}).selectOption(entries[0].captured_date);
  await page.getByText('Secuencia en pausa.', {exact:true}).waitFor();
  await page.getByLabel('Fecha', {exact:true}).selectOption('');
  await page.getByRole('button', {name:'Captura siguiente', exact:true}).click();
  await waitImage();
  assert.equal(await page.locator('image-panel img').getAttribute('alt'), 'Fotografía de la obra: '+entries[1].path);
  await page.getByRole('button', {name:'Captura anterior', exact:true}).click();
  await waitImage();
  await page.getByLabel('Ritmo', {exact:true}).selectOption('800');
  if (fixture) {
    let release;
    const gate = new Promise(resolve => release=resolve);
    await page.route(`**/api/images/${entries[1].id}/preview?attempt=0`, async route => {await gate; await route.continue();});
    await page.getByRole('button', {name:'Reproducir secuencia', exact:true}).click();
    await page.waitForFunction(id => document.querySelector('image-panel img')?.getAttribute('src')?.includes(id), entries[1].id);
    assert.equal(await page.locator('.detection-box').count(),0);
    await page.waitForTimeout(1800);
    assert.ok((await page.locator('image-panel img').getAttribute('src')).includes(entries[1].id), 'Playback must wait for the image before advancing');
    release();
    await waitImage();
    await page.locator('.detection-status').filter({hasText:'El modelo no detectó carros'}).waitFor();
    await page.waitForFunction(id => document.querySelector('image-panel img')?.getAttribute('src')?.includes(id), entries[2].id);
    await page.getByRole('button', {name:'Pausar secuencia', exact:true}).click();
    await waitImage();
    await page.locator('.detection-status').filter({hasText:'aún no tiene detección procesada'}).waitFor();
    assert.equal(await page.locator('.detection-box').count(),0);
    await page.unrouteAll({behavior:'wait'});
    // Failed source reads stop playback and hide all boxes, then retry recovers.
    await page.route(`**/api/images/${entries[3].id}/preview?attempt=0`, route => route.fulfill({status:502,contentType:'text/plain',body:'Synthetic failed image request'}));
    await page.getByRole('button', {name:'Captura siguiente', exact:true}).click();
    await page.getByRole('button', {name:'Reintentar fotografía'}).waitFor();
    assert.equal(await page.locator('.detection-box').count(),0);
    assert.ok(await page.getByRole('button', {name:'Reproducir secuencia',exact:true}).isDisabled());
    await page.getByRole('button', {name:'Reintentar fotografía'}).click();
    await waitImage();
    await page.getByRole('button', {name:'Reproducir secuencia',exact:true}).click();
    await page.waitForFunction(() => document.querySelector('input[type=range]')?.value==='0');
    await page.getByRole('button', {name:'Pausar secuencia',exact:true}).click();
    await page.unrouteAll({behavior:'wait'});
  } else {
    await page.getByRole('button', {name:'Reproducir secuencia', exact:true}).click();
    await page.waitForFunction(id => document.querySelector('image-panel img')?.getAttribute('src')?.includes(id), entries[1].id, {timeout:60000});
    await page.getByRole('button', {name:'Pausar secuencia', exact:true}).click();
    await waitImage();
    assert.equal(await page.locator('.detection-box').count(), data.detection.images[entries[1].id].boxes.length);
  }
  await page.getByLabel('Recorrer capturas', {exact:true}).focus();
  await page.getByLabel('Recorrer capturas', {exact:true}).press('End');
  await waitImage();
  assert.ok((await page.locator('image-panel img').getAttribute('src')).includes(entries.at(-1).id));
  await page.getByRole('button', {name:'Captura siguiente',exact:true}).isDisabled().then(assert.ok);
  await page.setViewportSize({width:390,height:844});
  await page.waitForTimeout(100);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth<=window.innerWidth), 'No horizontal page overflow on mobile');
  await page.getByRole('button', {name:'Captura anterior',exact:true}).click();
  await waitImage();
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({mode:fixture?'synthetic_isolated_timeline':'real_photographs',frames:entries.length,desktop:true,mobile_width:390,playback:true,boxes:true,original:true,page_errors:errors.length}));
  if (!fixture) await page.screenshot({path:'/tmp/obra-timeline-mobile.png',fullPage:true});
  await browser.close();
})().catch(error => {console.error(error); process.exit(1);});
