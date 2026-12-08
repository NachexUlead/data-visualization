# Integración y limpieza del visor

El respaldo de Git anterior a los cambios está en `respaldo/antes-integrar-deteccion` (`45e2a30`). Incluye el árbol de trabajo versionado anterior, incluidos los cambios locales de la interfaz amarilla. Los datos locales excluidos de Git se conservaron en disco.

## Archivos modificados

- `frontend/src/main.ts` conecta la entrada **Detección de maquinaria** al catálogo histórico y mantiene los controles de fotos, cajas, búsqueda de unidades y grupos. La colección se carga al abrir el visor. La navegación a **Visualización temporal** conserva la fuente de obra y sus controles.
- `obra/api.py` sirve fotos, cajas, vistas previas, grupos y búsqueda bajo `/api/deteccion`. `obra/obras.py` y `obra/obras_api.py` mantienen las obras registradas que consume el selector de **Visualización temporal**.
- `compose.datos.yaml` sustituye el archivo de montaje anterior y carga las fotos y resultados en el mismo servicio Compose del puerto 8000. Se actualizaron `.env.example`, `.gitignore` y el README. Las dependencias de pytest y del cliente HTTP de pruebas se instalan solo en el objetivo Docker de pruebas.
- `obra/sequences.py` conserva las reglas de secuencia que comparten el filtro de tráfico y el seguimiento foto a foto. Se reutiliza la función existente de solapamiento de cajas.

## Archivos retirados

- El montaje y la navegación de la interfaz antigua, además de sus estilos de encabezado, selectores de colección y capas visuales sin consumidores.
- Pantallas y módulos de actividad, trabajo/parada, informes, mapa de calor y timelapse. Se retiraron sus comandos, sus pruebas exclusivas y las guías de las pantallas retiradas.
- Endpoints de edición y análisis de obras, anotación genérica, revisión de vínculos antiguos y la API de la pantalla multicámara retirada. El motor Python de análisis multicámara se conserva para reproducir evidencia histórica.
- Scripts de comprobación reemplazados, láminas de contacto, capturas derivadas, cachés y logs locales. El ajuste de detector experimental quedó archivado fuera del directorio de pesos activos.

## Recursos conservados

- Originales de Drive, catálogo de 31 fotos reservadas, anotaciones, pesos SiteSense, configuraciones de inferencia, resultados históricos, manifiesto congelado y vídeos fuente.
- Índice DINOv2, firmas de color, decisiones revisadas, grupos, seguimiento y comparación por detalle. El grupo LiuGong sigue marcado como probable. Las fotografías no traen una identificación física independiente que permita medir la exactitud entre cámaras.
- `frontend/src/compare-view.component.ts` y `obra/temporal.py` se verifican por SHA-256 contra el respaldo. Se conservan las herramientas que reproducen la detección o calculan las métricas sobre datos anotados.

## Validación

- Se compiló Angular para producción y se aprobaron 184 pruebas de Python en Docker. `pip check` verificó la imagen del servidor. La prueba de Chromium del comparador también cubrió arrastre, giro persistente, enlaces compartidos y vista móvil.
- En el servicio real del puerto 8000, Chromium comprobó las 31 fotos de maquinaria, la ausencia de desplegables, una foto con ambas clases, las tres tomas del grupo LiuGong y la búsqueda de coincidencias. La ruta de la interfaz anterior devolvió 404.
- En Proeri, el mismo par de fotos del 16 y el 17 de abril reprodujo 34,2 % de cambio visual, 99,7 % de solapamiento y traslación de 2 píxeles a la derecha. Se probó el deslizador con teclado y se comprobó el regreso a la detección en vista móvil.
