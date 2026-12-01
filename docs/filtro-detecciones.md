# Filtro de detecciones: zonas y tiempo

Es un filtro posterior. No cambia el detector ni las detecciones guardadas: lee las cajas de la corrida activa y marca cada una con un estado.

| Estado | Qué significa |
|---|---|
| `kept` | Pasa todas las reglas. |
| `outside_zone` | El centro de la caja queda fuera de la zona de obra de su vista. Ejemplo: furgones en la calzada de proeri v3 que salen como vagoneta. |
| `passing_vehicle` | Vagoneta que la capa de vehículos de paso (YOLO11n COCO, `obra passing-vehicles`) ve como carro, bus o moto, o como camión sobre la calzada. Solo con esa capa; ver [Vehículos de paso](vehiculos-de-paso.md). |
| `backhoe_doubt` | Draga dudosa: el modelo reentrenado (`obra backhoe-layer`) ve en el mismo sitio (IoU ≥ 0,5) una retroexcavadora con confianza ≥ `min_confidence`. Solo con esa capa; ver [Veto de retroexcavadoras](veto-retroexcavadoras.md). |
| `static` | Una caja casi idéntica (IoU ≥ `iou`) aparece en el mismo lugar en `min_days` días distintos o más. Suele ser un objeto fijo. Ojo: una máquina estacionada varios días también cae aquí. |
| `isolated` | La clase aparece en esta foto y en ninguna de las fotos de la misma vista a ±`window_hours` horas, aunque sí hay fotos cercanas para comparar. Si no hay fotos cercanas, la caja se conserva. |
| `duplicate` | Caja repetida sobre la misma máquina. Misma clase: la caja queda casi entera dentro (o alrededor) de otra con más confianza (`containment`, 0,8). Distinta clase: las dos cajas se solapan con IoU ≥ `cross_class_iou` (0,7), por ejemplo una miniexcavadora marcada a la vez como draga y como vagoneta. Se queda la de más confianza. |
| `low_confidence` | Confianza por debajo del mínimo de su clase en `min_confidence` (por ejemplo `{"vagoneta": 0.4}`). Apagado si no se pone. |

Sin la clave `detection_filters` en la configuración no se filtra nada.

## Configuración

Se agrega al JSON de configuración de la colección (por ejemplo, el del piloto de Maquinaria):

```json
"detection_filters": {
  "views": [
    {
      "id": "proeri-v3",
      "description": "Calzada vista bajo un techo",
      "from_date": "2026-03-01",
      "to_date": "2026-04-30",
      "zone": [[0.0, 0.45], [1.0, 0.45], [1.0, 1.0], [0.0, 1.0]],
      "zone_rotation": 180,
      "zone_classes": ["vagoneta"]
    }
  ],
  "isolated": {"classes": ["draga"], "window_hours": 3, "min_neighbor_photos": 1},
  "static": {"classes": ["draga", "vagoneta"], "min_days": 4, "iou": 0.85}
}
```

- **Vistas.** Cada foto toma la primera vista cuyas fechas (`from_date`, `to_date`, sobre la fecha de captura) y patrón de ruta (`path_glob`, opcional) coinciden. Las reglas de tiempo comparan solo fotos de la misma vista.
- **Zona.** Polígono con coordenadas de 0 a 1 (x de izquierda a derecha, y de arriba abajo). Si se dibuja sobre la foto ya girada 180° (como se ve en el visor con «Girar vista 180°»), poner `"zone_rotation": 180`. `zone_classes` limita la zona a esas clases; sin ella se aplica a todas.
- El polígono del ejemplo es ilustrativo: hay que medirlo sobre una foto real de cada vista.
- Las reglas de tiempo se calculan con el umbral del modelo, no con la «Confianza mínima» que se elija en la línea de tiempo.

### Cajas repetidas y mínimo por clase

```json
"detection_filters": {
  "duplicates": {"containment": 0.8, "cross_class_iou": 0.7},
  "min_confidence": {"vagoneta": 0.4}
}
```

- `duplicates` viene activo en cada obra nueva (página **Obras**). `"duplicates": false` lo apaga.
- `min_confidence` no viene activo: en proeri subirlo a 0,40 para vagoneta quitó falsas un día y una vagoneta verdadera el otro (ver [Falsas detecciones en proeri](falsas-detecciones-proeri.md)).
- En la página **Obras**, al dibujar la zona se puede marcar «Usar esta zona en todas las cámaras que se ven igual»: sirve cuando cada carpeta es un día de la misma cámara.

## En el visor

- Por omisión se ocultan las detecciones filtradas y debajo de la foto se dice cuántas y por qué.
- «Ver también lo filtrado» las dibuja con línea punteada, con el motivo en la etiqueta, y muestra la zona de obra de la vista.
- La línea de tiempo y el CSV usan solo lo que pasó el filtro. «Incluir lo filtrado» (o `?include_filtered=true` en `/api/activity` y `/api/activity.csv`) vuelve a contar todo.
- Si la configuración del filtro tiene un error, el visor lo avisa y muestra todas las detecciones.

## Medir el efecto

```bash
obra --config CONFIG detection-filter-report
# Maquinaria dentro del contenedor en marcha
docker compose exec obra obra --config /audit/holdout-config.json detection-filter-report
```

Escribe `filter-report.json` en la carpeta de resultados (o en `--report RUTA`) con:

- cuántas cajas quedan y cuántas se quitan, por clase y motivo;
- la lista de cajas quitadas (foto, clase, confianza, motivo), para revisarlas a mano;
- precisión y exhaustividad por clase **antes y después**, en las fotos con anotación completa de la muestra (IoU ≥ 0,50).

Para las 106 fotos reales revisadas el 28-nov-2026 (`data/INFORME-deteccion-real-2026-11-28.md`): correr el comando en cada catálogo (proeri v1, v2, v3, Limoncito, Ticabán) y comparar las cajas quitadas con las falsas alarmas anotadas en el informe. Estas métricas son de detección; no mezclarlas con las de Re-ID.

## Pruebas

```bash
python -m pytest tests/test_detection_filters.py
# navegador: servidor de prueba sintético y recorrido en Chromium
python tests/browser_filters_fixture.py &
node tests/browser_filters.cjs
```
