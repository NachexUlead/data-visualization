# Veto de retroexcavadoras (dragas dudosas)

En proeri, con el filtro de zona, la draga de SiteSense llega a precisión 0,87. Las falsas que quedan son **retroexcavadoras dentro de la obra**, con confianza 0,70–0,82: SiteSense solo tiene las clases draga y vagoneta, así que no puede decir «esto es una retro». El modelo reentrenado con 271 fotos reales sí tiene la clase `retroexcavadora`.

El veto junta los dos sin reentrenar: si una caja **draga** de SiteSense se solapa (IoU ≥ 0,5) con una **retroexcavadora** del reentrenado con confianza ≥ X, la caja queda como `backhoe_doubt` («dudosa: retroexcavadora»), un estado más del [filtro de detecciones](filtro-detecciones.md).

- La detección de maquinaria y su corrida (`run.json`) no cambian. El visor sigue con SiteSense.
- Como los demás estados filtrados, la draga dudosa no cuenta en la línea de tiempo, el resumen diario, el informe semanal ni el mapa de calor. «Ver también lo filtrado» la muestra punteada con el motivo, y «Incluir lo filtrado» la vuelve a contar.
- Una caja que ya estaba fuera de zona o era vehículo de paso conserva ese motivo.
- Solo se tocan dragas (`classes`). Las vagonetas nunca se vetan por omisión.

## 1. Correr la capa del reentrenado

```bash
obra --config CONFIG backhoe-layer --model /models/obra-real.pt
# en Docker, con la imagen de detección (los pesos en OBRA_MODELS_PATH):
docker compose -f compose.yaml -f compose.maquinaria.yaml -f compose.detection.yaml run --rm --no-deps obra \
  obra --config /audit/holdout-config.json backhoe-layer --model /models/obra-real.pt
```

- Corre solo sobre las fotos de la corrida activa, con el mismo giro que usó la detección en cada foto. Las cajas se guardan en las coordenadas de la foto original.
- Guarda en `backhoe-layer.json` (carpeta de resultados) las cajas `retroexcavadora` desde confianza **0,10** (`--confidence`). Ese piso bajo es a propósito: así se pueden medir varios umbrales sin volver a correr el modelo. El umbral que de verdad veta es `min_confidence`.
- Caché por foto en `backhoe-layer/<firma>/`: la segunda vez solo procesa fotos nuevas o cambiadas.
- Rechaza pesos sin clase retroexcavadora (por ejemplo, SiteSense). Si los pesos usan otro nombre de clase, se agrega en `review_queue.class_map` (ya reconoce `backhoe` y `backhoe_loader`).
- No descarga pesos.

## 2. Configuración

```json
"detection_filters": {
  "views": [...],
  "backhoe_veto": {"min_confidence": 0.5, "iou": 0.5, "classes": ["draga"]}
}
```

| Clave | Por omisión | Qué hace |
|---|---|---|
| `min_confidence` | 0,5 (**provisional**) | Confianza mínima de la retroexcavadora del reentrenado para vetar. Se elige con la medición de abajo. |
| `iou` | 0,5 | Solape mínimo entre la caja de draga y la de retroexcavadora. |
| `classes` | `["draga"]` | Clases de SiteSense que se pueden vetar. |

- Con la capa presente y `detection_filters` configurado, el veto está activo con esos valores. `"backhoe_veto": false` lo apaga.
- Sin la capa, el filtro hace exactamente lo mismo que antes (el resumen ni siquiera tiene la llave `backhoe_doubt`).
- Para usar solo el veto, sin zonas: `"detection_filters": {"backhoe_veto": {"min_confidence": 0.6}}`.

## 3. Elegir X (umbral) en la prueba congelada

X no se elige a ojo. El hilo «Validar detección de dragas» arma en la PC una prueba congelada (~150 fotos, ≥ 50 con draga y ≥ 50 negativos difíciles, días que no se usaron para entrenar). Ahí se mide así:

1. Hacer que la muestra activa sea la prueba congelada y correr SiteSense sobre ella (la corrida de siempre).
2. Correr la capa: `obra --config CONFIG backhoe-layer --model /models/obra-real.pt`.
3. Recorrer umbrales:

```bash
obra --config CONFIG backhoe-veto-sweep --labels prueba-congelada.json
# otros umbrales: --threshold 0.45 --threshold 0.55 ... ; otro solape: --iou 0.4
```

`--labels` es un manifiesto con el formato de `detection-dataset` (`images` con `path` o `source_sha256`, `complete` y `boxes_by_class`), el mismo que produce `obra review-manifest`. Las rutas se cruzan con el inventario (da igual `\` o `/`). Sin `--labels` usa las anotaciones completas de la muestra.

Imprime una tabla y guarda `backhoe-veto-sweep.json`:

```
34 fotos anotadas (prueba-congelada.json), IoU veto ≥ 0.5
umbral     P %    R %   F1 %   VP  FP  omit  vetadas (falsas / verdaderas / retro real)
sin veto   87.0   94.1   90.4   16   2     1  0 (0 / 0 / 0)
0,5        94.1   94.1   94.1   16   1     1  1 (1 / 0 / 1)
...
```

*(Números ilustrativos, no medidos.)*

- Cada fila aplica **el filtro completo** de la configuración (zonas, aislada, objeto fijo, vehículos de paso) más el veto con ese umbral, así el número es el que verá el visor. «sin veto» es la base.
- «vetadas» separa cuántas cajas quitadas eran falsas dragas (lo que se quiere), cuántas eran **dragas verdaderas** (lo que se pierde) y cuántas coincidían con una retroexcavadora anotada.
- `suggested.no_true_loss`: el umbral más bajo (el que más veta) que no se come ninguna draga verdadera. `suggested.best_f1`: el de mejor F1. Son guías: la decisión la toma una persona mirando la tabla.

**Cómo decidir.** Preferir el umbral que no pierde dragas verdaderas mientras quite la mayoría de las falsas. Si hay que elegir entre perder una draga verdadera o dejar una falsa, perder la verdadera es peor: la línea de tiempo mostraría la obra sin draga. Con pocas dragas en la prueba (hoy 9 en la prueba del reentrenado), un cambio de una caja mueve mucho el porcentaje: anotar el número de dragas junto al resultado y repetir cuando la prueba crezca. Mirar también las tres obras por separado (correr el barrido con la colección de cada una), porque Limoncito no tiene dragas y ahí el veto solo puede ayudar.

Después de elegir X, ponerlo en `backhoe_veto.min_confidence` de cada configuración y correr `obra --config CONFIG detection-filter-report`: la lista de cajas quitadas trae `backhoe` con la confianza y el solape de la retro que la vetó, para revisarlas a mano.

Estas métricas son de detección. No se mezclan con las de Re-ID.

## Pruebas

```bash
python -m pytest tests/test_backhoe_veto.py
```

Fotos sintéticas y un YOLO falso: la regla (umbral, solape, apagado, prioridad de la zona, aislada), el comando de la capa (giro, caché, clases), el visor y la línea de tiempo, el barrido con anotaciones de la muestra y con manifiesto, y la CLI.
