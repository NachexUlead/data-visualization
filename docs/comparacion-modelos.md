# Comparación de detectores en la prueba congelada (28 nov 2026)

Aquí se comparan SiteSense YOLO26l (`yolo26l_construction_v1.pt`, el del visor) y `obra-real` v2 (YOLO11s reentrenado con fotos reales, sin días de la prueba). Se usa la [prueba congelada v1](../evaluacion/README.md): 137 fotos, 68 dragas, todas de proeri.

Criterios: confianza ≥ 0,25 e IoU ≥ 0,50. Cada foto se gira a la derecha antes de detectar. El tiempo es por foto, en CPU con 4 hilos y con la PC sin otra carga.

SiteSense no tiene las clases retroexcavadora ni manipulador. Esas clases solo se miden con `obra-real`.

## Resultados por tamaño de entrada

| Modelo | Entrada | Draga P / R | Falsas alarmas de draga | Grúa P / R | Vagoneta P / R | s por foto |
| --- | --- | --- | ---: | --- | --- | ---: |
| SiteSense | 256 | 0,81 / 0,57 | 9 | 0,69 / 0,17 | 0,36 / 0,50 | 0,08 |
| **SiteSense** | **640** | **0,82 / 0,81** | **12** | **0,85 / 0,54** | **0,28 / 0,90** | **0,28** |
| SiteSense | 960 | 0,81 / 0,82 | 13 | 0,71 / 0,52 | 0,26 / 0,90 | 0,60 |
| SiteSense | SAHI | 0,68 / 0,88 | 28 | 0,53 / 0,62 | 0,11 / 1,00 | 2,34 |
| obra-real v2 | 256 | 0,81 / 0,43 | 7 | — / 0 | — / 0 | 0,03 |
| obra-real v2 | 640 | 0,79 / 0,72 | 13 | 0,77 / 0,44 | — / 0 | 0,10 |
| obra-real v2 | 960 | 0,63 / 0,53 | 21 | 0,64 / 0,48 | 0 / 0 | 0,18 |
| obra-real v2 | SAHI | 0,53 / 0,77 | 46 | 0,54 / 0,56 | 0 / 0 | 0,70 |

En SAHI, cada foto se corta en recortes de 640 px con 20 % de solape. Esos recortes se suman a la foto entera y las cajas se unen con NMS por clase.

Con `obra-real` v2 a 640, la retroexcavadora da P 0,33 / R 0,31 y el manipulador P 0,50 / R 0,67.

### Por obra

- **proeri:** concentra todas las dragas. Las cifras de draga de la tabla son, en la práctica, las de proeri.
- **Limoncito L3:** SiteSense da 3 falsas alarmas de draga a 640 (1 a 256). `obra-real` v2 no da ninguna.
- **Limoncito, fotos crudas, y Ticabán:** ningún modelo da falsas alarmas de draga en ningún tamaño.

### De qué son las falsas alarmas de draga (640)

- **SiteSense:** 12. Siete caen sobre una retroexcavadora y cinco sobre el fondo u otros objetos.
- **obra-real v2:** 13. Diez caen sobre el fondo, dos sobre una vagoneta y una sobre una grúa.

## Zonas y veto de retroexcavadoras (SiteSense a 640)

| Variante | Draga P / R | Falsas alarmas | Dragas perdidas |
| --- | --- | ---: | ---: |
| SiteSense sola | 0,82 / 0,81 | 12 | 13 |
| + zona de obra | 0,82 / 0,81 | 12 | 13 |
| + zona + veto 0,3 | 0,87 / 0,76 | 8 | 16 |
| + zona + veto 0,5 | 0,87 / 0,79 | 8 | 14 |
| **+ zona + veto 0,6** | **0,86 / 0,81** | **9** | **13** |
| + zona + veto 0,7 | 0,83 / 0,81 | 11 | 13 |
| + zona + veto 0,9 | 0,82 / 0,81 | 12 | 13 |

El veto usa las retroexcavadoras de `obra-real` v2 a 640 con IoU ≥ 0,5.

- **La zona** solo existe en la vista v3 de proeri. No quita ninguna draga: todas las de la prueba están dentro. Con la vagoneta de SiteSense, la precisión sube de 0,28 a 0,44 y la exhaustividad baja de 0,90 a 0,70, porque quita camiones de la calzada.
- **El veto con umbral 0,6** quita 3 de las 7 falsas alarmas sobre retroexcavadoras sin perder ninguna draga. Con 0,5 quita 4 y pierde una draga verdadera.

## Decisión

- **El visor sigue con SiteSense a 640.**
  - `obra-real` v2 no lo supera en draga (exhaustividad 0,72 frente a 0,81, precisión parecida).
  - No detecta vagonetas.
  - Su única ventaja es que no da falsas alarmas en Limoncito L3.
  - Además, solo proeri tiene dragas en la prueba, así que no se puede afirmar que gane en las tres obras.
- **960 no compensa:** cuesta el doble de tiempo que 640 y no mejora. **256** pierde un tercio de las dragas.
- **SAHI** sube la exhaustividad de draga a 0,88, pero duplica las falsas alarmas y es 8 veces más lento. No conviene para el visor.
- **Veto:** vale la pena activarlo con `min_confidence: 0.6`. Necesita la capa `obra backhoe-layer` con el modelo reentrenado.
- **Siguiente paso para `obra-real`:**
  - Más ejemplos de vagoneta y de retroexcavadora.
  - Dragas de Limoncito o de Ticabán, para medir la exhaustividad fuera de proeri. Los lotes de la cola de Revisión van en esa dirección.

## Cómo se midió

Los scripts de esta medición quedaron fuera de Git porque usan las fotos locales. Los pasos fueron:

1. Para cada modelo y entrada, `YOLO.predict(conf=0.1)` sobre la foto girada.
2. Se filtra a confianza ≥ 0,25.
3. Se emparejan las cajas con las de la prueba, de mayor a menor confianza y con IoU ≥ 0,5.
4. Una falsa alarma de draga que se solapa (IoU ≥ 0,3) con una caja de otra clase se cuenta como confusión con esa clase.
