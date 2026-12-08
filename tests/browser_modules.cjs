const assert = require('node:assert/strict');
const {chromium} = require('/qa/node_modules/playwright');

(async () => {
  const browser = await chromium.launch({headless: true, args: ['--no-sandbox']});
  try {
    const base = 'http://127.0.0.1:8000';
    const page = await browser.newPage({viewport: {width: 1360, height: 950}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(base + '/');
    await page.locator('.viewer').waitFor();
    assert.equal(await page.getByRole('combobox').count(), 0);
    assert.equal((await page.request.get(base + '/maquinaria/')).status(), 404);
    const timeline = await page.request.get(base + '/api/deteccion/timeline');
    assert.equal(timeline.status(), 200);
    assert.equal((await timeline.json()).inventory.entries.length, 31);
    assert.equal(await page.locator('.play').evaluate(button => getComputedStyle(button).backgroundColor), 'rgb(242, 180, 0)');
    const sectionLinks = page.getByRole('navigation', {name: 'Secciones'}).getByRole('link');
    assert.deepEqual(await sectionLinks.allTextContents(), ['Detección de maquinaria', 'Visualización temporal']);
    await page.getByRole('button', {name: /excavadoras\/excavadora_017\.PNG/}).click();
    await page.locator('.viewer .box-label').filter({hasText: /draga/i}).waitFor();
    await page.locator('.viewer .box-label').filter({hasText: /vagoneta/i}).waitFor();
    const group = page.locator('.machine-group').filter({hasText: 'Misma unidad probable'});
    await group.getByText('excavadora_039.PNG').waitFor();
    assert.deepEqual((await group.getByRole('button').allTextContents()).map(text => text.match(/excavadora_0\d+\.PNG/)[0]),
      ['excavadora_037.PNG', 'excavadora_038.PNG', 'excavadora_039.PNG']);
    await group.getByRole('button').filter({hasText: 'excavadora_038.PNG'}).click();
    await page.getByRole('button', {name: '¿Es la misma máquina?'}).click();
    await page.locator('.draga-search').getByText('Misma unidad probable', {exact: true}).first().waitFor();
    await page.getByRole('link', {name: 'Visualización temporal'}).click();
    const slider = page.getByRole('slider', {name: /Mover el corte/});
    await slider.waitFor();
    const workPicker = page.getByRole('combobox', {name: 'Cambiar de obra'});
    assert.equal(await page.locator('.page-head').getByRole('combobox', {name: 'Cambiar de obra'}).count(), 1);
    assert.equal(await workPicker.inputValue(), '/');
    await slider.focus();
    await slider.press('End');
    assert.equal(await slider.inputValue(), '100');
    assert.equal(await page.locator('.compare-slider').evaluate(el => el.style.getPropertyValue('--split')), '100%');
    await slider.press('Home');
    assert.equal(await slider.inputValue(), '0');
    await page.getByRole('combobox', {name: 'Primera hora'}).selectOption({label: '15:58'});
    await page.getByRole('combobox', {name: 'Segunda hora'}).selectOption({label: '12:42'});
    const pending = page.waitForResponse(r => r.url().includes('/api/temporal?'), {timeout: 90000});
    await page.getByRole('button', {name: 'Calcular mapa de diferencias'}).click();
    const response = await pending;
    assert.equal(response.status(), 200, await response.text());
    const data = await response.json();
    assert.equal(data.status, 'aligned', JSON.stringify({status: data.status, reason: data.reason}));
    await page.locator('.difference-map img').waitFor();
    assert.deepEqual([data.changed_percent, data.overlap_percent, data.alignment, data.shift], [34.2, 99.7, .469, [2, 0]]);
    console.log(JSON.stringify({changed_percent: data.changed_percent, overlap_percent: data.overlap_percent,
      alignment: data.alignment, shift: data.shift, three_real_photos: true, slider: true}));
    await page.setViewportSize({width: 390, height: 844});
    await workPicker.selectOption({label: 'Colección de maquinaria'});
    await page.waitForURL('**/?coleccion=maquinaria#comparar');
    await page.locator('.page-head').getByText('31 capturas').waitFor();
    await workPicker.selectOption({label: 'Obra principal'});
    await page.waitForURL('**/#comparar');
    await slider.waitFor();
    await page.getByRole('button', {name: 'Menú'}).click();
    await page.getByRole('link', {name: 'Detección de maquinaria'}).waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.getByRole('link', {name: 'Detección de maquinaria'}).click();
    await group.getByText('excavadora_039.PNG').waitFor();
    assert.equal(await page.getByRole('combobox').count(), 0);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
