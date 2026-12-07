# Cola de revisión y pre-etiquetado

Objetivo: pasar de unas 270 fotos etiquetadas a 500–800 sin revisar al azar. La cola elige las fotos que más le enseñan al modelo, las pre-etiqueta con los dos modelos y las lleva a una pantalla rápida del visor. Cada guardado actualiza el manifiesto de `obra detection-dataset`.

Clases: **draga, retroexcavadora, manipulador, grúa, vagoneta**.

## 1. Armar un lote

```bash
obra --config CONFIG review-queue \
  --model sitesense=/models/sitesense-yolo26l.pt \
  --model obra-real=/models/obra-real-y11s.pt \
  --frozen-test /data/prueba-congelada.txt \
  --exclude /data/train-real/manifest.json \
  --dino /models/dinov2-small.onnx
```

Necesita la imagen con detector (`compose.detection.yaml`), porque corre los modelos en CPU.

- `--model NOMBRE=RUTA.pt` se repite. El primero es la referencia para el filtro de vecinas. Las etiquetas de los pesos se traducen a las cinco clases (`excavator` → draga, `dump_truck` → vagoneta, `crane` → grúa…). Para otros nombres, agrega `"review_queue": {"class_map": {"etiqueta": "clase"}}` a la configuración; `null` descarta la etiqueta.
- `--frozen-test` es la lista del **conjunto de prueba congelado**: un `.txt` con una ruta, id o SHA-256 por línea, o un manifiesto `.json`. Se repite y también se puede fijar en la configuración con `review_queue.frozen_test`. Esas fotos nunca entran a un lote ni al manifiesto de la cola. Si falta, el comando avisa.
- `--exclude` usa el mismo formato para fotos ya etiquetadas en otro lado, como las 271 del primer reentrenamiento.
- `--dino` es opcional. Con él, las vistas se agrupan por embeddings DINOv2 de la foto completa. Sin él se usa la huella dHash.
- `--dry-run` solo cuenta candidatas y estima el disco, sin correr modelos.

### Cómo elige las fotos

1. Descarta las fotos etiquetadas, las del conjunto de prueba, las que ya están en otro lote abierto y las fotos malas: las de `quality.json`, los periodos no usables y una medida rápida de brillo, contraste y nitidez. A una foto mala no se le corren los modelos.
2. Arma unas 500 candidatas (`--pool`, por omisión 5 veces el lote), repartidas por cámara y día. Toma 4 fotos espaciadas por día (`--per-day`) para que cada foto tenga vecinas.
3. Corre los modelos. Cada predicción se guarda en caché por foto y modelo, así que la siguiente corrida no repite el trabajo.
4. Puntúa cada foto:
   - **Confianza dudosa:** cajas entre 0,3 y 0,6 (`--band`).
   - **Los modelos no coinciden:** solo un modelo ve la máquina, o los dos le asignan clases distintas.
   - **Contradice a las vecinas:** el filtro de detecciones (`detection_filters`) marca la caja como aislada, fija o fuera de zona; o las fotos vecinas de la misma cámara (±3 h, `--window-hours`) muestran una clase que esta foto no tiene.
5. Elige el lote (`--size`, por omisión 100). Cada foto que entra de un mismo grupo de vista y fecha resta valor a las siguientes de ese grupo, así el lote queda repartido. Un 10 % (`--negatives`) son fotos vacías, que también hacen falta para entrenar. Si no hay suficientes fotos informativas, el lote sale más corto.

### Disco

Antes de correr, el comando muestra cuánto ocupará el lote: las vistas previas de 1600 px que guarda el visor más las predicciones (unos 30 MB por cada 100 fotos). Si el disco quedara con menos de `--reserve-gb` libres (2 GB por omisión), no crea el lote. Las fotos originales no se copian.

Todo queda en `RESULTADOS/review-queue/`: `batches/`, `predictions/`, `views.json`, `labels/` (una revisión por foto) y `manifest.json`. `obra backup` lo respalda junto con el resto.

## 2. Revisar en el visor

Abre `http://127.0.0.1:8000/maquinaria/#revision`, o el enlace **Revisión** del encabezado. Escribe tu nombre una vez.

Cada foto muestra por qué se eligió y las cajas unidas de ambos modelos, con lo que vio cada uno. Atajos:

| Tecla | Acción |
| --- | --- |
| clic o toque en una caja | seleccionarla |
| 1–5 | clase de la caja seleccionada (o de la próxima caja dibujada) |
| arrastrar sobre la foto | dibujar una caja nueva |
| Supr | borrar la caja seleccionada |
| Enter | guardar y pasar a la siguiente pendiente |
| V | sin maquinaria (vacía) |
| M | foto mala: no entra al entrenamiento |
| R | volver a la pre-etiqueta |
| ← → | moverse sin guardar |

La revisión registra qué se aceptó, se reclasificó, se movió, se borró o se agregó. Así se puede medir cuánto acierta la pre-etiqueta.

## 3. Manifiesto y entrenamiento

Cada guardado reescribe `review-queue/manifest.json`. También se descarga desde la pantalla. Para sumarlo a otros manifiestos (las 271 fotos, o el conjunto de prueba congelado con `split: test`):

```bash
obra --config CONFIG review-manifest --output /data/manifiesto-total.json \
  --merge /data/train-real/manifest.json --merge /data/prueba-congelada.json
obra --config CONFIG detection-dataset --manifest /data/manifiesto-total.json --output /data/dataset-v2
```

- La partición train/val se decide por cámara y día (15 % a val, `--val-fraction`). Así, fotos casi iguales no quedan en las dos.
- La cola nunca asigna `test`. El conjunto de prueba solo entra con `--merge`.
- Una foto repetida entre manifiestos detiene el proceso.
- Con la clave `classes`, `detection-dataset` acepta las cinco clases y no exige partición test. Los manifiestos viejos, de dos clases, se exportan como antes.
