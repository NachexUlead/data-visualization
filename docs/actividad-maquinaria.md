# Línea de tiempo de maquinaria por obra

En **Maquinaria** (http://127.0.0.1:8000/maquinaria/), debajo del visor, la sección **Línea de tiempo de maquinaria** resume las detecciones de draga y vagoneta por día. Funciona también en la colección **Obra** cuando su detección incluye esas clases. No necesita saber cuál draga es cuál.

## Qué muestra

- **Tarjetas por clase:** días con la clase, fotos donde aparece, horas aproximadas de actividad, máximo de máquinas en una misma foto y primer y último día.
- **Fotos revisadas:** días con detección procesada, fotos sin procesar y fotos sin fecha. Las fotos sin fecha quedan fuera de la línea.
- **Tabla por día:** una franja de 24 horas. La mitad superior de cada hora se pinta si hubo draga y la inferior si hubo vagoneta. Una hora con borde punteado no tiene fotos; una celda clara tiene fotos sin maquinaria.
- **Navegación:** la fecha abre ese día en el visor. El horario de cada clase abre la primera foto del día donde aparece.
- **Confianza mínima:** por defecto usa la del modelo. Se puede subir a 0,50 o 0,70 para descartar cajas dudosas; las cajas por debajo del umbral del modelo no se guardaron, así que bajar el umbral no las recupera.
- **Descargar CSV:** una fila por día, separada por punto y coma y con coma decimal, lista para Excel en español.

## Cómo se estiman las horas

Cada foto con la clase cuenta la mitad del tiempo hasta la foto anterior y la mitad hasta la siguiente del mismo día. Cada intervalo entre fotos se limita a `gap_minutes` de la configuración (120 por defecto), así que un hueco largo sin fotos no se convierte en horas de trabajo. Los tramos que se solapan se unen. Una foto aislada sin vecinas cuenta como avistamiento, sin horas. Con pocas fotos por día la cifra es gruesa: indica en qué parte del día hubo maquinaria, no un registro de horas máquina.

«A la vez» es el máximo de cajas de la clase en una misma foto. Sirve como límite inferior del número de máquinas presentes; no cuenta unidades distintas a lo largo del día.

## Trabajando o parada

Con `obra --config CONFIG work-state` cada draga detectada se compara con las fotos vecinas de la misma cámara y las horas se reparten entre trabajando, parada y sin dato. Ver [trabajo-parada.md](trabajo-parada.md).

## API

| Ruta | Parámetros opcionales | Respuesta |
| --- | --- | --- |
| `GET /api/activity` | `min_score` (0–1), `gap_minutes` (1–1440) | `classes`, `parameters`, `summary`, `days[]` con `hours[24]` y `by_class` |
| `GET /api/activity.csv` | los mismos | CSV por día |

En Maquinaria las rutas llevan el prefijo `/maquinaria`. Solo leen la detección activa ya guardada; no ejecutan el detector. Si cambia la muestra o el inventario, la detección queda invalidada y la línea de tiempo aparece vacía hasta volver a procesar.

## Pruebas

- `tests/test_activity.py`: horas, conteos, umbral, días sin procesar, fotos sin fecha y CSV.
- `tests/browser_activity.cjs`: recorrido en Chromium contra un servidor en marcha. Con Docker, igual que `browser_timeline.cjs`:

~~~bash
docker run --rm --network container:obra-en-el-tiempo-obra-1 -v "$PWD/tests/browser_activity.cjs:/qa/browser_activity.cjs:ro" obra-browser-qa:temporary node /qa/browser_activity.cjs
~~~
