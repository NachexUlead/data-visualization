# Hallazgos y límites — 31 de octubre de 2026

**Actualización, 1 de noviembre de 2026:** el producto se concentra en un [visor temporal único](visor-temporal.md) y detecciones de carros. Se retiraron las interfaces de asociación, multicámara, anotación e informes. El código de análisis previo se conserva como antecedente técnico; no está integrado en el flujo actual. Los hallazgos sobre las fotografías que siguen se mantienen como registro de la inspección anterior.

## Estado de la evidencia

La fuente actual es la carpeta de Drive `proeri_proyecto1`, proporcionada posteriormente por el usuario. Se consultaron listados acotados de dos subcarpetas, `20260416` y `20260417`, y se preparó un catálogo de 12 referencias reales (seis por fecha). Los nombres permiten inferir fecha y hora; se conserva separada la modificación del archivo en Drive. La existencia de `control.csv` se confirmó mediante metadatos, pero su comparación sigue pendiente. El catálogo de la aplicación es una selección parcial y no permite dar conteos del conjunto completo ni de sus duplicados o huecos.

Tras inspeccionar visualmente las 12 capturas se eligió la clase general `car` y se ejecutó YOLO11n CPU, con umbral 0.35 y rotación de inferencia 180° porque el encuadre está invertido. Se obtuvieron 108 observaciones del detector; no se presentan como vehículos únicos ni como una medida de precisión. No hay anotaciones de identidad física verificadas, métricas reales multicámara ni porcentajes de avance. El `data/inventory.json` inicial del checkout permanece como estado de arranque; el inventario y las detecciones reales están en el volumen de Docker.

El software permite inventariar archivos montados o importar referencias de Drive, preparar una muestra y separar observación humana, detección, hipótesis de vínculo y evaluación. Incluye ahora configuración de cámaras/zonas/relojes, candidatos multicámara, revisión humana, IDs globales provisionales e historial. En modo Drive las fotografías se leen bajo demanda en memoria, sin conservar originales ni vistas previas en disco. El acceso público se comprobó sin trasladar credenciales del chat al contenedor ni modificar permisos. El catálogo de referencias requiere actualización explícita; sincronización automática y autenticación propia para carpetas privadas quedan pendientes. No se han publicado servicios, fotos ni resultados.

## Referencias y decisiones

El [README de dIAra](https://github.com/cgrcostarica/dIAra) describe fiscalización de obra pública mediante cámaras IoT y una etapa de detección de objetos; también menciona recursos para entrenamiento, evaluación y autenticación con Drive. Se retoman el archivo temporal y la necesidad de etiquetas para comprobar detecciones. Este proyecto tiene implementación propia, fuente local, API y frontend independientes. No se copió código, interfaz ni estructura de almacenamiento, y no se necesita dIAra para arrancar. La estructura del conjunto local sigue pendiente de inspección.

Se consultó [Multi-camera Multi-Object Tracking, Liu, Camps y Sznaier (2017)](https://arxiv.org/pdf/1709.07065), texto primario del trabajo enlazado en Semantic Scholar; esa página respondió 403. El artículo combina apariencia LOMO, dinámica IHTLS y optimización global GMMCP. Trabaja con fragmentos de video de 7–10 cuadros y evalúa personas en EPFL y DukeMTMC. Es antecedente para separar detección y asociación, y exigir evidencia temporal y espacial. No demuestra que esa dinámica sea estimable con fotografías espaciadas de maquinaria. No se reproducen el optimizador ni sus métricas como resultados propios.

El adaptador admite pesos existentes compatibles con [Ultralytics](https://docs.ultralytics.com/modes/predict/). Se ejecutó [YOLO11n](https://docs.ultralytics.com/models/yolo11/) sobre esta selección para la clase `car`, sin entrenamiento ni evaluación de precisión todavía. Cajas, puntuaciones y firmas se conservan separadas del origen. La detección de clase no identifica un objeto físico.

## Multicámara: flujo implementado, evidencia real insuficiente para asociar cámaras distintas

| Verificación necesaria | Evidencia que se debe obtener en la muestra real | Estado |
| --- | --- | --- |
| Identidad de cámara y estabilidad de vista | Nombres/CSV/EXIF si existen, puntos fijos y revisión visual; distinguir reubicación o zoom de una cámara nueva | Una vista reconocible en las 12 capturas; ningún dispositivo identificado |
| Relación entre vistas | Pares con referencias físicas comunes y zona de solapamiento; si no hay solapamiento, mapa/topología y accesos posibles | Pendiente |
| Comparabilidad temporal | Formato de nombres, zona horaria, reloj por cámara, desfase/deriva y eventos compartidos o registros independientes | Pendiente |
| Resolución del objeto | Recortes legibles, tamaño, oclusión, iluminación y similitud entre máquinas distintas | Vehículos visibles y detectados; identidad física sin verificar |
| Intervalo entre capturas | Distribución real por vista, huecos y tiempo posible de traslado; una ventana de 30 minutos no se considera validada | Pendiente |
| Evaluación humana | Pares positivos y negativos verificables, casos inciertos y observaciones de un revisor; ninguna identidad inventada | Pendiente |

El motor y la interfaz de asociación están implementados y probados con fixtures aislados. Su activación sobre datos reales exige cámaras, obra, zonas y tiempos verificados. En la muestra actual se repiten el borde del techo acanalado, la calzada diagonal y el cerramiento de obra; las 12 fotos están invertidas y carecen de campos EXIF de cámara/hora original. El control solo tiene nombres y fecha de procesamiento. Se registró una vista lógica sin afirmar identidad física de cámara y se generaron cero propuestas. No se asignan cámaras por carpeta ni se inventa una segunda vista. Evidencia, archivos y alcance del criterio de aceptación: [informe multicámara](multicamara.md).

## Límites del incremento

- Hora inferida del nombre y zona asumida; no es una certificación de la captura. Nombres no reconocidos conservan hora desconocida. Deben adaptarse los formatos después de inspeccionar la estructura real.
- En archivos montados, SHA-256 detecta duplicados exactos y tamaño/modificación permiten evitar rehash innecesario; si pueden preservarse tras un cambio de bytes, se debe usar `--rehash`. En Drive, el índice de referencias no lee bytes: su SHA-256 permanece desconocido hasta cada lectura. Solo se guardan huellas de las imágenes leídas; no se reportan duplicados globales de una selección parcial.
- Huecos por carpeta usan un umbral explícito; sin frecuencia esperada ni período de operación no se puede afirmar que faltan capturas.
- La muestra inicial busca primeros pares consecutivos por carpeta y no cubre por sí sola todas las etapas o condiciones de la obra.
- Histogramas y geometría pueden confundir objetos similares, sombras y cambios de encuadre. Asociación voraz provisional sin trayectorias ni identificación persistente. Todas las propuestas siguen marcadas como inciertas.
- Las métricas son solo de imágenes con anotación completa. Las cajas humanas pueden estar sesgadas por ver las predicciones; se recomienda revisión independiente al ampliar el estudio.
- Resultados JSON para un solo operador, sin escrituras concurrentes de anotaciones, paginación ni trabajos distribuidos. Las huellas de lecturas remotas concurrentes se protegen con un bloqueo. Lectura de imagen solo en muestra o navegación; el inventario de carpeta montada sí recorre y calcula hashes de toda la fuente, mientras el índice remoto solo importa metadatos.

## Verificación del software

Las pruebas automatizadas verifican inventario incremental, controles, conservación de bytes originales, acceso a imágenes, anotación, métricas e invalidación de vínculos usando archivos temporales de prueba. No se usan como evidencia de desempeño del modelo. El resultado final de pruebas y compilación se registra en `docs/verificacion.md`.
