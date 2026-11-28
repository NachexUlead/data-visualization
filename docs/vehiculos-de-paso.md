# Vehículos de paso (capa auxiliar YOLO11n COCO)

En proeri la calzada pasa justo delante de la obra. Los carros, camiones y buses que cruzan confunden dos cosas:

- **Trabajando o parada** (`obra work-state`): un carro que pasa por delante de una draga quieta parece movimiento.
- **Filtro de detecciones**: un furgón o un carro sobre la calzada puede salir como «vagoneta».

Esta capa marca esos vehículos con los pesos oficiales **YOLO11n de COCO** (`yolo11n.pt`, los mismos del registro original), solo con las clases `car`, `truck`, `bus` y `motorcycle`. Es una capa aparte:

- **No cambia el detector de maquinaria** (SiteSense YOLO26l) ni su corrida (`run.json`).
- Se guarda en `passing-vehicles.json` dentro de la carpeta de resultados, con su propia firma y una caché por foto en `passing-vehicles/<firma>/`.
- Cada caja es de clase `vehiculo_paso`; la clase COCO queda en `coco_class`. Nunca se mezcla con «draga» ni «vagoneta».

## Correrla

```bash
obra --config CONFIG passing-vehicles --model /models/yolo11n.pt
# en Docker, con la imagen de detección (los pesos en OBRA_MODELS_PATH):
docker compose -f compose.yaml -f compose.maquinaria.yaml -f compose.detection.yaml run --rm --no-deps obra \
  obra --config /audit/holdout-config.json passing-vehicles --model /models/yolo11n.pt
obra --config CONFIG work-state       # volver a calcular con la capa
```

Opciones:

- `--scope vecinas` (por omisión): la muestra **y las fotos vecinas** que `work-state` compara con cada una (misma cámara, mismo día, dentro del hueco máximo). Así también se tapan los carros de las vecinas, que antes no tenían cajas. `muestra`: solo la muestra. `todo`: todo el inventario (hasta 5000 fotos).
- `--rotation`: por omisión, el mismo giro de la detección de maquinaria (proeri: 180). Las cajas se guardan en las coordenadas de la foto original.
- `--confidence` (0,25), `--imgsz` (640), `--class` (se repite) para cambiar las clases COCO.

Rechaza pesos que traigan clases de maquinaria (`draga`, `vagoneta`) o a los que les falten las clases pedidas. No descarga pesos: hay que tenerlos en `models/`. SHA-256 de `yolo11n.pt` oficial: `0ebbc80d4a7680d14987a577cd21342b65ecfd94632bd9a8da63ae6417644ee1`.

Costo: en la nube (CPU, 4 núcleos) las 12 fotos de la validación tardaron 4,5 s contando la carga del modelo. Las fotos ya procesadas salen de la caché.

## Qué hace con la capa

### Trabajando o parada

`work-state` lee la capa sola si existe (`"use_passing_vehicles": false` en `work_state` para no usarla). Cada vehículo que toca la caja ampliada de la draga se tapa en ese par de fotos, igual que las cajas de `traffic_runs`. Excepción: una caja de la capa que se monta sobre la draga y sigue en el mismo sitio en la mayoría de las otras fotos **no** se tapa: es la propia máquina (YOLO11n a veces ve una excavadora como «truck») o algo estacionado, no un vehículo de paso.

`traffic_runs` sigue funcionando y se puede usar junto con la capa.

### Filtro de detecciones

Si la configuración tiene `detection_filters` y existe la capa, una caja de vagoneta pasa a **`passing_vehicle`** («vehículo de paso») cuando coincide (IoU ≥ 0,5) con una caja de la capa y:

- YOLO11n la ve como `car`, `bus` o `motorcycle` (en cualquier parte de la foto), o
- es un `truck` con el centro **fuera de la zona de obra** (sobre la calzada). Un camión dentro de la zona puede ser una vagoneta de verdad y se conserva.

Las dragas nunca se tocan. La línea de tiempo, el resumen diario y el mapa de calor dejan fuera lo marcado, como con los otros motivos («Incluir lo filtrado» lo vuelve a contar). `detection-filter-report` mide el efecto en las fotos anotadas.

```json
"detection_filters": {
  "views": [...],
  "passing_vehicles": {"classes": ["vagoneta"], "iou": 0.5, "always": ["car", "bus", "motorcycle"]}
}
```

`"passing_vehicles": false` apaga la regla. Sin la capa, el filtro hace exactamente lo mismo que antes.

### Visor

Si hay capa, aparece la casilla **«Vehículos de paso»**: dibuja esas cajas finas y punteadas con la etiqueta «De paso · carro/camión/bus/moto», aparte de las detecciones de maquinaria.

## Validación con 12 fotos reales de proeri (28 nov 2026)

Las mismas 12 fotos seguidas de la validación de `docs/trabajo-parada.md` (Drive, carpeta proeri): 18-nov-2025 10:44–11:22 (retroexcavadora estacionada, 7 fotos) y 10-mar-2026 10:04–10:25 (excavadora con el brazo trabajando, 5 fotos). La caja de la draga se dibujó a mano, ajustada a la máquina (en 10-mar solo el brazo). **Los vehículos ahora los marca YOLO11n solo**, sin cajas a mano: 72 vehículos en las 12 fotos (55 carros, 13 camiones, 4 buses).

| Caja de la draga | Sin capa | Solo zona | Capa YOLO11n | Zona + capa |
| --- | --- | --- | --- | --- |
| Ajustada a la máquina | 11 de 12 | 11 de 12 | **12 de 12** | **12 de 12** |
| Amplia (incluye calzada) | 10 de 12 | 11 de 12 | 10 de 12 | 10 de 12 |

Con la caja ajustada:

- La retro quieta del 18-nov queda en 0,011–0,043 de cambio con la capa (antes 0,012–0,129); el error de las 11:22 (un pickup cruzando la caja) desaparece.
- El brazo del 10-mar queda en 0,12–0,14, con margen claro sobre el umbral 0,08 (la validación anterior con carros a mano daba 0,09–0,10).
- Iguala el 12 de 12 que el patch 0009 logró con carros marcados a mano, ahora sin marcar nada.

Con una caja amplia que incluye la calzada, el 18-nov queda 7 de 7, pero el 10-mar pierde 2: a las 10:04 un camión rojo cruza justo delante del brazo y, tapado el camión, lo que queda del brazo casi no cambia (sale «parada»); a las 10:09 los vehículos tapan la mitad de los pares (sale «sin dato» por tráfico). Lección: la capa funciona mejor cuando la caja de la draga está ajustada a la máquina, que es lo que da el detector.

Son 12 fotos de una cámara: sirve para ver que la idea funciona, no para dar una tasa de acierto. Falta etiquetar un día completo con draga. Captura: `maquinaria/vehiculos-paso/validacion-proeri.png` (carpeta del proyecto, fuera de Git).

## Pruebas

`tests/test_passing_vehicles.py` (fotos sintéticas y un YOLO falso): carros como vagoneta, camión dentro y fuera de la zona, sin capa no cambia nada, la regla no toca dragas; carros de la capa tapados en `work-state` (también con `traffic_classes`), caja quieta sobre la máquina sin tapar; alcance «vecinas», giro de 180°, caché, rechazo de pesos de maquinaria, la corrida de maquinaria intacta y la capa aparte en `/api/timeline`.
