# Informe semanal por obra

Una página por obra y semana (lunes a domingo) para mostrar al equipo cómo fue la semana. Junta en un solo lugar lo que ya calcula el visor:

- **Resumen arriba**: horas aproximadas con draga en las fotos (y la diferencia con la semana anterior), horas trabajando / parada / sin dato, máximo de vagonetas a la vez, fotos recibidas frente a las esperadas y alertas de cámara.
- **Línea de tiempo de la semana**: una fila por día y un cuadro por hora. La draga arriba (llena si trabaja, rayada si está parada, solo borde si no hay dato) y las vagonetas abajo. Solo se dibujan las horas de luz y las que tienen fotos.
- **Día por día**: fotos de día frente a esperadas, horas con draga, primera y última vez que se vio, trabajando / parada / sin dato, vagonetas a la vez, mayor hueco sin fotos y alertas. Los días con cámara caída salen en rojo.
- **Alertas de cámara** y **límites del informe** en lenguaje sencillo.
- **Mapa de calor** de la semana sobre una foto de la obra (la vista con más fotos).

No corre el detector ni calcula nada nuevo: lee la detección activa, `work-state.json` y el inventario, igual que la línea de tiempo, el resumen diario y el mapa de calor. Las cajas descartadas por `detection_filters` no cuentan, salvo con `include_filtered`. No se envía nada fuera del equipo.

## Cómo abrirlo

**En el visor**: en la línea de tiempo de maquinaria, botón **Informe semanal**. Se abre la semana de la foto más reciente, con botones para ir a la semana anterior o siguiente y uno para **Imprimir o guardar PDF** (usa el diálogo de impresión del navegador; el diseño está preparado para A4).

**Por dirección** (puerto 8000, también bajo `/maquinaria`):

| Ruta | Qué devuelve |
| --- | --- |
| `/api/weekly-report.html?week=2025-W46` | La página. `week` acepta `AAAA-Www` o cualquier fecha `AAAA-MM-DD` de esa semana. `download=true` la descarga como archivo. |
| `/api/weekly-report?week=2025-W46` | Las mismas cifras en JSON (sin la imagen). |

Ambas aceptan `include_filtered=true`.

**Por comando** (deja archivos para mandar por correo o guardar):

```bash
obra --config CONFIG weekly-report                     # semana de la foto más reciente
obra --config CONFIG weekly-report --week 2025-11-19    # la semana que contiene ese día
obra --config CONFIG weekly-report --all-weeks          # una por cada semana con fotos
obra weekly-report --obra-config proeri.json --obra-config ticaban.json --output informes
```

Escribe `informe-semanal-<obra>-<semana>.html` y su `.json` en `resultados/informes-semanales/` (o en `--output`). En Docker:

```bash
docker compose run --rm obra obra weekly-report --week 2025-W46
```

El HTML es un solo archivo: estilos y mapa de calor van dentro, no carga nada de internet y se abre sin conexión. Para el PDF, abrirlo en el navegador e imprimir como PDF.

## Qué tener listo para que salga completo

1. Detección corrida sobre las fotos de esa semana (`obra detect`). Sin detección, el informe solo trae fotos y alertas de cámara.
2. `obra work-state` después de la detección, para las horas trabajando / parada. Si no está, el informe lo dice y lo omite.
3. Si se conoce, `daily_report.photo_interval_minutes` en la configuración de la obra (si no, se estima) y `daily_report.obra_name` para el título.

## Límites (los mismos que imprime la página)

- La detección es aproximada: puede perder una máquina lejana, tapada o de noche, o marcar algo que no es.
- No identifica unidades. «A la vez» es el máximo de cajas en una sola foto; dos días con draga pueden ser la misma o dos distintas.
- Las horas no son horas máquina: cada foto con draga cuenta la mitad del hueco hasta sus vecinas, con tope `gap_minutes`. Las horas sin fotos no se cuentan.
- Trabajando / parada es una estimación por cambio entre fotos seguidas; tráfico que ningún detector marca puede contar como trabajo (ver [trabajo-parada.md](trabajo-parada.md)).
- El mapa de calor marca los rectángulos alrededor de cada máquina, no la huella exacta.

## Pruebas

`tests/test_weekly_report.py` usa una obra sintética de dos semanas (`tests/weekly_report_fixture.py`: fotos dibujadas, detecciones inventadas, cámara caída el miércoles). `python tests/weekly_report_fixture.py CARPETA` crea esa obra para ver el informe de ejemplo con `OBRA_CONFIG=CARPETA/config.json`.
