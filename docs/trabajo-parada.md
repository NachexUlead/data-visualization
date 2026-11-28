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
3. Compara **todos los pares** de fotos de esa ventana. Cada recorte se pasa a gris, se suaviza y se normaliza, así un cambio parejo de luz no cuenta. El cambio de un par es la parte del recorte que cambió, menos lo que cambió «el fondo» de toda la foto (mediana de 64 bloques).
4. Se queda con la **mediana baja** de esos cambios. Un carro o un camión que tapa la máquina en una sola foto queda en minoría.
5. **Trabajando** si esa mediana es 0,15 o más; **parada** si es menos.

**Sin dato** cuando:
- la foto es mala (casi negra, blanca o sin contraste);
- no hay ninguna vecina cerca (hueco grande, cámara caída, o fotos sueltas de un catálogo);
- toda la foto cambia entre una y otra (cámara movida, encendido de luces). Las vecinas malas se saltan.

No se usa el embedding DINOv2 del buscador de dragas: ese modelo está hecho para reconocer la misma máquina aunque cambie de postura, que es justo lo contrario de lo que hace falta aquí.

## Importante: necesita fotos seguidas

La comparación usa las fotos del inventario, no solo las de la muestra. Con un catálogo de Drive de pocas fotos espaciadas (por ejemplo, 6 por día cada 2 h), casi todo saldrá **sin dato**. Hace falta el día completo de la cámara en el inventario: una carpeta local con todas las fotos del día, o un manifiesto de Drive con todas.

## Validación a ojo con fotos reales de proeri (28 nov 2026)

Se bajaron 12 fotos seguidas de proeri (cámara invertida, una foto cada ~5,4 min) y se dibujó la caja a mano, sin el detector:

| Secuencia | Qué se ve | Resultado |
| --- | --- | --- |
| 10 mar 2026, 10:04–10:25 (5 fotos) | Excavadora amarilla con el brazo en otra posición en cada foto | 5 de 5 **trabajando** |
| 18 nov 2025, 10:44–11:22 (7 fotos) | Retroexcavadora amarilla estacionada; delante pasan carros, un camión de caja y trabajadores | 3 **parada** (10:44–10:55) y 4 **trabajando** (11:01–11:22) |

La segunda secuencia muestra el límite principal: en proeri la calzada pasa justo delante de la obra, y cuando el tráfico tapa la máquina en varias fotos seguidas, una máquina quieta sale como trabajando. Por eso las horas «trabajando» pueden quedar **por encima** de las reales donde hay tráfico delante. Con zonas de obra bien dibujadas (`detection_filters`) o una cámara que mire el frente de trabajo sin tráfico (como Limoncito L3), el método se comporta mejor. Una muestra de 12 fotos no alcanza para dar una tasa de acierto; para eso hace falta etiquetar a mano un día completo con draga.

Otros límites:
- Una draga que trabaja con el brazo fuera de su caja, o detrás de un árbol, puede salir como parada.
- Con intervalos largos (Ticabán, 70 min) casi cualquier draga cambia algo entre fotos; ahí el estado vale poco.
- No identifica unidades: si hay dos dragas en la foto, la foto cuenta como trabajando si alguna trabaja.

## Ajustes opcionales

En el JSON de la obra, clave `work_state` (todos opcionales):

```json
"work_state": {
  "classes": ["draga"],
  "change_threshold": 0.15,
  "margin": 0.15,
  "window": 2,
  "max_gap_minutes": null,
  "background_limit": 0.35
}
```

- `change_threshold`: súbelo (0,20–0,25) si hay tráfico delante y salen muchas dragas quietas como trabajando; bájalo si las que trabajan salen paradas.
- `max_gap_minutes`: fija el hueco máximo en lugar de calcularlo por cámara.
- `classes`: también se puede pedir `vagoneta`, aunque una vagoneta que llega o se va siempre «cambia».

El archivo `work-state.json` guarda, por caja, el estado, el motivo y el cambio de cada par comparado, para revisar casos dudosos.

## Pruebas

`tests/test_work_state.py` usa fotos sintéticas: brazo que se mueve (trabajando), máquina quieta con un carro que pasa en una sola foto (parada), cambio de luz en toda la foto (parada), foto negra y hueco de 3 h (sin dato); además la suma de horas por estado, el CSV, el resumen diario, el aviso de desactualizado y el comando `obra work-state`.
