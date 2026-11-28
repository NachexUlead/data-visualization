# ¿La draga trabaja o está parada?

La línea de tiempo dice cuándo **hubo** draga en las fotos. Este paso estima, foto por foto, si esa draga estaba **trabajando** o **parada**, y reparte las horas aproximadas entre los dos estados. Es una estimación: sirve para ver tendencias (días con mucha máquina quieta, mañanas sin trabajo), no como registro de horas máquina.

## Cómo se usa

```bash
obra --config CONFIG detect ...        # como siempre
obra --config CONFIG work-state        # nuevo: guarda work-state.json en la carpeta de resultados
```

Después, sin más pasos:

- **Línea de tiempo** (`/maquinaria/`): la tarjeta de dragas y cada día muestran «Trabaja ~X · parada ~Y». En la franja de horas, la draga trabajando se pinta llena, la parada rayada y la sin dato solo con borde. Si una hora tiene fotos en varios estados, gana trabajando.
- **CSV de la línea de tiempo**: columnas nuevas al final, `draga_horas_trabajando`, `draga_horas_parada` y `draga_horas_sin_dato`.
- **Resumen diario** (`obra daily-report` y `/api/daily-report`): una línea con el total del periodo y una columna «Draga trabajando / parada / sin dato (h)». En el CSV, `horas_draga_trabajando`, `horas_draga_parada` y `horas_draga_sin_dato` al final.

Si `work-state` no se ha corrido, o la detección cambió después, todo sigue igual que antes y la vista avisa «Sin calcular» o «Desactualizado». El resultado solo vale para la corrida de detección con la que se calculó.

## Cómo decide

Para cada caja de draga de la corrida activa (las dragas filtradas por zona u objeto fijo no cuentan en las horas, igual que en la línea de tiempo):

1. Toma la caja ampliada un 15 % y mira **esa misma zona** en las fotos vecinas de la misma cámara (misma carpeta) y del mismo día: hasta 2 antes y 2 después.
2. Solo usa vecinas cercanas: el hueco entre dos fotos no puede pasar de 2,5 veces el intervalo típico de esa cámara (mediana de sus intervalos, entre 10 y 180 min). Con los intervalos reales: proeri ≈ 5,4 min → 13,5 min; Limoncito 21 min → 52 min (42 min → 105 min); Ticabán 70 min → 175 min. Con menos de 3 intervalos medidos se usa 30 min.
3. Compara **todos los pares** de fotos de esa ventana. Cada recorte se pasa a gris, se suaviza y se normaliza, así un cambio parejo de luz no cuenta. El cambio de un par es la parte de la **silueta** de la máquina que cambió, menos lo que cambió «el fondo» de toda la foto (mediana de 64 bloques). La silueta es la caja de la draga unida con sus cajas en las fotos vecinas, para que el brazo que se mueve siga «dentro».
4. Antes de medir, **tapa el tráfico** (ver abajo): los vehículos detectados y la calzada fuera de la zona de obra no cuentan.
5. Se queda con la **mediana baja** de esos cambios. Un carro o un camión que tapa la máquina en una sola foto queda en minoría.
6. **Trabajando** si esa mediana es 0,08 o más; **parada** si es menos.

**Sin dato** cuando:
- la foto es mala (casi negra, blanca o sin contraste);
- no hay ninguna vecina cerca (hueco grande, cámara caída, o fotos sueltas de un catálogo);
- toda la foto cambia entre una y otra (cámara movida, encendido de luces). Las vecinas malas se saltan;
- **tráfico**: un vehículo detectado tapa más del 60 % de la máquina en la mitad de los pares o más;
- **cambio fuera**: lo que cambia está sobre todo en el borde alrededor de la máquina (60 % o más), no en ella.

Los dos últimos solo pueden quitar un «trabajando»: una máquina que no cambia sigue saliendo parada.

## Tráfico delante de la obra (versión 2)

En proeri la calzada pasa justo delante de la máquina. En la primera versión, los carros que cruzaban la caja de la draga contaban como movimiento. Ahora hay tres defensas:

1. **Vehículos detectados.** En cada par se tapan los píxeles bajo cualquier caja que no sea de draga (vagoneta u otra clase) y que toque la caja ampliada de la draga, en cualquiera de las dos fotos. Las cajas se agrandan un 5 % para tapar también sombra y borde. Cuentan también las cajas que el filtro de detecciones descartó (un camión sobre la calzada queda «fuera de zona», pero igual tapa la máquina).
2. **Carros de la capa «vehículo de paso» o de otra corrida.** Desde el patch 0012, `obra passing-vehicles` marca carros, camiones, buses y motos con YOLO11n COCO en la muestra y sus fotos vecinas, y `work-state` los tapa solo (ver [Vehículos de paso](vehiculos-de-paso.md)). Además, el detector de maquinaria no conoce los carros. El registro original sí los detecta con yolo11n (clase `car`). Con `traffic_runs` se usan esas cajas para las mismas fotos, emparejadas por el SHA-256 del archivo. No se toca ningún detector: solo se leen las corridas ya guardadas.
3. **Zona de obra.** Si la vista de la cámara tiene `zone` en `detection_filters` (patch 0004), los píxeles fuera del polígono no cuentan. Dibujen la zona dejando la calzada afuera. Si la zona deja menos de una décima del recorte, se ignora.

Ojo: las cajas de vehículos solo existen para las fotos que pasaron por un detector. Las vecinas que no están en ninguna muestra no tienen cajas, y ahí solo ayudan la zona y la silueta.

No se usa el embedding DINOv2 del buscador de dragas: ese modelo está hecho para reconocer la misma máquina aunque cambie de postura, que es justo lo contrario de lo que hace falta aquí.

## Importante: necesita fotos seguidas

La comparación usa las fotos del inventario, no solo las de la muestra. Con un catálogo de Drive de pocas fotos espaciadas (por ejemplo, 6 por día cada 2 h), casi todo saldrá **sin dato**. Hace falta el día completo de la cámara en el inventario: una carpeta local con todas las fotos del día, o un manifiesto de Drive con todas.

## Validación a ojo con fotos reales de proeri (28 nov 2026)

12 fotos seguidas de proeri bajadas de Drive (cámara invertida, una foto cada ~5,4 min). Las cajas de la draga y de **todos** los vehículos que tocan su zona se dibujaron a mano; no se usó ningún detector. La caja de la draga del 10 de marzo cubre solo el brazo visible, sin las barreras ni la calzada.

| Secuencia | Qué se ve | Antes (versión 1) | Después, solo zona de obra | Después, zona + carros marcados |
| --- | --- | --- | --- | --- |
| 18 nov 2025, 10:44–11:22 (7 fotos) | Retroexcavadora estacionada; delante y detrás pasan carros, un camión de caja y una moto | 5 parada bien, 2 trabajando mal | 3 bien, 4 trabajando mal | **7 de 7 parada** |
| 10 mar 2026, 10:04–10:25 (5 fotos) | Excavadora con el brazo en otra posición en cada foto; carros y camiones en la calzada | 1 trabajando bien, 4 parada mal | 5 de 5 trabajando | **5 de 5 trabajando** |
| Total | | 6 de 12 | 8 de 12 | **12 de 12** |

Qué dice esto:
- Con los vehículos marcados, el cambio medido de la retro quieta baja a 0,002–0,02 y el del brazo que trabaja queda en 0,09–0,10. Antes los dos se mezclaban entre 0,07 y 0,29.
- El «5 de 5 trabajando» del 10 de marzo en la primera validación salía con una caja que incluía la calzada: lo movía el tráfico, no el brazo. Con la caja ajustada al brazo, la versión 1 daba 4 de 5 como parada.
- **Sin cajas de carros, la zona de obra sola no alcanza en proeri**: los carros pasan por dentro de la caja de la retro. Para esta cámara hace falta `traffic_runs` con la corrida de carros del registro. Con la capa de vehículos de paso (patch 0012) las 12 fotos salen bien sin marcar nada a mano: ver [Vehículos de paso](vehiculos-de-paso.md).
- El margen del brazo (0,09 contra el umbral de 0,08) es corto. Son 12 fotos: sirve para ver que la idea funciona, no para dar una tasa de acierto. Hace falta etiquetar a mano un día completo con draga.

La comparación foto por foto está en `maquinaria/trafico/antes-despues.png` (carpeta del proyecto, fuera de Git).

Otros límites:
- Una draga que trabaja con el brazo fuera de su caja, o detrás de un árbol, puede salir como parada.
- Con intervalos largos (Ticabán, 70 min) casi cualquier draga cambia algo entre fotos; ahí el estado vale poco.
- No identifica unidades: si hay dos dragas en la foto, la foto cuenta como trabajando si alguna trabaja.

## Ajustes opcionales

En el JSON de la obra, clave `work_state` (todos opcionales):

```json
"work_state": {
  "classes": ["draga"],
  "change_threshold": 0.08,
  "margin": 0.15,
  "window": 2,
  "max_gap_minutes": null,
  "background_limit": 0.35,
  "traffic_runs": ["../registro/run.json"],
  "traffic_classes": null,
  "min_visible": 0.4,
  "outside_limit": 0.6,
  "use_zones": true
}
```

- `change_threshold`: súbelo si salen dragas quietas como trabajando; bájalo si las que trabajan salen paradas. Desde la versión 2 se mide solo dentro de la silueta, así que el valor bajó de 0,15 a 0,08.
- `traffic_runs`: rutas a `run.json` de otras corridas (por ejemplo, la de carros del registro original). Relativas a la carpeta de resultados de esta obra. Si una ruta no existe, `work-state` se detiene con un aviso. Si esa corrida cambia, vuelvan a correr `work-state`.
- `traffic_classes`: qué clases cuentan como vehículo. `null` = todas menos las de `classes`.
- `min_visible`: parte de la máquina que debe quedar a la vista en un par para usarlo.
- `outside_limit`: desde qué parte del cambio en el borde un «trabajando» pasa a sin dato.
- `use_zones`: `false` para no usar las zonas de `detection_filters`.
- `use_passing_vehicles`: `false` para no usar la capa `passing-vehicles.json` aunque exista.
- `max_gap_minutes`: fija el hueco máximo en lugar de calcularlo por cámara.
- `classes`: también se puede pedir `vagoneta`, aunque una vagoneta que llega o se va siempre «cambia».

El archivo `work-state.json` guarda, por caja, el estado, el motivo, el cambio de cada par comparado (y si se tapó un vehículo), las fotos con tráfico encima y la parte del cambio fuera de la silueta, para revisar casos dudosos. Un `work-state.json` de la versión 1 se marca como «Desactualizado»: vuelvan a correr `obra work-state`.

## Pruebas

`tests/test_work_state.py` usa fotos sintéticas: brazo que se mueve (trabajando), máquina quieta con un carro que pasa en una sola foto (parada), cambio de luz en toda la foto (parada), foto negra y hueco de 3 h (sin dato); además la suma de horas por estado, el CSV, el resumen diario, el aviso de desactualizado y el comando `obra work-state`. `tests/test_work_state_traffic.py` cubre el tráfico: draga quieta con un carro distinto dentro de su caja en cada foto (sin cajas sale trabajando, con cajas parada), brazo que trabaja con carros tapados, camión que tapa la máquina (sin dato), cambio en el borde (sin dato), zona que deja fuera la calzada y carros leídos de otra corrida por SHA-256.
