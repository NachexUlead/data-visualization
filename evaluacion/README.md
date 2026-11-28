# Prueba congelada v1

`prueba-congelada-v1.json` es el conjunto de prueba fijo para comparar detectores en fotos de nuestras obras. Lista cada foto por obra, archivo y SHA-256 del original, con su vista, día, giro y cajas. No incluye fotos.

- **137 fotos.** Se eligieron 150 de días que no se usan para entrenar, repartidas por obra, vista y mes, y se descartaron 13 ambiguas: máquinas chicas, tapadas o borrosas.
- **Fotos con draga: 65, con 68 cajas.** Además hay 13 retroexcavadoras, 6 manipuladores telescópicos, 52 grúas o piloteadoras y 10 vagonetas.
- **Negativos difíciles: 36 fotos.** Tienen otra máquina pero ninguna draga. Las demás fotos sin draga tienen solo camiones, furgones, carros o nada.
- **Por obra:** proeri 100 (v2: 42, v3: 58), Limoncito 25 (L3 tratadas: 10, crudas: 15) y Ticabán 12. Son 59 días, de agosto de 2025 a junio de 2026.
- **Todas las dragas son de proeri.** En Limoncito y Ticabán la prueba solo mide falsas alarmas.
- **Etiquetado.** Se revisaron a ojo las propuestas de SiteSense y del modelo reentrenado, con confianza 0,15. Se agregaron las dragas que ningún modelo propuso cuando se veían claras. La exhaustividad sigue un poco a favor de los modelos, porque un objeto que ninguno propuso solo se agregó si era evidente.
- **Cajas.** Son `[x1, y1, x2, y2]` normalizadas en la orientación **original** del archivo, la misma de `obra detect`. `rotation` dice cómo girar la foto para verla derecha.
- **Sin cruce con el entrenamiento.** Ningún par obra–día de la prueba está en el entrenamiento de `obra-real` v2 (`data/train-real/yolo2`). El `obra-real.pt` anterior sí comparte 10 días de proeri, así que no sirve para compararlo con esta prueba.

Para usarla como lista de exclusión en la cola de revisión: `--frozen-test evaluacion/prueba-congelada-v1.json`. Se compara por SHA-256, así que la ruta no importa. Para excluir días completos, agrega también la lista de días (`summary.days`).
