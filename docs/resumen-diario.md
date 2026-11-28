# Resumen diario y alertas por obra

Resume cada día de una obra en una sola fila: cuántas horas hubo draga, cuántas vagonetas se vieron a la vez, cuántas fotos llegaron frente a las esperadas y si alguna cámara dejó de mandar fotos de día. Lee el inventario y la detección activa que ya están guardados; no ejecuta el detector ni envía nada fuera del equipo.

## Cómo sacarlo

Desde la línea de comandos, para una o varias obras (cada una con su configuración):

~~~bash
# Un día, imprime el Markdown en pantalla
obra --config config.local.json daily-report --date 2026-11-27

# Varias obras y un rango; escribe resumen-diario-<fechas>.md y .csv en la carpeta indicada
obra daily-report --obra-config config.proeri.json --obra-config config.ticaban.json \
  --from 2026-11-01 --to 2026-11-27 --output data/informes
~~~

Con Docker: `docker compose exec obra obra --config "$OBRA_CONFIG" daily-report --date 2026-11-27`.

Desde el servicio `obra` (puerto 8000), con el prefijo `/maquinaria` para la colección de Maquinaria:

| Ruta | Respuesta |
| --- | --- |
| `GET /api/daily-report` | JSON con `parameters`, `summary` y `days[]` (máquinas, fotos, cámaras y alertas) |
| `GET /api/daily-report.md` | El mismo resumen en Markdown, listo para pegar en un chat o correo |
| `GET /api/daily-report.csv` | Una fila por día; punto y coma y coma decimal para Excel en español |

Parámetros opcionales: `date_from`, `date_to` (AAAA-MM-DD), `camera_down_hours` e `include_filtered`.

Si la obra tiene `detection_filters` (ver [filtro-detecciones.md](filtro-detecciones.md)), el resumen cuenta igual que la línea de tiempo: deja fuera las cajas filtradas (fuera de zona, objeto fijo, draga aislada) y lo dice en una línea al inicio con cuántas descartó. Para contar todo, `include_filtered=true` en la ruta o `--include-filtered` en el comando.

## Qué significa cada columna

- **Horas con draga:** las mismas horas aproximadas de la línea de tiempo de maquinaria (cada foto con draga cuenta la mitad del hueco hasta sus vecinas, con tope `gap_minutes`).
- **Vagonetas a la vez:** máximo de cajas de vagoneta en una sola foto. Es un mínimo de máquinas presentes, no unidades distintas.
- **Fotos de día / esperadas:** fotos tomadas dentro del horario de luz frente a las que debería haber mandado cada cámara. Una carpeta de fotos cuenta como una cámara.
- **Mayor hueco:** el tramo de luz más largo sin fotos de una misma cámara, contando desde el inicio y hasta el fin del horario de luz.

## Alertas

| Alerta | Cuándo salta |
| --- | --- |
| Cámara caída | Una cámara pasó más de `camera_down_hours` (3 h por defecto) de luz sin fotos. Dice de qué hora a qué hora. |
| Sin fotos de día | Una cámara no mandó ninguna foto de día. Los días sin fotos dentro del periodo también aparecen. |
| Pocas fotos | Llegó menos de `low_coverage` (50 %) de lo esperado. |
| Fotos sin procesar | Hay fotos del día sin detección; las horas de maquinaria pueden quedarse cortas. |
| Cámara movida | `obra quality` marcó fotos del día que no coinciden con la vista de referencia de su tramo (otra escena, encuadre corrido o apuntando al techo, alero o cielo) o con sus vecinas. Dice cuántas de cuántas y de qué hora a qué hora. Ver [camara-movida.md](camara-movida.md). |

La alerta de cámara movida necesita `quality.json`. Sin él, el Markdown dice «Cámara movida: sin revisar». El CSV trae al final la columna `camara_movida` (sí/no).

El día en curso solo cuenta las horas de luz ya transcurridas, así que no avisa de fotos que todavía no tocaba tomar.

## Configuración

Todo es opcional, en la clave `daily_report` del JSON de la obra:

~~~json
"daily_report": {
  "obra_name": "Proeri",
  "daylight": [6, 18],
  "photo_interval_minutes": 30,
  "camera_down_hours": 3,
  "low_coverage": 0.5
}
~~~

Si no se indica `photo_interval_minutes` (ni `expected_photos_per_day`), el intervalo se estima con la mediana de los huecos entre fotos seguidas de una misma cámara y el informe lo marca como «estimado». Si no se indica `obra_name`, se usa el nombre de la carpeta de Drive o de la carpeta de fotos.

## Pruebas

`tests/test_daily_report.py`: horas con draga, vagonetas, fotos esperadas estimadas y configuradas, cámara caída, días sin fotos, día en curso, filtros de fecha, Markdown, CSV, rutas de la API y el comando con dos obras. `tests/test_camera_moved.py`: la alerta de cámara movida.
