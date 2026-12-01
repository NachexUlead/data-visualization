// «Nueva obra»: elegir carpeta, crear, girar una cámara, analizar con barra de progreso,
// abrir el visor de la obra, dibujar la zona y ver la página en teléfono.
// Servidor: python tests/browser_obras_fixture.py (fotos sintéticas, detector de mentira).
let chromium;
try { ({chromium} = require('/qa/node_modules/playwright')); } catch { ({chromium} = require('playwright')); }
const assert = require('node:assert/strict');

const base = process.env.OBRA_BASE_URL || 'http://127.0.0.1:8000/';
const shots = process.env.OBRA_SCREENSHOTS;

(async () => {
  const browser = await chromium.launch({headless: true, args: ['--no-sandbox']});
  const page = await browser.newPage({viewport: {width: 1280, height: 1000}, deviceScaleFactor: shots ? 2 : 1});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(base, {waitUntil: 'domcontentloaded'});

  // Página principal vacía: invita a analizar una carpeta.
  await page.getByRole('link', {name: 'Analizar una carpeta de fotos'}).click();
  await page.getByRole('heading', {name: 'Analiza una carpeta de fotos.'}).waitFor();
  await page.getByText('Todavía no hay obras').waitFor();
  await page.getByRole('button', {name: '+ Nueva obra'}).click();

  // Elegir la carpeta navegando.
  await page.getByRole('button', {name: /fotos/}).first().click();
  await page.getByRole('button', {name: /Puente Río Frío/}).click();
  await page.getByRole('button', {name: 'Usar esta carpeta'}).click();
  await page.getByText(/90 fotos/).waitFor();
  await page.getByText(/en 2 cámaras/).waitFor();
  assert.equal(await page.getByLabel('Nombre de la obra').inputValue(), 'Puente Río Frío');
  if (shots) await page.screenshot({path: `${shots}/obras-1-elegir-carpeta.png`, fullPage: true});
  await page.getByRole('button', {name: 'Crear obra y leer las fotos'}).click();

  // Lectura de la carpeta y cámaras.
  await page.getByRole('heading', {name: 'Puente Río Frío'}).waitFor();
  await page.getByText('Lectura de la carpeta: Listo').waitFor({timeout: 20000});
  await page.getByText(/90 fotos en 2 cámaras/).waitFor();
  const sur = page.locator('figure.camera-card', {hasText: 'camara-sur'});
  await sur.getByLabel('Está al revés (girar 180°)').check();
  await page.waitForFunction(() => document.querySelectorAll('figure.camera-card img.rotated').length === 1);
  await page.getByLabel('Fotos a analizar').selectOption('0');
  await page.getByText(/Se analizarán 90 fotos/).waitFor();
  if (shots) await page.screenshot({path: `${shots}/obras-2-camaras.png`, fullPage: true});

  // Analizar: barra de progreso con «X de Y fotos».
  await page.getByRole('button', {name: 'Analizar', exact: true}).click();
  await page.getByText(/\d+ de \d+ fotos/).first().waitFor({timeout: 20000});
  if (shots) await page.screenshot({path: `${shots}/obras-3-progreso.png`, fullPage: true});
  await page.getByText('Análisis: Listo').waitFor({timeout: 60000});
  await page.getByText(/fotos analizadas: \d+ con maquinaria/).waitFor();
  const job = await (await page.request.get(new URL('api/obras/puente-rio-frio', base).href)).json();
  assert.deepEqual(job.trabajo.pasos.map(p => p.estado), ['listo', 'listo', 'omitido', 'listo']);

  // Dibujar la zona de obra de la cámara norte.
  await page.locator('figure.camera-card', {hasText: 'camara-norte'}).getByRole('button', {name: 'Dibujar zona de obra'}).click();
  const surface = page.locator('.zone-surface');
  await page.waitForFunction(() => { const img = document.querySelector('.zone-surface img'); return img && img.complete && img.naturalWidth > 0; });
  await surface.scrollIntoViewIfNeeded();
  const box = await surface.boundingBox();
  for (const [x, y] of [[.05, .4], [.95, .4], [.95, .98], [.05, .98]]) await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
  await page.waitForFunction(() => document.querySelectorAll('.zone-point').length === 4);
  if (shots) await page.screenshot({path: `${shots}/obras-4-zona.png`, fullPage: true});
  await page.getByRole('button', {name: 'Guardar'}).click();
  await page.getByRole('button', {name: 'Cambiar zona de obra'}).waitFor();
  await page.getByText('Actualizar zonas: Listo').waitFor({timeout: 20000});

  // Abrir el visor de la obra: mismas pantallas que la colección principal.
  await page.getByRole('link', {name: 'Abrir la obra →'}).click();
  await page.waitForURL(/\/obras\/puente-rio-frio\/$/);
  await page.locator('.page-head h1', {hasText: 'Puente Río Frío'}).waitFor();
  await page.getByText(/90 capturas/).waitFor();
  await page.getByText(/detección en esta captura/).waitFor();
  if (shots) await page.screenshot({path: `${shots}/obras-5-fotos.png`});
  await page.getByRole('link', {name: 'Análisis', exact: true}).click();
  await page.getByRole('heading', {name: 'Mapa de calor de maquinaria'}).waitFor({timeout: 20000});
  if (shots) await page.screenshot({path: `${shots}/obras-5-visor.png`});
  await page.getByRole('link', {name: 'Todas las obras'}).click();
  await page.getByRole('heading', {name: 'Tus obras'}).waitFor();
  await page.getByText(/90 fotos · 90 analizadas/).waitFor();

  // Teléfono.
  await page.setViewportSize({width: 390, height: 844});
  await page.getByRole('button', {name: 'Configurar y analizar'}).click();
  await page.locator('figure.camera-card').first().waitFor();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(overflow <= 1, `Desborde horizontal en teléfono: ${overflow}px`);
  if (shots) await page.screenshot({path: `${shots}/obras-6-telefono.png`, fullPage: true});

  assert.deepEqual(errors, []);
  await browser.close();
  console.log('OK: nueva obra, análisis con avance, zona y visor de la obra');
})().catch(error => { console.error(error); process.exit(1); });
