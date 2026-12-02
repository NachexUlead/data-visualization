# Obras: ver y analizar las obras ya registradas

En **http://127.0.0.1:8000/#obras** (enlace **Todas las obras** del encabezado) aparecen las obras que ya están registradas, por ejemplo **Proeri dias completos** en `/obras/proeri-dias-completos/`. No usa internet, ni inteligencia artificial de pago, ni gasta tokens: todo corre en la misma computadora con los pesos que ya están en `models/`.

> **La página ya no crea obras.** Se quitó la función «Nueva obra»: elegir otra carpeta de fotos o pegar un link de Google Drive para que se cargue y se analice desde la página. Tampoco se pueden quitar obras desde la página, para que nadie borre por error los resultados de una obra que ya no se podría volver a crear. Las obras que ya existían y sus datos se conservan tal cual.

## Cómo se usa

1. **Elige la obra.** **Abrir** va directo al visor de la obra. **Configurar y analizar** muestra sus cámaras y el último análisis.
2. **Revisa las cámaras.** Aparece una foto de cada cámara. Si alguna se ve de cabeza, marca **Está al revés**. Elige cuántas fotos analizar: todas, o una cada 5, 10, 15, 30 o 60 minutos por cámara. La página muestra cuántas son y un tiempo aproximado.
3. **Analizar.** Una barra muestra cada paso con «X de Y fotos» y cuánto falta:
   - Control de calidad: deja fuera las fotos de noche (antes de las 05:30 y después de las 18:00), oscuras, borrosas o con la cámara movida.
   - Detección de dragas y vagonetas con SiteSense YOLO26l (640 px, confianza 0,25, en CPU).
   - Vehículos de paso con YOLO11n COCO, si está `yolo11n.pt`.
   - Trabajando o parada.
4. **Abrir la obra.** El visor queda en `/obras/<nombre>/` con las mismas pantallas que la colección principal: línea de tiempo, resumen diario, mapa de calor, comparar fechas, informe semanal, «¿Es la misma máquina?», Unidades y «Buscar fotos similares».
5. **Zona de obra (opcional).** **Dibujar zona de obra** abre la foto de esa cámara: se marca con clics el borde de la zona donde se trabaja. Lo que quede fuera, por ejemplo la calle, no cuenta como maquinaria. Al guardar se recalcula trabajando/parada.

**Cancelar** detiene el análisis y guarda lo hecho. **Analizar** sigue donde quedó: las fotos ya analizadas no se repiten. Si se reinicia el programa a mitad de camino, la obra aparece como «Interrumpido» y se sigue igual. Solo corre un análisis a la vez.

## Dónde están los datos

Cada obra tiene su carpeta en el volumen, en `/data/obras/<obra>/`:

- `obra.json`: nombre, carpeta de fotos, frecuencia elegida y zonas de obra.
- `config.json`: la configuración normal del proyecto, la misma que usa `obra --config …`.
- `trabajo.json`: el último análisis y su avance.
- `resultados/`: inventario, calidad, detecciones y capas.

Las fotos no se copian: se leen desde su lugar, dentro de `OBRA_FOTOS_PATH` (en Docker, `/fotos`, en modo de solo lectura). Por eso `OBRA_FOTOS_PATH` tiene que seguir apuntando a la carpeta donde están las fotos de las obras existentes. Todo entra en `obra backup`.

## Qué hay que configurar una sola vez

En `.env`:

```
OBRA_FOTOS_PATH=D:/Fotos          # carpeta o disco con las fotos de las obras (solo lectura)
OBRA_MODELS_PATH=./models          # pesos de SiteSense y yolo11n.pt
COMPOSE_FILE=compose.yaml:compose.detection.yaml   # agregar compose.detection.yaml a lo que ya tengas
```

`compose.detection.yaml` usa la imagen con el detector (Ultralytics y PyTorch para CPU). Sin ella la página funciona y avisa que falta el detector.

```powershell
docker compose up -d --build
```

Sigue siendo un solo servicio `obra` en el puerto 8000.

## Fechas y cámaras

- La fecha y hora salen del nombre del archivo (`20260310_091500.jpg`, `2026-03-10 09-15-00`, etc.). Si el nombre no la trae, se usa la que guardó la cámara en la foto (EXIF). Las fotos sin ninguna de las dos quedan «Sin fecha».
- Cada subcarpeta es una cámara. Si todas las fotos están sueltas en una sola carpeta, es una sola cámara.

## Límites

- El análisis es automático: nadie revisó las fotos, así que la precisión no está medida para esa obra. Las métricas valen solo con fotos anotadas (pantalla Revisión).
- El tiempo por foto se mide en el primer análisis y se usa para las siguientes estimaciones. En CPU, SiteSense a 640 px toma del orden de un segundo por foto.
- La capa de vehículos de paso admite hasta 5000 fotos por obra; con más, se omite y la página lo dice.

## Pruebas

- `tests/test_obras.py`: lectura de la carpeta y EXIF, análisis completo con un detector simulado, una foto cada X minutos, cancelar y seguir, sin detector, un análisis a la vez, zonas, origen de escritura, y que ya no existen las rutas para crear obras, revisar carpetas, revisar links de Drive ni quitar obras. Las pruebas registran la obra en disco con `tests/obras_helpers.py`.
- `tests/browser_obras.cjs` con `tests/browser_obras_fixture.py`: recorrido en Chromium con fotos sintéticas, en escritorio y teléfono, y comprobación de que no aparece «Nueva obra».

```bash
python tests/browser_obras_fixture.py &
node tests/browser_obras.cjs
```
