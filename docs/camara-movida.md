# Cámara movida o apuntando al techo

`obra quality` compara cada foto de día con la **vista de referencia de su tramo de cámara** y la marca `camara_movida` cuando no coincide. Así se detectan la cámara que quedó apuntando al alero (Ticabán, 17 sep 2025), al cielorraso (proeri, 24 feb 2026) o corrida tras una visita del técnico, aunque se quede así varios días. La marca `encuadre`, que compara con las fotos vecinas, no ve ese caso porque acepta un cambio que dura.

Las fotos marcadas quedan fuera de `obra sample`, de la cola de revisión y de todo lo que usa el filtro de fotos, y el [resumen diario](resumen-diario.md) da la alerta «Cámara movida».

## Tramos y referencia

- **Tramo:** el primer periodo de `camera_periods` que coincide con la foto y no es `usable: false` (ver [camaras-obra.md](camaras-obra.md)). Sin periodos, el tramo es la cámara entera: la carpeta sin las subcarpetas diarias (`20251006`, `2026-02-12`), así que las carpetas por día de proeri o Limoncito cuentan como una sola cámara.
- **Referencia:** la foto que declara el periodo en `reference`, por ejemplo `"reference": "20251006/20251006-115522.jpg"`. Si no se declara, o la declarada no está o es oscura o borrosa, se usa la foto del tramo más parecida a las demás (entre 25 repartidas en el tiempo). Las fotos oscuras, sobreexpuestas, sin contraste o borrosas no se comparan.

`quality.json` guarda en `references` qué foto se usó en cada tramo y si fue «configurada» o «automática». Conviene abrirla en el visor una vez por tramo.

## Cómo se compara

Cada foto, ya girada según su periodo, se reduce a un mapa de bordes de 24×18 celdas. Se busca el corrimiento (hasta 4 celdas, ≈17 %) que mejor la alinea con la referencia y se mide la correlación. Resultado en `view_check`:

| Tipo | Cuándo | Texto en `reasons` |
| --- | --- | --- |
| `otra_escena` | Correlación < `min_reference_correlation` (0,25) | La escena no se parece a la vista de referencia |
| `techo_o_alero` | Correlación baja y al menos `min_flat_gain` (25 %) más de celdas lisas que la referencia | Parece apuntar al techo, al alero o al cielo |
| `desplazada` | La escena se parece pero está corrida más de `max_reference_shift_pct` (15 %) del ancho o del alto | Dice cuánto y hacia dónde |

Los tres umbrales van en `quality_thresholds`. Con imágenes sintéticas, la misma vista con ruido y un corrimiento de 1 % da 0,6–0,98, otra escena da ≈0,15 y un techo que tapa el 70 % del cuadro da ≈0,2.

## Rachas largas: ¿tramo nuevo?

Si 6 fotos seguidas o más, en al menos 2 días, salen movidas, `quality.json` (y la salida del comando) las lista en `suggested_breaks` con la primera foto. Suele ser una reubicación de la cámara (como proeri v1 → v2 → v3). Si la vista nueva sirve, se declara un periodo nuevo desde esa fecha y se vuelve a correr `obra quality`; si no, se declara `usable: false`.

## Calibración con fotos reales (28 nov 2026)

Corrí `obra quality` con 12 combinaciones de umbrales (parecido 0,20 / 0,25 / 0,30 / 0,35 y corrimiento 10 / 15 / 23 %) sobre tres conjuntos: Ticabán (37 fotos de día, del 5 ago al 17 sep 2025), proeri (777 fotos, del 2 oct 2025 al 17 abr 2026) y 22 fotos de Limoncito L3 (`imagenes_tratadas`, del 13 feb al 17 abr 2026). Elegí **parecido mínimo 0,25 y corrimiento máximo 15 %**, que quedan como valores por omisión.

| Caso | Qué debe pasar | Resultado con 0,25 / 15 % |
| --- | --- | --- |
| Ticabán T2, alero (17 sep 2025) | Marcar | ✓ `desplazada`: parecido 0,39, la escena aparece corrida 22 % hacia abajo |
| Ticabán T1 | Limpio | 1 marcada de 35: 15 sep 10:28, en que la cámara sí aparece corrida y cerca de la obra. A las 11:38 vuelve a su vista. |
| proeri, cielorraso (20 feb a 4 mar 2026) | Marcar | ✓ Todas quedan fuera: casi no tienen bordes, así que salen `sin_contraste` o `borrosa` antes de compararlas |
| proeri v1 → v2 (2 al 8 oct → 9 oct 2025) | Marcar | ✓ Sin periodos, el corte sugerido es «2 al 9 oct, 37 fotos» (parecido 0,13–0,20) |
| proeri v2 → v3 (4 mar 2026) | Marcar | ✓ Corte sugerido desde el 4 o el 5 de marzo |
| proeri con v1, v2 y v3 declarados | Pocas marcas | 3 fotos marcadas en v2, entre el 9 oct y el 16 ene, y 1 en v3. Del 17 ene al 5 feb la cámara se va inclinando de a poco (se ve más pasto y menos puente); de esas fotos se marcan 25 de 99 |
| Limoncito L3 | Limpio | ✗ Con un solo tramo se marcan 5 de 22 (del 13 al 28 feb) |

Qué hacen los otros valores:

- **Parecido 0,30 o 0,35:** se marcan como falsas alarmas entre 12 y 41 fotos buenas de proeri v2. Ahí el puente se construye y el parecido con la referencia baja a 0,35–0,45.
- **Corrimiento 10 %:** se marcan 12 de v2 y las 99 fotos de la inclinación de enero.
- **Corrimiento 23 % o más:** se pierde Ticabán T2, porque solo sale por su corrimiento.

### Limitación: la obra cambia frente a la cámara

En Limoncito L3 la cámara no se movió. Lo que cambió es la obra: en marzo se monta la cercha del techo. Contra una referencia de marzo, las fotos de febrero tienen un parecido de 0,15–0,37. Es el mismo rango que un cambio de vista real (proeri v1 contra v2: 0,13–0,20), así que ningún umbral separa los dos casos. Con una referencia de febrero el problema se invierte y se marcan las 16 fotos de marzo y abril.

El corrimiento que sale en esos casos es siempre el máximo que se busca (22 %). Es un alineamiento forzado, no un movimiento real.

Solución por configuración: partir el tramo cuando la obra cambia mucho. Así L3 queda con **0 marcadas** y un parecido de 0,57–1,0:

```json
"camera_periods": [
  {"name": "L3-sin-techo", "path_prefix": "imagenes_tratadas/", "from": "2026-02-11T12:24:18", "to": "2026-03-01T23:59:59", "rotation": 0},
  {"name": "L3-con-techo", "path_prefix": "imagenes_tratadas/", "from": "2026-03-02T00:00:00", "to": "2026-04-17T13:48:24", "rotation": 0}
]
```

Hay dos mejoras posibles en el código, pero no las hice:

- Descartar un corrimiento que toca el borde de la búsqueda cuando el parecido es bajo.
- Comparar con varias referencias del tramo repartidas en el tiempo.
## Pruebas

`tests/test_camera_moved.py`: los tres tipos de cambio, el tramo según periodos y carpetas diarias, una cámara movida dos días que las vecinas aceptan, la referencia declarada y la automática, la caché vieja sin mapa de bordes y la alerta del resumen diario (JSON, Markdown y CSV).
