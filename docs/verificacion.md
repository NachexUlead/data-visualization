# Verificación — 1 de noviembre de 2026

Estado actual: **53 pruebas Python aprobadas en Docker** y compilación de producción Angular aprobada. La interfaz se simplificó a un visor temporal único, con reproducción y cajas de detección. Conserva la selección real de 12 capturas y sus 108 observaciones del detector. Véanse los detalles y comandos en [visor-temporal.md](visor-temporal.md). Las secciones siguientes conservan el registro histórico de los incrementos anteriores, incluidas pantallas que ya se retiraron.

Verificación del visor en Chromium: aprobada con las 12 fotografías reales a 1440×1000 y 390×844, sin errores JavaScript ni desbordamiento horizontal. Se recorrieron filtros, anterior/siguiente, reproducción/pausa, deslizador, cajas y lectura de un original. Un servidor aislado de cuatro fixtures comprobó además transformación de cajas al girar, espera de una imagen lenta, parada ante error, recuperación por reintento y mensajes distintos para cero detecciones y captura sin procesar. No se añadieron fixtures al volumen real ni se midió precisión con ellos. Se corrigieron los nombres accesibles de los selectores de fecha y ritmo detectados durante la prueba.

Entorno: Python 3.12.3, Node.js 22.22.0, npm 10.9.4. Dependencias Python en un entorno temporal de prueba, y npm en `frontend/node_modules`; instalación reproducible documentada en README.md y archivos de bloqueo incluidos.

- `python -m pytest -q`: **12 pruebas aprobadas**. Starlette emite una advertencia de deprecación de su integración con httpx; no afecta el resultado de las pruebas.
- `npm run build`: compilación de producción Angular aprobada, con verificación estricta de TypeScript y plantillas. Sin recursos de imágenes ni fuentes remotas.
- Servidor FastAPI iniciado temporalmente en `127.0.0.1:8000`: `GET /` devuelve el HTML compilado con título “Obra en el Tiempo”; `GET /api/state` devuelve `pending_source` y `summary: null`.
- CLI: ayuda disponible; `inventory` sin ruta válida termina con error explícito y no genera un inventario vacío que pudiera confundirse con una colección real.
- Pruebas de la API: original conserva bytes, vista previa JPEG se escribe aparte, caja inválida se rechaza, imagen ajena al inventario devuelve 404 y archivo cambiado devuelve 409. Escrituras de un origen web ajeno se rechazan.
- Adaptador del detector: verificado con modelo simulado exclusivamente en tests para comprobar caché por contenido/parámetros, salida estructurada y exigencia de inspección previa. **No equivale a ejecutar ni validar un modelo de visión real.**

La primera ejecución de TestClient quedó bloqueada en el aislamiento de herramientas. La ejecución autorizada fuera del aislamiento completó las pruebas; no se deshabilitaron pruebas ni controles de la aplicación.

En la verificación inicial no había un navegador de pruebas disponible. Posteriormente se preparó Chromium aislado en Docker y se incorporaron inspección visual, detección real y pruebas del incremento multicámara, descritas más abajo. La evaluación de identidades físicas reales entre cámaras sigue pendiente.

## Docker

- Docker Engine 29.5.2 y Docker Compose 5.1.4: configuración base y combinación de los archivos para imágenes y detección válidas.
- `docker build --target test -t obra-en-el-tiempo:test .`: construcción aprobada; Angular compilado dentro de Docker y **12 pruebas aprobadas** dentro del contenedor, con la misma advertencia de Starlette/httpx.
- `docker compose up --build -d --wait --wait-timeout 60`: imagen local construida y servicio `healthy`, escuchando en `127.0.0.1:8000`.
- Comprobados por HTTP el HTML del frontend y `/api/state`: estado `pending_source`, sin inventario real ni métricas inventadas.
- Comprobados usuario UID 10001 y escritura en el volumen `/data`; el archivo temporal de comprobación fue eliminado. Los archivos adicionales de Compose exigen montajes de fotografías y pesos de solo lectura, sin crear silenciosamente carpetas de origen inexistentes.
- La variante opcional `detection` tiene configuración Compose validada; no se construyó ni se ejecutó con pesos o fotografías reales en esta verificación. El montaje de la fuente real sigue pendiente de recibir la ruta.
- La aplicación quedó iniciada en Docker local. No se subió la imagen a un registro ni se publicó la aplicación.

## Presentación de la aplicación

Interfaz actualizada con encabezado y navegación en azules claros, paneles blancos y texto de contraste. La paleta está centralizada en variables CSS `--color-*` en `:root` de `frontend/src/styles.css`, incluidos bordes, sombras y cajas de anotación. El color del navegador se obtiene de `--color-header`, sin duplicar un valor en HTML. Se retiraron las etiquetas de entorno local y las instrucciones de terminal/configuración de las pantallas del producto. Los estados vacíos describen las tareas de cada sección y conservan la ausencia de fotografías y resultados reales. Las cajas del modelo son azules continuas y las anotaciones humanas blancas discontinuas.

Verificados la compilación Angular dentro de Docker, el servicio saludable y la entrega HTTP de los nuevos estilos y textos. Los cambios posteriores del flujo multicámara y su validación de interfaz se documentan aparte.

## Lectura bajo demanda desde Drive

**27 pruebas aprobadas dentro de Docker.** Cubren índice sin solicitudes de imágenes, validación de IDs y rutas, protección frente a HTML de inicio de sesión, acceso denegado, timeout, tamaño excesivo, cambios de contenido con igual tamaño, invalidación de muestra, anotaciones por referencia y comprobación de que las vistas previas remotas no crean una caché de archivos de imagen. Un modelo simulado verifica además que la muestra remota se analiza en memoria y reutiliza inferencia. Las pruebas automatizadas usan fixtures en memoria; no son métricas de un detector.

Se preparó una selección de 12 referencias reales de dos fechas, con un total de 1 210 828 bytes declarado por Drive. Ese tamaño es la suma de metadatos, no un porcentaje del conjunto. `control.csv` se conserva como referencia localizada, con comparación pendiente. No se guardan URLs firmadas ni credenciales de la conexión del chat en la imagen o el volumen.

Comprobación real mediante la API del contenedor: **12 vistas previas y 2 originales válidos**, todos leídos bajo demanda desde Drive y verificados como imágenes con Pillow. Respuestas con `Cache-Control: no-store`; **0 archivos de imagen persistentes** en `/data` y sin carpeta de caché de vistas previas. El registro de comprobación, con dimensiones y conteos operativos, está en `/data/drive-read-check.json`; no contiene fotografías. Esta comprobación no mide detección, asociación ni avance de la obra.

## Incremento multicámara

- **50 pruebas aprobadas** con `docker build --target test -t obra-en-el-tiempo:test .`. Las advertencias corresponden a deprecaciones de Starlette/httpx y Pillow; no se omitieron comprobaciones.
- Detección real YOLO11n CPU: 12 fotos, clase `car`, umbral 0.35, rotación de inferencia 180°, **108 observaciones**. Las cajas se mapearon de nuevo al original. No hay anotación completa de detecciones ni precisión medida.
- Inspección visual de las 12 fotos y lectura de EXIF, incluida la subestructura EXIF IFD: cero etiquetas EXIF en cada imagen. Se reconoció una vista común, sin identificar el dispositivo físico. El control leído tiene 19 992 registros entre nombres fechados de 20251002 a 20260406, sin registros de las dos fechas de la muestra y sin columna de cámara.
- Caso real en Chromium: abrir una detección desde el visor, entrar en multicámara, consultar su historial individual, generar cero propuestas justificadas, consultar evaluación sin métricas inventadas y recorrer la configuración. Resoluciones de prueba: 1440×1000 y 390×844; sin errores JavaScript ni desbordamiento horizontal comprobado a 390 px.
- Caso sintético **aislado y sin volumen real** en Chromium: ver las dos imágenes/cajas y ambos enlaces de originales, confirmar mismo objeto, consultar historial de dos observaciones, rechazar y verificar separación en una observación, y dejar incierto. Este ensayo verifica interfaz y lógica, no identidad física real.
- La prueba de navegador permitió corregir una carrera entre la carga de evidencia y un cambio rápido de pestaña. Se mantienen las decisiones al actualizar la vista y se conserva el foco de la detección cuando corresponde.
- El servidor de fixtures se detuvo después del ensayo. La aplicación principal quedó saludable en Docker, con **cero vínculos multicámara reales**, 108 IDs provisionales individuales y **cero archivos de imagen persistentes** en el volumen.

Detalle de métodos, evidencia, restricciones, comandos, lista de archivos y criterio de aceptación: [multicamara.md](multicamara.md). El informe real está en `/data/multicamera-real-check.json`; la inspección de cámaras/vistas, en `/data/multicamera-view-audit.json`.
