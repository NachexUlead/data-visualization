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
| `otra_escena` | Correlación < `min_reference_correlation` (0,35) | La escena no se parece a la vista de referencia |
| `techo_o_alero` | Correlación baja y al menos `min_flat_gain` (25 %) más de celdas lisas que la referencia | Parece apuntar al techo, al alero o al cielo |
| `desplazada` | La escena se parece pero está corrida más de `max_reference_shift_pct` (10 %) del ancho o del alto | Dice cuánto y hacia dónde |

Los tres umbrales van en `quality_thresholds`. Con imágenes sintéticas, la misma vista con ruido y un corrimiento de 1 % da 0,6–0,98, otra escena da ≈0,15 y un techo que tapa el 70 % del cuadro da ≈0,2.

## Rachas largas: ¿tramo nuevo?

Si 6 fotos seguidas o más, en al menos 2 días, salen movidas, `quality.json` (y la salida del comando) las lista en `suggested_breaks` con la primera foto. Suele ser una reubicación de la cámara (como proeri v1 → v2 → v3). Si la vista nueva sirve, se declara un periodo nuevo desde esa fecha y se vuelve a correr `obra quality`; si no, se declara `usable: false`.

## Pendiente: calibrar con fotos reales

Los umbrales se probaron con escenas sintéticas. Falta correr `obra quality` en la PC sobre Ticabán (T2 debe salir `techo_o_alero` u `otra_escena`, T1 limpio), proeri 2026-02-24 (cielorraso) y los cambios v1 → v2 → v3, y Limoncito L3 con su deriva de ~1 % (no debe marcarse). Si T1 marca fotos buenas, bajar `min_reference_correlation`.

## Pruebas

`tests/test_camera_moved.py`: los tres tipos de cambio, el tramo según periodos y carpetas diarias, una cámara movida dos días que las vecinas aceptan, la referencia declarada y la automática, la caché vieja sin mapa de bordes y la alerta del resumen diario (JSON, Markdown y CSV).
