# Inventario de cámaras por periodo

Cada cámara de obra tuvo tramos que no sirven: la ráfaga de instalación, pruebas en interiores, la lente sobreexpuesta o empañada y la cámara movida. La orientación además depende del origen de la foto, no solo de la cámara. Estos datos se declaran en la configuración de cada obra para que `obra quality`, `obra sample` y `obra detect` los respeten sin abrir cada foto.

## Claves

- `camera_periods`: lista de periodos. Cada uno puede tener:
  - `name` y `reason`: texto libre.
  - `from` y `to`: hora local de la cámara (la del nombre de archivo), sin zona. Ambos son inclusivos y opcionales.
  - `folder`: una `folder_hint` exacta.
  - `path_prefix`: el inicio de la ruta en el inventario.
  - `usable`: `false` descarta el periodo.
  - `rotation`: `0` o `180`. Prevalece sobre `camera_rotation`.
  - `reference`: ruta (como en el inventario) de una foto con el encuadre correcto del tramo. Es opcional; sin ella se elige sola. Ver [camara-movida.md](camara-movida.md).
- `daylight`: `["HH:MM", "HH:MM"]`. Las fotos fuera de ese horario se marcan como `noche`. El inicio es inclusivo y el fin exclusivo.

Gana el primer periodo que coincide **y** declara la clave pedida, así que los más específicos van primero. `--rotation` en la línea de comandos sigue teniendo prioridad sobre todo.

Las fotos de un periodo no usable o de noche reciben la marca `periodo_no_usable` o `noche` en `quality.json` sin abrir la imagen, y `obra sample` las deja fuera aunque todavía no exista `quality.json`. Las demás pasan además por las medidas de brillo, contraste, nitidez y encuadre (ver [deteccion-maquinaria.md](deteccion-maquinaria.md#filtro-de-fotos-inválidas)).

## Liceo Ticabán

Hora de Costa Rica (UTC-6). Rotación 0 en todo el periodo. El 57 % de las fotos son de noche.

```json
"camera_rotation": 0,
"daylight": ["05:30", "18:00"],
"camera_periods": [
  {"name": "T0", "from": "2025-08-05T11:50:45", "to": "2025-08-05T12:13:17", "usable": false, "reason": "Ráfaga de instalación"},
  {"name": "T1", "from": "2025-08-05T13:22:37", "to": "2025-09-15T23:17:05", "usable": true},
  {"name": "T2", "from": "2025-09-17T10:45:03", "usable": false, "reason": "Cámara movida al alero"}
]
```

## Escuela Barrio Limoncito

La raíz de la fuente es la carpeta `diara_limoncito`. Así, las fotos ya corregidas quedan bajo `imagenes_tratadas/` y las crudas en carpetas diarias.

```json
"camera_rotation": 0,
"daylight": ["05:30", "18:00"],
"camera_periods": [
  {"name": "L0", "from": "2025-09-11T07:55:26", "to": "2025-09-17T19:19:26", "usable": false, "reason": "Pruebas en interiores"},
  {"name": "L1", "from": "2025-09-18T08:28:40", "to": "2025-11-06T13:13:23", "usable": false, "reason": "Sobreexpuesta; usar solo tras revisión"},
  {"name": "L2-empañada", "from": "2026-01-23T00:00:00", "to": "2026-02-11T11:54:04", "usable": false, "reason": "Lente empañada"},
  {"name": "L2", "from": "2025-11-06T13:18:26", "to": "2026-02-11T11:54:04", "rotation": 0, "usable": true},
  {"name": "L3-sin-techo", "path_prefix": "imagenes_tratadas/", "from": "2026-02-11T12:24:18", "to": "2026-03-01T23:59:59", "rotation": 0, "usable": true},
  {"name": "L3-con-techo", "path_prefix": "imagenes_tratadas/", "from": "2026-03-02T00:00:00", "to": "2026-04-17T13:48:24", "rotation": 0, "usable": true},
  {"name": "L3-crudas", "from": "2026-04-17T14:30:02", "rotation": 180, "usable": true}
]
```

## Verificación con fotos reales (28 nov 2026)

Medí una foto por cada tres días de `imagenes_tratadas`, cerca del mediodía (72 fotos), con los umbrales por omisión del filtro:

| Tramo | Fotos | Marcadas por la imagen | Qué se ve |
| --- | ---: | ---: | --- |
| L1 (sep–nov 2025) | 17 | 16 | Blancas: brillo 254 y contraste ≈ 0. La única que no se marca es del 2 de noviembre, ya casi normal. |
| L2 empañada (23 ene–11 feb 2026) | 6 | 6 | Nitidez de 3–7 (borrosa); la del 6 de febrero también sin contraste. |
| L2 (nov 2025–22 ene 2026) | 27 | 22 | El filtro nota que la lente se va empañando desde fines de noviembre: la nitidez baja de 13 a 4. La foto del 8 de noviembre sale limpia y la del 13 de enero apenas deja ver la obra. |
| L3 tratadas (feb–abr 2026) | 22 | 0 | Nítidas (nitidez 37–56) y derechas. |

Las reglas por periodo descartan L0, L1 y el tramo empañado aunque una foto aislada pase las medidas. El resto de L2 queda como usable en el inventario, pero el filtro por imagen marca la mayoría como borrosa. Conviene revisar ese tramo antes de usarlo para entrenar o evaluar.
