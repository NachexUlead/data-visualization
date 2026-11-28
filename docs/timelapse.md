# Video timelapse por obra y vista

Arma un MP4 corto con las fotos **útiles** de una vista de cámara, listo para compartir. Puede dibujar las cajas de draga y vagoneta y el estado **trabajando / parada**. No corre el detector: usa el inventario, el control de calidad y la corrida activa que ya existen.

## Qué fotos entran

- **Una vista a la vez:** las vistas de `detection_filters` (por ruta y fechas, aunque la foto no se haya pasado por el detector) o, sin ellas, la carpeta de cada cámara. Mezclar cámaras haría saltar el encuadre.
- **Fuera:** fotos sin fecha y hora, de un periodo de cámara `usable: false`, de noche (según `daylight`; si la configuración no lo trae, se usa 06:00–18:00) y las que `obra quality` marcó como oscuras, sobreexpuestas, sin contraste, borrosas o con encuadre distinto.
- **Opcional:** solo fotos con maquinaria, un espaciado mínimo entre fotos (por ejemplo, una por hora) y un máximo de cuadros repartidos parejo en el rango.
- Las cajas son las mismas de la línea de tiempo: confianza igual o mayor a la del modelo y sin las que descarta el filtro de zonas (salvo `include_filtered`). El estado trabajando / parada sale de `obra work-state`; si está desactualizado, el visor lo avisa y el video sale sin estado.
- Cada foto se gira según su cámara (`camera_rotation`, `camera_periods` o el giro de la detección).

En cada cuadro aparece una franja abajo con la obra, la vista y la fecha y hora de la foto, y con el estado si se pidió: «Draga trabajando», «Draga parada» o «Draga sin dato».

## Por partes, para cuidar el disco

- El video se escribe en partes de `part_frames` fotos (480 por omisión: 1 minuto a 8 fotos por segundo). Cada foto se abre, se dibuja y pasa directo al codificador: no se guardan imágenes intermedias.
- Antes de cada parte se mira el espacio libre. Si después de la parte quedarían menos de `min_free_mb` (500 MB por omisión), se detiene, conserva las partes hechas y explica cuánto falta.
- Si se corta (falta de espacio, cancelación o un reinicio), volver a exportar con las mismas opciones **retoma** desde la parte que falta.
- Con «Unir las partes en un solo archivo» (`--join`), al final se unen sin recodificar y se borran las partes. Unir necesita, por un momento, el doble del espacio del video.
- Video H.264 (`libx264`, crf 26, sin cuadros B) a 1280 px de ancho como máximo; nunca agranda fotos chicas. La estimación que muestra el visor es a propósito algo alta; el tamaño real aparece en la lista al terminar.
- Los videos quedan en `resultados/timelapses/<nombre>/` dentro del volumen `results`. `obra backup` no los copia porque se vuelven a generar.

## En el visor

En la colección principal y en Maquinaria (http://127.0.0.1:8000/maquinaria/), debajo del mapa de calor, aparece **Video timelapse**: fechas, vista, espaciado, velocidad y las casillas de cajas, trabajando/parada, solo con maquinaria, noche y unir partes. Muestra cuántas fotos entran, la duración, el tamaño estimado y el espacio libre. **Generar video** trabaja en segundo plano con barra de avance y **Cancelar**. Los videos hechos se pueden ver, descargar (una parte o el MP4 completo) y **Borrar** para liberar espacio. Desde el visor el máximo es 5000 fotos; para más, usar la línea de comandos.

## API

En `/api/...` y en `/maquinaria/api/...`:

- `GET /api/timelapse`: plan sin generar nada. Parámetros: `date_from`, `date_to`, `view`, `fps`, `every_minutes`, `max_frames`, `boxes`, `work_state`, `classes`, `include_filtered`, `include_night`, `only_machines`, `part_frames`, `width`.
- `POST /api/timelapse`: inicia la exportación (JSON con los mismos campos y `join`). Responde 202; una a la vez.
- `GET /api/timelapse/job` y `POST /api/timelapse/cancel`: avance y cancelación.
- `GET /api/timelapse/exports`, `GET /api/timelapse/exports/{nombre}/{archivo}.mp4` y `DELETE /api/timelapse/exports/{nombre}`.

## Línea de comandos

```bash
obra --config config.maquinaria.json timelapse --from 2026-03-01 --to 2026-03-31 --dry-run
obra --config config.maquinaria.json timelapse --from 2026-03-01 --to 2026-03-31 --every-minutes 60 --work-state --join
docker compose exec obra obra timelapse --view frente --boxes --part-frames 240 --min-free-mb 2000
```

`--dry-run` solo muestra cuántas fotos entran, por qué quedan fuera las demás, la duración y el tamaño estimado.

## Dependencia

Usa PyAV (`av`, ~35 MB, trae su propio FFmpeg con H.264). Queda en `requirements.lock`, así que la imagen `obra` lo instala sola; no hace falta otro contenedor ni instalar FFmpeg.

## Pruebas

- `tests/test_timelapse.py`: selección de fotos útiles, vistas, espaciado, calidad y periodos, dibujo y giro, partes, reanudación, falta de espacio, cancelación, unión, API, respaldo y CLI.
- `tests/browser_timelapse.cjs`: recorrido en Chromium contra `tests/browser_timelapse_fixture.py` (fotos sintéticas):

```bash
python tests/browser_timelapse_fixture.py &
OBRA_BASE_URL=http://127.0.0.1:8000/ node tests/browser_timelapse.cjs
```
