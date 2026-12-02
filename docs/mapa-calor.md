# Mapa de calor de uso del terreno

Muestra **dónde** estuvieron las dragas y las vagonetas en un rango de fechas, pintado sobre una foto de la misma cámara. Sirve para ver qué partes del terreno se usaron más y para compartir una sola imagen con el equipo.

No corre el detector: lee las cajas ya guardadas de la corrida activa, igual que la línea de tiempo y el resumen diario.

## Cómo se calcula

- Se toma **una vista de cámara** (las vistas de `detection_filters`). Mezclar vistas no tiene sentido porque cada una mira un terreno distinto. Sin `detection_filters`, todas las fotos forman una sola vista.
- La imagen se divide en una rejilla de 96 columnas. Cada foto procesada del rango marca las celdas que cubren sus cajas de draga o vagoneta. Si dos cajas se tocan en la misma foto, la celda cuenta **una vez**.
- El valor de cada celda es el **porcentaje de fotos procesadas** en las que hubo una máquina ahí. Azul claro es poco uso; azul oscuro, mucho.
- No cuenta las cajas que descarta el filtro de zonas, objetos fijos o dragas aisladas (como la línea de tiempo). Con `include_filtered=true` o `--include-filtered` se cuentan todas.
- Solo cuenta cajas con confianza igual o mayor a la del modelo (o a `min_score` si se pide uno mayor).
- **Límite:** una caja es un rectángulo alrededor de la máquina. El mapa dice dónde estuvo la máquina en la foto, no su huella exacta en el suelo, y la perspectiva hace que lo lejano ocupe menos.

La foto de fondo es, si no se elige otra, una foto de día (9 a 15 h) del rango con la menor cantidad de máquinas, lo más cerca posible de la mitad del rango. Se muestra en gris aclarado para que el color sea solo el dato. Si la vista tiene zona de obra, se dibuja su contorno.

## En el visor

En Maquinaria (http://127.0.0.1:8000/maquinaria/) y en la colección principal aparece, debajo de la línea de tiempo, el bloque **Mapa de calor de maquinaria**: fechas desde y hasta, tipo de máquina, vista (si hay más de una), «Contar también lo filtrado» y **Descargar PNG**. El enlace de la foto de fondo la abre en el visor.

## API

Ambas rutas existen en `/api/...` y en `/maquinaria/api/...`. Parámetros opcionales: `date_from`, `date_to` (AAAA-MM-DD), `classes` (`draga`, `vagoneta` o `draga,vagoneta`), `view`, `include_filtered`, `min_score`, `reference` (id de foto de fondo).

- `GET /api/heatmap`: cifras en JSON (fotos procesadas, fotos con maquinaria, celda máxima, punto más usado, vistas disponibles y la rejilla).
- `GET /api/heatmap.png`: la imagen lista para compartir, con leyenda. Acepta además `rotation=0|180`; por omisión usa el giro con el que se corrió la detección.

## Línea de comandos

```bash
obra --config config.maquinaria.json heatmap --from 2025-09-01 --to 2025-09-30
obra --config config.maquinaria.json heatmap --class draga --view frente --output informes/
```

Escribe `mapa-calor-<vista>-<desde>_<hasta>.png` y un `.json` con las cifras en `resultados/mapas-calor/` (o en `--output`).

## Pruebas

- `tests/test_heatmap.py`: conteo por foto, rango de fechas, clases, vistas, filtro, foto de fondo, API, giro y CLI.
- `tests/browser_heatmap.cjs`: recorrido en Chromium contra `tests/browser_heatmap_fixture.py` (fotos sintéticas):

```bash
python tests/browser_heatmap_fixture.py &
OBRA_BASE_URL=http://127.0.0.1:8000/ node tests/browser_heatmap.cjs
```
