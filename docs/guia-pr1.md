# Guía para revisar el PR 1

El [PR 1](https://github.com/NachexUlead/data-visualization/pull/1) empezó con un solo comando (`reid-evaluate`) y hoy suma 17 commits sobre `main`, más uno de arreglos y el de esta guía: herramientas para saber **qué maquinaria hubo en la obra, cuándo, dónde y si estaba trabajando**, a partir de las fotos de las cámaras. La descripción del PR en GitHub todavía habla solo del primer commit; esta guía la reemplaza.

Está pensada para Ignacio y para quien quiera ver el proyecto sin tener las fotos reales. Con Docker y unos 10 minutos se puede probar casi todo.

**Lo que no cambia:** sigue habiendo un solo servicio Compose (`obra`) en el puerto 8000, con el registro en http://127.0.0.1:8000/ y Maquinaria en http://127.0.0.1:8000/maquinaria/. Ningún cambio descarga pesos, sube fotos ni manda datos fuera de la máquina.

## Probarlo en 10 minutos

Hace falta Docker (Docker Desktop en Windows). Los comandos sirven igual en PowerShell y en bash.

### 1. Traer la rama y correr las pruebas (3 a 5 min)

```bash
git fetch origin claude/project-thread-avpu17
git switch claude/project-thread-avpu17
docker build --target test -t obra-en-el-tiempo:test .
```

La construcción compila Angular y corre las pruebas Python dentro del contenedor. Debe terminar con **173 passed**. No necesita fotos, pesos ni `.env`.

### 2. Ver las pantallas con una obra de prueba (3 min)

Una instalación nueva, sin fotos configuradas, muestra el visor vacío. Para ver las pantallas nuevas sin datos reales se usan las obras sintéticas de las pruebas: fotos dibujadas y detecciones inventadas, que se borran al cerrar el contenedor y no tocan el volumen real.

Si el servicio `obra` ya está levantado, primero libera el puerto con `docker compose stop`.

```bash
docker run --rm -p 127.0.0.1:8000:8000 --entrypoint python obra-en-el-tiempo:test tests/browser_compare_fixture.py
```

Abre http://127.0.0.1:8000/maquinaria/ y recorre de arriba abajo:

| Qué mirar | Dónde | Qué debería pasar |
| --- | --- | --- |
| Filtro de detecciones | Casilla «Ver también lo filtrado» en el visor | Muestra también las cajas que el filtro descartó, con el motivo. En esta obra de prueba puede no haber ninguna |
| Comparar dos fechas | Bloque «Comparar dos fechas», o el botón «Comparar con otra fecha» | Deslizador antes/después y vista lado a lado. La cámara «norte» está montada al revés y «Girar esta vista 180°» se recuerda al recargar |
| Línea de tiempo | Bloque «Línea de tiempo de maquinaria» | Una fila por día con las horas con draga. «Descargar CSV» baja la tabla lista para Excel |
| Informe semanal | Botón «Informe semanal» en la línea de tiempo | Página imprimible con la semana de la obra |
| Mapa de calor | Bloque «Mapa de calor de maquinaria» | Zona más oscura donde más estuvo la máquina. «Descargar PNG» baja la imagen |

Cierra con Ctrl+C.

### 3. Ver la pantalla de Revisión (2 min)

```bash
docker run --rm -p 127.0.0.1:8000:8000 --entrypoint python obra-en-el-tiempo:test tests/browser_review_fixture.py
```

Abre http://127.0.0.1:8000/#revision (con los datos reales es http://127.0.0.1:8000/maquinaria/#revision, o el enlace «Revisión» del encabezado). Cada foto trae las cajas de dos modelos y el motivo por el que se eligió. Prueba los atajos: clic en una caja, teclas 1 a 5 para cambiar la clase, Supr para borrar, arrastrar para dibujar y Enter para guardar. Cierra con Ctrl+C.

### 4. Con fotos reales (opcional)

Con las fotos y resultados del piloto en `data/maquinaria-audit/` (ver abajo), el proyecto se levanta como siempre:

```bash
docker compose -f compose.yaml -f compose.maquinaria.yaml up -d --build
```

## Qué trae cada parte

Ordenado como se aplicó. Cada parte tiene su documento en `docs/` y sus pruebas en `tests/`.

| # | Commit | Qué hace, en corto | Documento |
| --- | --- | --- | --- |
| 1 | `c52aed3` | `obra reid-evaluate`: mide si el buscador de «fotos similares» encuentra la misma draga (top-1, top-5, mAP, entre días distintos). No mezcla esas cifras con las de detección | [deteccion-maquinaria.md](deteccion-maquinaria.md) |
| 2 | `df7cc11` | Rotación por cámara en la configuración, para cámaras montadas al revés | [deteccion-maquinaria.md](deteccion-maquinaria.md) |
| 3 | `5485eb9` | `obra quality`: descarta fotos oscuras, borrosas, empañadas o con la cámara movida antes de analizar | [deteccion-maquinaria.md](deteccion-maquinaria.md) |
| 4 | `16d0a26` | Línea de tiempo de maquinaria por día, con CSV | [actividad-maquinaria.md](actividad-maquinaria.md) |
| 5 | `18e8c2d` | Filtro de detecciones: zona de obra por vista, dragas aisladas y cajas que no se mueven en días | [filtro-detecciones.md](filtro-detecciones.md) |
| 6 | `662dfeb`, `937560a` | `obra daily-report`: resumen por día y alertas de cámara caída o días sin fotos; respeta el filtro | [resumen-diario.md](resumen-diario.md) |
| 7 | `8028a1e` | Periodos de cámara (cuándo una vista sirve y con qué giro) y horario diurno | [camaras-obra.md](camaras-obra.md) |
| 8 | `a70b41e`, `fb838b9` | `obra work-state`: estima si la draga trabaja o está parada comparando fotos seguidas, sin contar el tráfico de la calle como trabajo | [trabajo-parada.md](trabajo-parada.md) |
| 9 | `f8b5b61` | Mapa de calor de uso del terreno | [mapa-calor.md](mapa-calor.md) |
| 10 | `e22c591` | `obra backup` y `obra restore` del volumen de resultados (sin fotos ni pesos) | [respaldo.md](respaldo.md) |
| 11 | `3002f9d` | Solo documento: primer reentrenamiento con 271 fotos reales | [reentrenamiento-real.md](reentrenamiento-real.md) |
| 12 | `ca492a2` | `obra weekly-report`: informe semanal imprimible por obra | [informe-semanal.md](informe-semanal.md) |
| 13 | `730a1e4` | `obra passing-vehicles`: marca carros, buses y motos de la calle con YOLO11n COCO para que no cuenten como maquinaria | [vehiculos-de-paso.md](vehiculos-de-paso.md) |
| 14 | `f252f79` | Comparar dos fechas de la misma vista (solo frontend) | [comparar-fechas.md](comparar-fechas.md) |
| 15 | `b35c74a` | `obra review-queue` y pantalla Revisión: elige las fotos que más enseñan al modelo, las pre-etiqueta y deja corregirlas rápido | [cola-revision.md](cola-revision.md) |
| 16 | `fix: estilos de Revisión…` | Arreglos encontrados al escribir esta guía (ver abajo) | — |

Archivos nuevos en el backend: `obra/` (`activity.py`, `detection_filters.py`, `daily_report.py`, `periods.py`, `quality.py`, `work_state.py`, `heatmap.py`, `backup.py`, `weekly_report.py`, `passing_vehicles.py`, `review_queue.py`, `reid_eval.py`). En el frontend: componentes nuevos para línea de tiempo, mapa de calor, comparar y revisión en `frontend/src/`.

### Dónde mirar con más cuidado

- **`obra/work_state.py`** decide trabajando o parada con reglas de cambio de píxeles. Se validó a ojo con 12 fotos reales; es una estimación, y así lo dice la interfaz.
- **`obra/backup.py`** es la única parte que mueve archivos del volumen. Restaurar verifica todo en una carpeta temporal, rechaza rutas peligrosas y solo reemplaza con `--replace`.
- **`obra/review_queue.py`** es el archivo más grande (unas 800 líneas). Nunca mete fotos del conjunto de prueba congelado en un lote.
- **`obra/api.py`** suma rutas nuevas de solo lectura y una de escritura para guardar revisiones, con la misma protección de origen que ya tenía.

## Arreglos incluidos en esta revisión

Al probar el recorrido de arriba aparecieron tres fallos. Van en un commit aparte («fix: estilos de Revisión, vista previa a medias y fuentes del mapa de calor en Docker») para revisarlos solos:

1. **Pantalla Revisión sin estilos en escritorio.** Al unir «Comparar» y «Revisión» quedó una llave sin cerrar en `styles.css`, y Angular descartaba los estilos de Revisión: las cajas salían fuera de la foto.
2. **«No se pudo cargar esta fotografía» la primera vez.** Si dos pedidos pedían a la vez una vista previa que aún no existía, uno recibía el JPEG a medias. Ahora se escribe en un archivo temporal y se renombra. Este fallo venía de antes del PR. Se agregó una prueba con 8 pedidos simultáneos.
3. **Letras rotas en la leyenda del mapa de calor dentro de Docker.** La imagen no tenía fuentes. Ahora instala `fonts-dejavu-core`.

## Qué queda fuera de Git

Todo esto está en `.gitignore` y `.dockerignore` a propósito. Quien quiera los datos reales tiene que pedirlos aparte.

| Qué | Dónde | Por qué |
| --- | --- | --- |
| Fotos de las cámaras | Google Drive, o la carpeta de `OBRA_IMAGES_PATH` | Son datos de las obras y pesan mucho |
| Fotos, anotaciones e informes del piloto | `data/maquinaria-audit/` | Datos reales |
| Fotos y etiquetas del reentrenamiento | `data/train-real/` | Datos reales |
| Pesos de los modelos (SiteSense, YOLO11n, `obra-real-y11s.pt`, DINOv2 ONNX) | `models/` | Pesan cientos de MB y algunos tienen licencia propia |
| Resultados: detecciones, revisiones, índices, colas, informes | Volumen Docker `results` (`/data`) | Se regeneran con los comandos; se respaldan con `obra backup` |
| Configuración y enlaces privados | `.env` | Solo se versiona `.env.example`, vacío |

`bash scripts/check-secrets.sh` revisa con Gitleaks que nada de eso se cuele en un commit.

## Qué falta

- **Pruebas automáticas en GitHub (CI).** El commit que agrega `.github/workflows/pruebas.yml` (pytest y compilación de Angular en cada push y PR) está listo, pero GitHub rechazó el push porque las credenciales de la PC de Kenneth no tienen el permiso `workflow`. Hay dos salidas: que Ignacio lo suba desde su cuenta, o que Kenneth renueve su token con ese permiso. El patch está en la carpeta del proyecto como `0003-ci-pruebas-github.patch`.
- **Descripción del PR.** En GitHub todavía describe solo `reid-evaluate`. Se puede reemplazar por un enlace a esta guía.
- **Evaluar el buscador de dragas con datos reales.** `reid-evaluate` funciona, pero no hay registros de qué unidad física sale en cada foto. Sin eso, las cifras de identidad no se pueden calcular. La identidad solo se confirma con evidencia (placa, número económico, registro de la obra).
- **Detector.** El visor sigue con SiteSense YOLO26l. El modelo propio reentrenado aún no lo supera en todo y queda como experimental. El siguiente paso es llegar a 500–800 fotos etiquetadas con la cola de Revisión y repetir la prueba con un conjunto más grande.
- **Detalle menor.** Con una foto de referencia chica (menos de unos 600 px de ancho), la leyenda del PNG del mapa de calor se encima con el título. Con las fotos reales de las cámaras no pasa.

## Cómo se verificó esta guía

El 28 de noviembre de 2026, sobre `b35c74a` más el commit de arreglos: `docker build --target test` dio 173 pruebas aprobadas, y los pasos 2 y 3 se recorrieron en Chromium con las dos obras sintéticas. La instalación de fuentes del Dockerfile se simuló copiando las mismas fuentes DejaVu, porque el entorno de prueba no tenía salida a los repositorios de Debian.
