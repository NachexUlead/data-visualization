# Visor temporal — 1 de noviembre de 2026

La interfaz actual tiene una sola pantalla. Se retiraron la barra lateral y las pantallas de vínculos, multicámara, anotaciones e informes. Se eliminó el componente Angular multicámara y su antigua prueba de navegador. Se conserva el motor Python y sus pruebas como base para ampliaciones; no está conectado al recorrido del visor.

## Comportamiento

- Capturas ordenadas por fecha y hora inferidas, con desempate estable; las capturas sin fecha quedan al final.
- Filtro de fecha, miniaturas, anterior/siguiente y deslizador. Cambiar manualmente de captura o fecha pausa la reproducción.
- Reproducción por fotografías, sin interpolar imágenes. Ritmos de 0,8, 1,5 o 3 segundos **después de cargar cada captura**. Al terminar se detiene; reproducir de nuevo vuelve al principio.
- Una carga lenta no deja avanzar el temporizador. Una carga fallida pausa y ofrece reintentar. Cambiar de pestaña del navegador pausa la secuencia.
- Cajas solo sobre una fotografía cargada, con clase y confianza. Es posible ocultarlas sin cambiar los resultados.
- La orientación de presentación comienza con la rotación registrada en el ensayo. Girar la vista transforma las cajas a la misma orientación; los originales no cambian. En el caso actual, la corrección es de 180°.
- La API `/api/timeline` lee inventario y detecciones existentes sin ejecutar asociación, evaluación ni inferencia. Descarta resultados de muestras invalidadas y excluye los descriptores de apariencia de las cajas que envía al visor.
- Una fotografía procesada sin cajas muestra «El modelo no detectó…»; una sin resultado muestra «aún no tiene detección procesada». Ningún mensaje implica ausencia física del objeto.

## Datos reales conservados

12 fotografías de Drive de los días 16 y 17 de abril de 2026, con 108 observaciones del detector YOLO11n de clase `car`, umbral 0,35. Se reutilizan los resultados del volumen Docker; no se regeneró el inventario ni se alteraron los originales. La selección sigue siendo parcial. No se mide avance de construcción ni se afirma reconocer maquinaria específica o vehículos únicos.

## Archivos de este incremento

- `frontend/src/main.ts`: reemplaza las cinco secciones por el recorrido temporal y su reproducción.
- `frontend/src/image-panel.component.ts`: visor con carga/reintento, orientación y cajas/clase/confianza; retira las herramientas de anotación y enlaces multicámara.
- `frontend/src/styles.css`: elimina estilos de las pantallas retiradas; conserva azules claros y blanco mediante variables CSS.
- `frontend/src/multicamera.component.ts`: eliminado.
- `obra/api.py`: añade `/api/timeline`, sin cambiar las rutas de análisis existentes.
- `tests/test_pipeline.py`: verifica lectura de resultados, separación entre cero detecciones y no procesado, resultados invalidados y fuente pendiente.
- `tests/browser_timeline.cjs`: prueba el recorrido nuevo con datos reales y fixtures aislados.
- `tests/browser_fixture.py`: servidor temporal del visor, sin volumen real ni asociaciones simuladas.
- `tests/browser_multicamera.cjs`: eliminado al retirar esa interfaz.
- `README.md`, `docs/verificacion.md`, `docs/hallazgos.md`, `docs/multicamara.md` y este documento: estado actual e instrucciones sin enlaces a pantallas retiradas.

## Ejecutar las comprobaciones

```bash
docker build --target test -t obra-en-el-tiempo:test .
docker build -f tests/browser.Dockerfile -t obra-browser-qa:temporary tests
```

Con la aplicación real ya iniciada:

```bash
docker run --rm --network container:obra-en-el-tiempo-obra-1 -v "$PWD/tests/browser_timeline.cjs:/qa/browser_timeline.cjs:ro" obra-browser-qa:temporary node /qa/browser_timeline.cjs
```

Servidor efímero para probar errores y casos sin procesar, separado del volumen de la obra:

```bash
docker run -d --rm --name obra-timeline-fixture --entrypoint python obra-en-el-tiempo:test /app/tests/browser_fixture.py
docker run --rm --network container:obra-timeline-fixture -e OBRA_BROWSER_MODE=fixture -v "$PWD/tests/browser_timeline.cjs:/qa/browser_timeline.cjs:ro" obra-browser-qa:temporary node /qa/browser_timeline.cjs
docker stop obra-timeline-fixture
```

Los fixtures solo prueban funcionamiento del software. No son fotografías, anotaciones ni métricas del proyecto.

Resultado de esta ejecución: 53 pruebas Python aprobadas; Chromium aprobado en el conjunto real y en el servidor aislado, ambos a 1440×1000 y 390×844, sin errores JavaScript ni desbordamiento horizontal. También se inspeccionó visualmente el visor con la fotografía real orientada y sus cajas superpuestas. El servidor temporal se detuvo al terminar; la aplicación principal permanece en Docker con sus datos existentes.
