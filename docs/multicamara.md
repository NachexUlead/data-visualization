# Asociación multicámara — incremento sobre la aplicación existente

Registro de la inspección multicámara. El procesamiento histórico sigue disponible mediante `obra multicamera` y el módulo Python `obra.multicamera`.

Fecha de trabajo: 31 de octubre de 2026, America/Costa_Rica. Los registros de ejecución conservan UTC, por lo que algunos tienen fecha 1 de noviembre.

La aplicación existente mantiene Angular, FastAPI, Docker y la lectura de Drive bajo demanda. No se reconstruyó el inventario ni se creó otro proyecto. La fuente configurada era Drive; no había una carpeta local configurada. Se mantuvo esa fuente y su selección de 12 fotografías, sin descargar originales ni vistas previas a disco.

## Resultado real y límite del criterio de aceptación

Antes del incremento no existían `run.json` ni detecciones guardadas. Se inspeccionaron visualmente las 12 fotografías antes de elegir la clase `car`. La inspección se hizo mediante una hoja de contacto generada en memoria, y se leyeron sus metadatos EXIF en memoria.

| Evidencia real | Resultado |
| --- | --- |
| Muestra integrada | 12 fotografías: seis del 16 y seis del 17 de abril de 2026 |
| Dimensiones | 1280 × 1024 en las 12 imágenes |
| Nombres de carpeta | `20260416` y `20260417`: identifican fechas, no cámaras |
| EXIF | Sin Make, Model, BodySerialNumber, CameraSerialNumber, DateTime, DateTimeOriginal ni Orientation en las 12 capturas inspeccionadas |
| `control.csv` | `original_filename,new_filename,processing_date`; 19 992 registros, nombres fechados entre 20251002 y 20260406, sin las dos fechas de la muestra ni columna de cámara |
| Vista reconocible | Un mismo encuadre invertido, con borde de techo acanalado, calzada diagonal y cerramiento del frente de obra coincidentes |
| Dispositivos físicos identificados | Ninguno; una vista reconocible no prueba la identidad del dispositivo |
| Nombre administrativo de la obra y relojes | Sin verificar; la hora del nombre y la zona asumida permanecen separadas de la fecha de procesamiento |
| Detección real | YOLO11n CPU, clase `car`, umbral 0.35, entrada 640, rotación de inferencia 180°: **108 observaciones del detector en 12 fotos** |
| Correspondencias entre cámaras verificadas | **0 propuestas**; no existe una segunda cámara identificada en esta muestra |
| Identidades físicas de referencia anotadas | **0** |
| Precisión y fragmentación reales multicámara | **Sin medir (`null`)**, por falta de correspondencias verificadas entre cámaras |
| Archivos de imagen persistentes en el volumen | **0** |

Las 108 observaciones no son 108 vehículos únicos y no constituyen una medida de precisión. No se han anotado completamente las detecciones para medir TP/FP/FN. Los autos visibles justifican probar la clase general `car`; no se renombra maquinaria ni se infieren matrículas o identidades.

Ejemplos concretos que respaldan el encuadre común:

- `20260416/20260416-155320.jpg`.
- `20260417/20260417-122555.jpg`.

Los identificadores remotos de estas fotografías se conservan únicamente en los resultados del volumen, excluidos de Git.

El hallazgo se limita a la selección integrada: no demuestra que toda la carpeta de Drive tenga una sola cámara.

La inspección y configuración quedan en `/data/multicamera-view-audit.json` y `/data/multicamera-config.json`. La entidad `vista-observada-01` es un identificador interno de vista, con la cámara física **sin verificar**. La obra usa un nombre de colección igualmente sin verificar. No se cambió ninguna bandera para forzar un resultado multicámara.

## Candidatos, IDs y revisión humana

Se usan las detecciones vigentes del modelo existente, sin volver a ejecutar inferencia para generar correspondencias. Cada nodo conserva fotografía, clase, caja, puntuación, SHA-256 observado, revisión de fuente, ID de detección local y modelo. El ID local identifica una detección dentro de una foto; **no se presenta como una trayectoria local verificada**.

Una propuesta automática exige simultáneamente:

- Asignaciones de imágenes, cámaras, obra y tiempos verificados; dos cámaras distintas dentro de una misma obra.
- Una relación verificada entre las zonas observadas y un intervalo temporal completo —incluida su incertidumbre— dentro de la ventana declarada.
- Misma clase y contenido de imagen distinto. Dos copias exactas de una foto no se usan para simular cámaras diferentes.
- Apariencia compatible: histograma RGB y patrón espacial 8×8 normalizado después de restar la media de cada canal. Un recorte uniforme de un color se considera insuficiente.

El descriptor `rgb-grid-v1` es una aproximación explicable, no un modelo entrenado de reidentificación. La similitud combina `0.4 × color + 0.6 × patrón`. Umbrales iniciales: color ≥ 0.75, patrón ≥ 0.87, combinado ≥ 0.85. Para agrupar provisionalmente se exige mejor candidato mutuo dentro del par de fotografías y margen ≥ 0.06 frente a alternativas. Los parámetros/versiones forman parte del contexto de las propuestas. **No están calibrados como probabilidades ni se han validado con correspondencias reales multicámara.** Cambios de perspectiva, oclusión y vehículos de apariencia similar siguen siendo límites importantes.

No se compara IoU de cajas entre cámaras como si compartieran coordenadas. Las relaciones entre zonas y tiempos se documentan explícitamente. Una coincidencia de clase, color o tiempo por sí sola no crea identidad automática.

Los grupos llevan un **ID global provisional**, derivado de las observaciones y vínculos activos. Las propuestas ambiguas conservan un ID de propuesta y no unen automáticamente los grupos. La interfaz muestra cámara A y B, hora de captura, cajas, originales, similitudes, ventana temporal y evidencia de zonas, con acciones:

- **Confirmar mismo objeto:** une observaciones mediante una decisión humana registrada.
- **Rechazar correspondencia:** impone una incompatibilidad y recalcula los IDs, incluidos posibles caminos transitivos.
- **Dejar incierta:** conserva la revisión sin confirmar la unión.

Los IDs y los historiales se recalculan después de cada decisión, de manera que una revisión pueda separar un grupo previamente unido. Nunca se unen dos detecciones de la misma fotografía ni clases u obras incompatibles. Una confirmación contradictoria con un rechazo o con otros vínculos confirmados devuelve 409 y explica qué vínculo debe revisarse; no cambia decisiones previas silenciosamente. **Ver todas las propuestas** permite localizar otros vínculos si hay un conflicto transitivo.

El historial ordena las observaciones por hora corregida y distingue grupos sugeridos, vínculos confirmados por revisor y observaciones sin vincular. Los rechazos relacionados permanecen visibles. Las decisiones tienen historial de revisión, autor declarado, notas y fecha; el sistema está diseñado para un operador y un proceso API, no para escrituras multiproceso concurrentes.

Una propuesta manual puede recuperar una correspondencia omitida por apariencia, con motivo explícito. Sigue exigiendo cámaras, obra, zonas y tiempos compatibles y verificados. Se crea incierta y no une IDs hasta confirmación humana.

## Evaluación

Las referencias del motor aceptan etiquetas de identidad física con evidencia independiente. No se reutiliza automáticamente un ID propuesto o una decisión de enlace como verdad de referencia. Solo cuentan detecciones vigentes con asignaciones verificadas. Las etiquetas pueden corregirse o retirarse.

Se reportan propuestas automáticas anotadas correctas/falsas, precisión sobre esas propuestas, vínculos positivos conocidos omitidos, identidades fragmentadas, fragmentos adicionales y grupos que mezclan etiquetas físicas distintas. Se distinguen agrupaciones provisionales de componentes sustentados por confirmaciones. Fragmentación requiere al menos una identidad de referencia observada en dos cámaras. Los denominadores ausentes producen `null`, no porcentajes inventados.

En la muestra real hay cero identidades de referencia entre cámaras; precisión y fragmentación permanecen sin medir. Para completar la evaluación real hacen falta capturas de dos cámaras identificadas, relaciones y tiempos verificables, y pares positivos y negativos anotados independientemente.

## Repetir la detección, sin volver a inventariar

Los pesos oficiales [YOLO11n](https://docs.ultralytics.com/models/yolo11/) están en `models/yolo11n.pt`, excluidos de Git. Su SHA-256 en la ejecución real fue `0ebbc80d4a7680d14987a577cd21342b65ecfd94632bd9a8da63ae6417644ee1`; Ultralytics 8.4.196, CPU, clase `car`, entrada 640, umbral 0.35 y rotación de inferencia 180°. Las cajas se devuelven a las coordenadas del original, que permanece intacto.

La configuración del detector continúa siendo la del archivo de revisión de la muestra: inspección, clase y justificación son obligatorias. Para ejecutar el trabajador opcional con Drive:

```bash
# Configura OBRA_MODELS_PATH en .env con la carpeta absoluta de pesos.
docker compose -f compose.yaml -f compose.drive.yaml -f compose.detection.yaml build obra
docker compose -f compose.yaml -f compose.drive.yaml -f compose.detection.yaml run --rm --no-deps obra obra detect --model /models/yolo11n.pt --confidence 0.35 --rotation 180
docker compose exec obra obra multicamera
```

El trabajador no necesita sustituir al servidor web. La inferencia es incremental por imagen/modelo/parámetros; vuelve a verificar bytes de la muestra en memoria, pero reutiliza detecciones compatibles. Generar propuestas multicámara solo lee metadatos y descriptores existentes.

## Pruebas

La suite `tests/test_multicamera.py` verifica el motor con fixtures. Los resultados históricos descritos arriba proceden de la inspección de fotografías reales.

Productos reales adicionales en el volumen: `run.json`, `detections/`, revisión de la muestra, `multicamera-config.json`, `multicamera-view-audit.json`, `multicamera-proposals.json` y `multicamera-real-check.json`. Decisiones y etiquetas se guardarán cuando existan revisiones reales. No se crearon fotografías, pares de cámaras ni identidades físicas de demostración en ese volumen.
