# Reentrenamiento con fotos reales (28 nov 2026)

Primera prueba de ajustar un detector propio con fotos de las cámaras de obra, comparado con SiteSense YOLO26l. Las fotos, las etiquetas y los pesos quedan fuera de Git (`data/train-real/`, `models/obra-real-y11s.pt`).

## Datos

- **271 fotos**, todas giradas a la orientación correcta antes de etiquetar:
  - proeri: 100 con draga detectada y 70 sin draga.
  - Limoncito: 31 con alguna detección y 50 sin detección.
  - Ticabán: 20 fotos.
- **Etiquetado semiautomático.** SiteSense propuso cajas de todas sus clases con confianza ≥ 0,15 (300 cajas) y revisé cada recorte a ojo para asignarle una de estas clases: draga, retroexcavadora, manipulador telescópico, grúa (incluye las piloteadoras y la grúa araña), vagoneta o descartar. Unifiqué los duplicados por IoU.
- **Resultado:** 183 cajas (87 draga, 16 retroexcavadora, 28 manipulador, 38 grúa, 14 vagoneta) y 127 fotos vacías.
- **Limitación:** un objeto que SiteSense no propuso queda sin etiquetar. Por eso la exhaustividad de SiteSense en esta prueba sale optimista.
- **Partición por obra y día:** 199 fotos para entrenamiento, 38 para validación y 34 para prueba. Así, fotos casi iguales del mismo día no quedan a la vez en entrenamiento y en prueba.

## Entrenamiento

YOLO11s (pesos base de Ultralytics) a 640 px en CPU, con `batch=8`, `seed=2026` y `patience=15`. Se detuvo en la época 45 (1,8 h). El mejor resultado fue en la época 30: mAP50 de 0,587 en validación. Por clase: draga 0,60, retroexcavadora 1,0 (con solo 2 casos), manipulador 0,52, grúa 0,68 y vagoneta 0,13.

## Prueba (34 fotos, IoU ≥ 0,50)

| Clase | Nuevo, conf. 0,25 (P / R) | Nuevo, conf. 0,50 (P / R) | SiteSense, conf. 0,25 (P / R) |
| --- | --- | --- | --- |
| Draga (9 reales) | 0,70 / 0,78 | 0,83 / 0,56 | 0,60 / 1,00 |
| Retroexcavadora (2) | 0,50 / 0,50 | 0,50 / 0,50 | no tiene la clase |
| Manipulador (6) | 0,67 / 0,67 | 1,00 / 0,50 | no tiene la clase |
| Grúa (6) | 0,33 / 0,50 | 0,50 / 0,17 | 0,60 / 0,50 |
| Vagoneta (2) | — / 0,00 | — / 0,00 | 0,33 / 1,00 |

## Lectura

- El modelo nuevo da **menos falsas alarmas de draga** (precisión 0,70–0,83 frente a 0,60), porque aprendió a separar retroexcavadoras y manipuladores. En cambio, **encuentra menos dragas**. La exhaustividad de SiteSense está inflada porque las etiquetas salieron de sus propuestas.
- La prueba tiene muy pocos casos (9 dragas, 2 vagonetas) y no permite declarar un ganador. Por ahora el visor sigue usando SiteSense.
- **Siguiente ronda:**
  1. Etiquetar a mano los objetos que el modelo no propone (vagonetas sobre todo) y llegar a 500–800 fotos.
  2. Fijar un conjunto de prueba solo de nuestras obras.
  3. Considerar sumar ejemplos de ACID (10 000 imágenes, 10 clases que incluyen excavadora, retroexcavadora, cargador, grúa móvil y volquete, pero no manipulador telescópico). Su licencia es CC BY 4.0, **sin uso comercial**: solo para investigación académica y sin redistribución, según sus términos de uso. El acceso se pide por formulario y el tamaño de descarga no está publicado. Antes de usarlo hay que confirmar que el uso en este proyecto encaja en esos términos.

## Cómo repetir

```bash
yolo detect train model=/models/yolo11s.pt data=/d/train-real/yolo/data.yaml epochs=50 imgsz=640 batch=8 device=cpu workers=2 seed=2026 patience=15
```

## Segunda ronda: obra-real v2 (28 nov 2026)

Lo único que cambia es la partición. Los 12 días de proeri con draga que pasaron a la [prueba congelada](../evaluacion/README.md) salen del entrenamiento: quedan 191 fotos de entrenamiento (112 cajas, 41 de draga) y 45 de validación (20 cajas, 10 de draga).

Se usó el mismo YOLO11s a 640 en CPU. Se detuvo en la época 40 (3,5 h, con la CPU compartida). La mejor fue la 25: mAP50 de 0,40 en validación. Los pesos quedan en `models/obra-real-y11s-v2.pt` (SHA-256 `bc54680005fcca42ce5c5c8a585726ae487764b8dbc98bd98f561764274399a4`), fuera de Git.

En la prueba congelada no supera a SiteSense: a 640, draga P 0,79 / R 0,72 frente a 0,82 / 0,81. Sí sirve para el veto de retroexcavadoras. El detalle está en [comparacion-modelos.md](comparacion-modelos.md).

```bash
yolo detect train model=/models/yolo11s.pt data=/d/train-real/yolo2/data.yaml epochs=50 imgsz=640 batch=8 device=cpu workers=2 seed=2026 patience=15 name=y11s-v2
```
