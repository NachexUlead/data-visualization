# Nueva obra: analizar una carpeta de fotos desde la página

En **http://127.0.0.1:8000/#obras** (enlace **Obras** del encabezado) cualquier persona puede elegir la carpeta de fotos de una obra y el programa hace todo solo. No usa internet, ni inteligencia artificial de pago, ni gasta tokens: todo corre en la misma computadora con los pesos que ya están en `models/`.

## Cómo se usa

1. **Nueva obra.** Navega hasta la carpeta de la obra y pulsa **Usar esta carpeta**. La página dice cuántas fotos hay, cuánto pesan y cuántas cámaras (cada subcarpeta cuenta como una cámara). Ponle nombre y pulsa **Crear obra y leer las fotos**. Las fotos no se copian: se leen desde su lugar.
2. **Revisa las cámaras.** Aparece una foto de cada cámara. Si alguna se ve de cabeza, marca **Está al revés**. Elige cuántas fotos analizar: todas, o una cada 5, 10, 15, 30 o 60 minutos por cámara. La página muestra cuántas son y un tiempo aproximado.
3. **Analizar.** Una barra muestra cada paso con «X de Y fotos» y cuánto falta:
   - Control de calidad: deja fuera las fotos de noche (antes de las 05:30 y después de las 18:00), oscuras, borrosas o con la cámara movida.
   - Detección de dragas y vagonetas con SiteSense YOLO26l (640 px, confianza 0,25, en CPU).
   - Vehículos de paso con YOLO11n COCO, si está `yolo11n.pt`.
   - Trabajando o parada.
4. **Abrir la obra.** El visor queda en `/obras/<nombre>/` con las mismas pantallas que la colección principal: línea de tiempo, resumen diario, mapa de calor, comparar fechas e informe semanal.
5. **Zona de obra (opcional, después).** **Dibujar zona de obra** abre la foto de esa cámara: se marca con clics el borde de la zona donde se trabaja. Lo que quede fuera, por ejemplo la calle, no cuenta como maquinaria. Al guardar se recalcula trabajando/parada.

**Cancelar** detiene el análisis y guarda lo hecho. **Analizar** sigue donde quedó: las fotos ya analizadas no se repiten. Si se reinicia el programa a mitad de camino, la obra aparece como «Interrumpido» y se sigue igual. Solo corre un análisis a la vez. **Quitar esta obra** borra los resultados, nunca las fotos originales.

## Qué hay que configurar una sola vez

En `.env`:

```
OBRA_FOTOS_PATH=D:/Fotos          # carpeta o disco donde están las fotos (solo lectura)
OBRA_MODELS_PATH=./models          # ya existe: pesos de SiteSense y yolo11n.pt
COMPOSE_FILE=compose.yaml:compose.detection.yaml   # agregar compose.detection.yaml a lo que ya tengas
```

`compose.detection.yaml` usa la imagen con el detector (Ultralytics y PyTorch para CPU). Sin ella la página funciona, lee las carpetas y avisa que falta el detector. Construir esa imagen ocupa unos 2 GB más en Docker, una sola vez.

```powershell
docker compose up -d --build
```

Sigue siendo un solo servicio `obra` en el puerto 8000. Los resultados de cada obra quedan en el volumen, en `/data/obras/<obra>/`, y entran en `obra backup`.

### Carpeta de red

Docker Desktop no siempre ve las unidades de red de Windows (`Z:`). Lo más simple es copiar las fotos a un disco local. Si deben quedarse en el servidor, se monta la carpeta compartida como volumen CIFS en un archivo aparte (no probado aquí):

```yaml
services:
  obra:
    volumes:
      - red:/fotos/red:ro
volumes:
  red:
    driver_opts: {type: cifs, device: "//servidor/fotos", o: "username=usuario,password=clave,ro"}
```

## Pegar un link de Google Drive

En **Nueva obra** se puede elegir **Un link de Google Drive**. La carpeta debe estar compartida como «Cualquier persona con el enlace». **Revisar link** cuenta las fotos y compara su tamaño con el espacio libre. Las fotos se bajan a la carpeta de resultados y se detiene si quedaría menos de 2 GB libres. Si se corta, al volver a leer retoma.

- Sin clave, Drive puede mostrar menos archivos de los que hay en carpetas grandes. Compara el número con el de Drive.
- Con `OBRA_GOOGLE_API_KEY` (clave gratuita de Google Cloud, solo Drive API) lista todo y conoce el tamaño exacto.
- Mejor opción si se usa Drive a menudo: instalar **Google Drive para escritorio**, que muestra Drive como un disco más, y elegir la carpeta como carpeta normal. No ocupa disco dos veces.

La descarga no se pudo probar contra Drive real desde el entorno de desarrollo; las pruebas usan respuestas simuladas.

## Fechas y cámaras

- La fecha y hora salen del nombre del archivo (`20260310_091500.jpg`, `2026-03-10 09-15-00`, etc.). Si el nombre no la trae, se usa la que guardó la cámara en la foto (EXIF). Las fotos sin ninguna de las dos quedan «Sin fecha».
- Cada subcarpeta es una cámara. Si todas las fotos están sueltas en una sola carpeta, es una sola cámara.

## Límites

- El análisis es automático: nadie revisó las fotos, así que la precisión no está medida para esa obra. Las métricas valen solo con fotos anotadas (pantalla Revisión).
- Si las cámaras o las máquinas son muy distintas a las de este proyecto, conviene etiquetar unos cientos de fotos y reentrenar una vez (horas de computadora, no dinero).
- El tiempo por foto se mide en el primer análisis y se usa para las siguientes estimaciones. En CPU, SiteSense a 640 px toma del orden de un segundo por foto.
- La capa de vehículos de paso admite hasta 5000 fotos por obra; con más, se omite y la página lo dice.

## Pruebas

- `tests/test_obras.py`: carpeta y EXIF, carpetas permitidas, análisis completo con un detector simulado, una foto cada X minutos, cancelar y seguir, sin detector, un análisis a la vez, zonas, origen de escritura y Drive (página pública, API con clave, espacio en disco y nombres peligrosos).
- `tests/browser_obras.cjs` con `tests/browser_obras_fixture.py`: recorrido completo en Chromium con fotos sintéticas, en escritorio y teléfono.

```bash
python tests/browser_obras_fixture.py &
node tests/browser_obras.cjs
```
