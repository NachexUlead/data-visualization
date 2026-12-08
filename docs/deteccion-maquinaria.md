# Detección de vagonetas y dragas

En este proyecto, **vagoneta** designa un camión de volteo y **draga** una excavadora de orugas. La anotación encierra las partes visibles del objeto, incluida la tolva o el brazo. Las retroexcavadoras sirven como negativos difíciles tras revisar el resto de la imagen. Una foto con las dos clases lleva las dos etiquetas.

## Investigación y decisión

| Alternativa | Aplicación en este proyecto |
| --- | --- |
| ACID, conjunto especializado en maquinaria | Incluye camiones de volteo y excavadoras. Sus clases y anotaciones sirven para ampliar el entrenamiento si se verifica la licencia de la selección y se mantiene separado el conjunto local de prueba. [Proyecto ACID](https://www.acidb.net/) |
| SiteSense, pesos especializados YOLO26l | El detector de los autores incluye `Dump Truck` y `Excavator` y fue entrenado para vistas aéreas. Sirve de referencia externa para las dos clases. [Ficha de SiteSense](https://huggingface.co/Zaafan/sitesense-weights) |
| YOLO-World, detector con clases definidas por texto | Podría acelerar el etiquetado inicial. Las cajas sugeridas requieren revisión, en especial cuando hay excavadoras y retroexcavadoras juntas. [Artículo de YOLO-World](https://openaccess.thecvf.com/content/CVPR2024/html/Cheng_YOLO-World_Real-Time_Open-Vocabulary_Object_Detection_CVPR_2024_paper.html) |
| YOLO11n ajustado con fotografías de Drive | Reutiliza los pesos base y la inferencia Ultralytics que ya utiliza el proyecto. El ajuste aprende dos clases propias y el visor recibe cajas para ambas en la misma respuesta. [Uso de Ultralytics en Python](https://docs.ultralytics.com/usage/python/) |

## Fotografías y particiones

Se inspeccionaron 121 archivos de Drive. Había 41 fotos en la carpeta de vagonetas, 40 en excavadoras, 40 en retroexcavadoras y una carpeta de negativos vacía. El piloto usa 114 imágenes. Se excluyeron dos imágenes de excavadoras y cinco de retroexcavadoras por marca de agua, recorte o contenido ambiguo. Las cajas se trazaron visualmente sobre las imágenes. Se agruparon las tomas visualmente similares dentro de una misma partición y se comprobó que no hubiera duplicados exactos ni pares con distancia de hasta 7 en el hash visual de diferencias de 64 bits entre particiones. [Carpeta de Drive](https://drive.google.com/drive/folders/11UtiyDLVmm4ZtKYsrEqv0lSJPo7s7flQ)

| Partición | Fotografías | Cajas de vagoneta | Cajas de draga | Fotos sin las dos clases |
| --- | ---: | ---: | ---: | ---: |
| Entrenamiento | 59 | 21 | 18 | 20 |
| Validación para seleccionar pesos | 24 | 9 | 8 | 7 |
| Prueba reservada | 31 | 13 | 12 | 8 |

La prueba reservada tiene dos fotos con ambas clases. Las 114 imágenes anotadas carecen de fecha de captura y modelo de cámara en los campos EXIF revisados. La carpeta incluye recortes y material con indicios de procedencia diversa. El ensayo mide desempeño sobre esta selección de fotografías. La procedencia de una obra específica, la independencia entre cámaras o días y la identidad física de las máquinas requieren registros aparte.

## Resultados en 31 fotos reservadas

| Modelo y entrada | AP50 vagoneta | AP50 draga | mAP50 | mAP50–95 |
| --- | ---: | ---: | ---: | ---: |
| SiteSense YOLO26l, color | 99,0 % | 99,5 % | 99,3 % | 79,2 % |
| SiteSense YOLO26l, grises | 92,5 % | 99,5 % | 96,0 % | 77,5 % |
| YOLO11n ajustado, color | 70,1 % | 72,7 % | 71,4 % | 53,2 % |
| YOLO11n ajustado, grises | 74,9 % | 88,0 % | 81,5 % | 57,8 % |

AP50 integra precisión y exhaustividad al variar el umbral de confianza, con solapamiento de caja IoU ≥ 0,50. mAP50–95 promedia las dos clases y varios umbrales de IoU. Las cuatro evaluaciones usaron una entrada de 256 píxeles en CPU. La comparación de SiteSense usa las clases específicas `dump_truck` y `excavator`. Los pesos especializados fueron entrenados con datos externos y el origen de algunas fotos de la prueba es desconocido, por lo que no se puede descartar que haya imágenes con una procedencia compartida.

El modelo ajustado en color, a confianza 0,25 e IoU 0,50, obtuvo 6 aciertos y 2 falsas alarmas para vagoneta (75,0 % de precisión y 46,2 % de exhaustividad). Para draga obtuvo 12 aciertos y 36 falsas alarmas (25,0 % y 100 % respectivamente). Marcó dragas en las ocho fotos negativas y omitió las vagonetas de las dos fotos con ambas clases. Los grises mejoraron su AP en esta selección. SiteSense obtuvo sus mejores resultados en color, que es la entrada usada en el visor.

### SiteSense en el visor

| Clase | Aciertos | Falsas alarmas | Omisiones | Precisión | Exhaustividad |
| --- | ---: | ---: | ---: | ---: | ---: |
| Vagoneta | 12 | 1 | 1 | 92,3 % | 92,3 % |
| Draga | 12 | 2 | 0 | 85,7 % | 100,0 % |

Resultados de la ruta de inferencia del visor con entrada de 256 píxeles, confianza 0,25 e IoU ≥ 0,50. Obtuvo al menos una caja correcta de cada clase en las dos fotos mixtas. La segunda foto también tuvo dos cajas de draga sin correspondencia en la anotación. En las ocho fotos negativas no produjo detecciones. Se verificó la visualización de ambas clases sobre la misma foto en Chromium. Pasaron las 69 pruebas Python y compiló Angular.

El servicio muestra las detecciones directamente en la sección **Detección de maquinaria**. Para montar las fotos y resultados conservados en la interfaz amarilla, inicia el proyecto con estos dos archivos.

~~~powershell
docker compose -f compose.yaml -f compose.datos.yaml up -d --build
~~~

Si `.env` ya indica ambos archivos en `COMPOSE_FILE`, basta con ejecutar `docker compose up -d --build`.

## Repetir el proceso

`obra detection-dataset --manifest MANIFIESTO.json --output DATASET` usa el inventario de la fuente configurada. El manifiesto contiene una lista `images`. Cada entrada tiene `path` tal como aparece en el inventario, `source_sha256`, `group` (obra, cámara y secuencia, cuando se conocen), `split` (`train`, `val` o `test`), `complete: true` y `boxes_by_class`. Este último incluye `vagoneta` y `draga`, cada una con sus cajas normalizadas `[x1,y1,x2,y2]`. Una lista vacía indica ausencia de esa clase tras revisar la imagen completa. El exportador coteja las huellas, bloquea cruces de grupo entre particiones y genera imágenes RGB y etiquetas en formato YOLO. Si el manifiesto trae `classes` (por ejemplo, las cinco clases de la [cola de revisión](cola-revision.md)), esas clases y su orden definen el dataset y la partición test puede venir aparte.

~~~bash
yolo detect train model=/models/yolo11n.pt data=/audit/yolo-pilot/data.yaml epochs=10 imgsz=256 batch=8 device=cpu workers=0 seed=2026 patience=0 freeze=10 deterministic=False plots=False amp=False mosaic=.3 hsv_h=.015 hsv_s=.45 hsv_v=.30
obra detection-validate --model /audit/historico-obra-maquinaria-piloto.pt --dataset /audit/yolo-pilot --imgsz 256 --compare-grayscale --report /audit/pilot-results.json
~~~

El validador calcula AP por clase en `test`. La variante de grises usa las mismas imágenes, las mismas cajas y los mismos pesos. En el visor, el archivo de revisión de la muestra usa `"target_classes": ["vagoneta", "draga"]` y mantiene el registro de inspección. Para reproducir las cajas del ajuste experimental se usa `obra detect --model /audit/historico-obra-maquinaria-piloto.pt --confidence 0.25 --imgsz 256`. El evaluador lee las anotaciones multiclase con `boxes_by_class` y `obra report` obtiene precisión y exhaustividad por clase a IoU 0,50 para las fotos completamente anotadas.

Para recrear las detecciones de la colección con SiteSense, verifica `"model_class_names": {"vagoneta": "dump_truck", "draga": "excavator"}` al archivo de revisión y ejecuta el detector con su configuración de muestra y sus pesos.

~~~sh
docker compose -f compose.yaml -f compose.datos.yaml -f compose.detection.yaml run --rm --no-deps obra obra --config /audit/holdout-config.json detect --model /audit/sitesense-yolo26l.pt --confidence 0.25 --imgsz 256
~~~

El mapeo conserva las etiquetas del visor y forma parte de la firma de la corrida.

El manifiesto revisado, las fotos de trabajo, los pesos de SiteSense y los informes JSON están en `data/maquinaria-audit/`. El modelo ajustado se conserva en `data/historico/obra-maquinaria-piloto.pt`. Para reproducir su evaluación en Docker, móntalo en `/audit/historico-obra-maquinaria-piloto.pt`. Estas carpetas se excluyen de Git. Los pesos se bajan de la [carpeta compartida de pesos y datos](https://drive.google.com/drive/folders/1TRbAnFXepuqaze9ghbbLtc7bhbuOthLI?usp=drive_link). El piloto usa un directorio de resultados independiente del volumen de la demostración de carros.

## Buscar otras fotos de una draga

En **Detección de maquinaria**, el botón **¿Es la misma máquina?** compara el recorte de la draga seleccionada contra los recortes de la misma colección. La búsqueda prioriza las coincidencias con evidencia revisada y usa la similitud coseno de embeddings de DINOv2 Small para ordenar dentro de cada categoría. Cada resultado abre la captura en el visor. La búsqueda descarta fotos duplicadas por contenido y compara detecciones de la clase seleccionada. La puntuación indica parecido visual. Desde el 1-dic-2026 cada resultado muestra también la **firma de color** de la draga y se puede ordenar por «Color y forma», «Solo color» o «Solo forma»; ver [firma-color-dragas.md](firma-color-dragas.md).

El índice se genera con `obra --config CONFIG reid-index --model MODELO.onnx` tras instalar `python -m pip install -e '.[reid]'` en el entorno de procesamiento. El piloto utiliza la conversión ONNX uint8 de [Xenova, revisión c2bb04a](https://huggingface.co/Xenova/dinov2-small/tree/c2bb04a/onnx). Se preserva la proporción del recorte antes de extraer el token CLS. El servidor consulta el archivo `reid-index.json` y requiere regenerarlo cuando cambia la muestra o la configuración del detector. [Ficha técnica de DINOv2](https://github.com/facebookresearch/dinov2/blob/main/MODEL_CARD.md)

El archivo local opcional `reid-review.json` enlaza cada grupo a `sample_id` y `signature`. Cada grupo contiene `status` (`probable` o `confirmed`), `evidence` y una lista `members` con `image_id`, `detection_id` y `source_sha256`. Un grupo confirmado también requiere un `unit_id` persistente de la obra. Las fotos `excavadora_037.PNG`, `excavadora_038.PNG` y `excavadora_039.PNG` quedaron registradas como unidad probable por sus calcomanías, detalles de carrocería y entorno compartido. La evaluación de identidad necesita una referencia independiente con varias observaciones de cada unidad y casos de unidades distintas del mismo tipo y color.

En una primera ejecución histórica, el piloto indexó 14 detecciones en 12 fotos. Al usar `excavadora_038.PNG` como consulta, la similitud visual sola asignó 0,857 a `excavadora_014.PNG` y 0,844 a `excavadora_039.PNG`. El visor da prioridad a la evidencia revisada de las fotos 037 y 039 y mantiene la 014 como parecido visual. Este ejemplo ilustra cómo se ordena la búsqueda.

## Evaluar el buscador de dragas

La evaluación del buscador es independiente de las métricas de detección. Mide si, dada una draga, las otras fotos de **la misma unidad física** aparecen primero. Solo usa la similitud coseno del índice; no lee `reid-review.json` ni el orden del visor, porque ese orden ya favorece los grupos revisados y la medición sería circular.

1. Generar la plantilla con las dragas de la corrida activa:
   `obra --config CONFIG reid-evaluate --template data/reid-reference.json`
2. Completar `unit_id` y `evidence` solo cuando la unidad sea verificable (placa, número económico, calcomanía, registro de la obra). Las filas vacías se ignoran. Si se llena una sola de las dos columnas, el comando se detiene. `camera` es opcional.
3. Ejecutar `obra --config CONFIG reid-evaluate --reference data/reid-reference.json`. El resultado queda en `reid-evaluation.json` y contiene:
   - `top1` y `top5`: proporción de consultas cuya primera coincidencia correcta queda en esa posición o antes.
   - `mAP`: precisión promedio de todas las coincidencias correctas.
   - `cross_day`: top-k usando solo candidatos de otro día, para no premiar fotos casi idénticas tomadas minutos después.
   - `confusion`: unidad real contra la unidad del primer resultado.
   - `queries`: el detalle de cada consulta.

Las consultas sin otra observación de la misma unidad no entran al denominador. Cuando no hay ninguna consulta válida, las métricas valen `null`, no cero. La galería es cerrada: solo participan las detecciones etiquetadas. Para que la tabla de confusiones sea útil se necesitan al menos dos unidades distintas del mismo tipo. El archivo de referencia y el reporte quedan fuera de Git junto con el resto de `data/`.

## Cámaras montadas al revés

Algunas cámaras de obra están invertidas. Si se detecta sin girar la imagen, SiteSense marca autos y árboles como dragas. La orientación de inferencia se declara en la configuración con `camera_rotation`:

- `0` o `180` aplica el mismo valor a toda la fuente.
- Un objeto `{"carpeta": 180, "*": 0}` asigna un valor por cámara. La carpeta es la `folder_hint` del inventario y `"*"` fija el valor por omisión.

`obra detect` usa ese valor cuando no se pasa `--rotation`. Si se pasa, prevalece sobre la configuración. La foto original no se modifica: se gira solo la entrada del modelo y las cajas vuelven a las coordenadas originales. Cada resultado guarda la `rotation` usada. Si las cámaras de una muestra tienen orientaciones distintas, la corrida registra `"rotation": "por-camara"` y la tabla `rotation_by_camera`. La firma de la corrida cambia cuando cambia la asignación. `reid-index` gira los recortes de cámaras invertidas antes de calcular el embedding, así que los índices anteriores (`dinov2-small-cls-rgb-v1`) deben regenerarse.

## Filtro de fotos inválidas

`obra --config CONFIG quality` mide cada foto del inventario (`--scope sample` mide solo la muestra) y guarda `quality.json` en la carpeta de resultados. Las medidas se toman con la orientación de `camera_rotation`. Una foto se marca cuando:

| Marca | Regla por omisión |
| --- | --- |
| `oscura` | Brillo medio < 40 (0–255): de noche o lente tapada |
| `sobreexpuesta` | Brillo medio > 230 |
| `sin_contraste` | Desviación de luminancia < 20: imagen lavada, empañada o con la cámara apuntando a un plano (techo, pared) |
| `borrosa` | Desviación de bordes < 9 a 256 px: lente empañada o desenfocada |
| `encuadre` | Distancia mediana de dHash > 30 (de 64) a las 6 fotos anteriores y posteriores de la misma cámara |
| `camara_movida` | No coincide con la vista de referencia de su tramo de cámara: parecido de bordes < 0,25, encuadre corrido > 15 % o una gran zona lisa nueva (techo, alero, cielo). Ver [camara-movida.md](camara-movida.md) |

`encuadre` compara con fotos cercanas en el tiempo: un cambio de vista que se mantiene varios días se acepta como la nueva vista y solo se marcan las fotos aisladas. `camara_movida` compara con la referencia del tramo, así que también marca una cámara que quedó movida varios días; si el cambio es una vista nueva legítima, se declara como periodo nuevo en `camera_periods`. Los umbrales se ajustan con `quality_thresholds` en la configuración. Cuando existe `quality.json`, `obra sample` deja fuera las fotos marcadas. Para incluirlas, se usa `"exclude_invalid_photos": false`.

Calibración (nov 2026): de 1031 fotos diurnas de proeri, Limoncito y Ticabán, el filtro marcó 20, todas de proeri. Al revisarlas a ojo, las 20 eran inválidas: 14 con la cámara apuntando al cielo raso, 2 con la lente empañada, 1 negra, 1 verde, 1 sobreexpuesta y 1 con colores invertidos. En las láminas revisadas no vi fotos útiles marcadas por error.
