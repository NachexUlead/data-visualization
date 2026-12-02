# Firma de color de las dragas

La firma de color responde a una pregunta concreta: **¿esta draga tiene la misma pintura que aquella?** Se usa en Maquinaria, dentro de «Buscar fotos similares», junto con la forma (DINOv2). Sirve para proponer la misma unidad y para descartar candidatas con otra pintura. No confirma identidad, porque dos máquinas del mismo modelo y color tienen la misma firma. La confirmación sigue necesitando evidencia de la unidad en `reid-review.json`.

## Cómo se calcula (`obra/color_signature.py`, método `color-lab-v1`)

1. **Balance de blancos por foto.** Se corrige el tono de la luz con el resto de la foto (mundo gris sin píxeles saturados ni negros) y se normaliza la exposición. Así, la luz cálida de la mañana, la fría de la tarde o una cámara distinta cambian poco la firma.
2. **Fondo atenuado.** Se toma la caja con un anillo de contexto del 18 %. Los colores que abundan en el anillo (tierra, cielo, vegetación) pesan menos dentro de la caja, y el centro de la caja pesa más que el borde.
3. **Espacio Lab.** El tono pesa más que la luz y la saturación, que cambian con sombras y nubes. En cámaras invertidas (`rotation: 180`) las zonas se miden con la máquina derecha.
4. **Firma.** Histograma de 24 tonos (apagados y vivos) más negro, gris y blanco, para toda la máquina y por zonas: parte alta (cabina, pluma y contrapeso) y parte baja (orugas). Además, una paleta de hasta 4 colores dominantes con nombre («amarillo 31 %, negro 32 %…») que se muestra en el visor.

La similitud (0 a 1) mezcla histograma completo (45 %), zonas (25 %) y paleta (30 %, distancia de transporte entre paletas, que respeta las proporciones). El veredicto que ve el usuario es (umbral de «coinciden» subido de 0,75 a 0,85 el 2-dic-2026: con 0,75, un cuarto de los pares de máquinas distintas de proeri salían «coinciden»; ver `misma-unidad.md`):

| Puntuación | Veredicto |
|---|---|
| ≥ 0,85 | Colores coinciden |
| 0,55 a 0,85 | Colores parecidos |
| < 0,55 | Colores distintos |

## En el visor

- **Ordenar por:** «Color y forma» (por defecto: 0,6 × color + 0,4 × forma), «Solo color» o «Solo forma».
- Arriba se muestra la paleta de la draga consultada; cada resultado muestra su paleta, el veredicto de color y la puntuación de forma.
- Los grupos revisados (`probable` / `confirmed`) siguen yendo primero. Si un grupo revisado tiene colores distintos, el visor lo advierte para revisar la evidencia.
- La firma se calcula sola la primera vez que se busca (`reid-colors.json`, unos segundos por cada 50 fotos) y se rehace si cambia la corrida de detección. También se puede generar con `obra --config CONFIG reid-colors`; `reid-index` la calcula junto con DINOv2.

## Medición (1-dic-2026)

Métricas de identidad, separadas de las de detección. Se midieron con las dragas detectadas en la PC de trabajo (fotos reducidas a 800 px para afinar; la primera versión dio lo mismo a resolución completa).

**Piloto, capturas 10–12 (LiuGong, misma unidad probable).** Consulta: `excavadora_038`. Posición de 037 y 039 entre 39 candidatas:

| Orden | 037 | 039 |
|---|---|---|
| Solo forma (DINOv2) | 25.ª | 7.ª |
| Solo color | **1.ª** | 3.ª |
| Color y forma | 3.ª | **2.ª** |

Ambas daban «Colores coinciden» con el umbral anterior de 0,75 (0,80 y 0,76; con el de 0,85 salen «parecidos»). Ojo: una CAT (006) y una Liebherr (005), también amarillas con negro, dan «coinciden» (0,78 y 0,75). El color separa pinturas; no separa marcas ni unidades con la misma pintura.

**proeri, 43 dragas con unidad provisional** (`reid-reference-provisional.json`: CAT amarilla, Volvo negra, 2 mini excavadoras). Las unidades se agruparon a ojo por marca, color y fecha, sin placa ni número, así que esta medición favorece al color y es optimista:

| Orden | top-1 | top-5 | mAP |
|---|---|---|---|
| Solo forma | 0,907 | 1,000 | 0,707 |
| Solo color | 0,884 | 0,930 | 0,771 |
| Color y forma | 0,884 | 0,953 | **0,794** |

Pares de la misma unidad provisional con «coinciden»: 44 %; pares de unidades distintas con «coinciden»: 9 %. Pares de unidades distintas con «distintos»: 35 %; pares de la misma unidad con «distintos»: 9 %.

**Cambios de luz.** Cada draga real (90 fotos) se comparó con su propia foto alterada: dominante cálida, fría, más oscura (×0,6) y más clara (×1,3). Mediana de similitud 0,91–0,95; quedan en «coinciden» entre el 87 % (más clara) y el 98 % (más oscura). Sin balance de blancos, con dominante cálida o fría solo quedaba el 33–38 %.

## Límites

- Dos unidades del mismo modelo y pintura no se distinguen por color. Para eso hace falta evidencia (número económico, calcomanías, placa) o, a futuro, rasgos locales.
- La caja del detector incluye fondo; el anillo lo atenúa, no lo elimina. En la paleta pueden aparecer «ocre» (tierra) o «gris azulado» (sombra y cielo).
- Barro, polvo o pintura gastada cambian la firma con el tiempo.
- Los umbrales salieron de pocos datos y unidades provisionales. Hay que revisarlos con `obra reid-evaluate --reference … --ranking color` (o `mixto`) cuando haya unidades verificadas; el informe queda en `reid-evaluation-color.json` o `reid-evaluation-mixto.json`.
