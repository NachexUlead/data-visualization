# Obra en el Tiempo

> Para revisar el PR 1 (maquinaria, línea de tiempo, informes y revisión) en 10 minutos, véase [docs/guia-pr1.md](docs/guia-pr1.md).

Una sola pantalla para recorrer fotografías reales de una construcción y ver los carros detectados. Angular para el visor y Python/FastAPI para la API y el análisis, ejecutados en Docker. Proyecto independiente de dIAra.

## Probar la aplicación

```bash
docker compose up --build -d
```

Abre **http://127.0.0.1:8000**. En este workspace, `.env` selecciona la fuente pública de Drive y el volumen existente conserva las 12 referencias y sus detecciones. Una instalación nueva sin configurar fotografías muestra un estado vacío; no crea imágenes de demostración.

El enlace real de la carpeta se configura mediante `OBRA_DRIVE_FOLDER_URL` en `.env`. Solo se versiona `.env.example`, con valores vacíos. Compose pasa esa variable al contenedor al arrancar; no se incorpora a la imagen ni al frontend durante la compilación. Los archivos `docker/config.*.json` conservan únicamente valores generales de ejecución.

El visor permite:

- Filtrar por fecha y recorrer capturas en orden cronológico.
- Reproducir o pausar la secuencia, elegir el ritmo y desplazarse por la línea de tiempo o las miniaturas.
- Ver u ocultar las cajas, la clase y la confianza del detector sobre la fotografía.
- Corregir visualmente la orientación con **Girar vista 180°** y abrir el original sin modificarlo.

La reproducción espera a que cargue cada imagen. Un error de carga detiene la secuencia y permite reintentar. Las fotografías no procesadas se distinguen de las procesadas sin detecciones. Las fechas y horas mostradas se infieren de los nombres; el intervalo de reproducción no representa el tiempo real transcurrido.

Se retiraron las interfaces de asociaciones, multicámara, anotaciones e informes para concentrar esta versión en la evolución visual. El código de análisis previo y sus resultados se conservan como base técnica; no se ejecutan ni se muestran en el visor.

## Datos y detector actuales

La selección parcial integrada contiene 12 fotografías de `proeri_proyecto1`, del 16 y 17 de abril de 2026. **No es todo el contenido de Drive ni un catálogo que se actualice solo.** Las imágenes se leen bajo demanda; no se guardan originales ni vistas previas de Drive en el volumen.

La demostración original usa **YOLO11n** con Ultralytics en CPU, clase `car`, umbral 0,35 y rotación de inferencia 180°. Guardó 108 observaciones en las 12 fotos. El visor consulta resultados guardados al cambiar de foto, fecha u orientación. Las cajas se almacenan en coordenadas del original y se transforman junto con la vista.

El piloto de maquinaria utiliza dos clases propias, `vagoneta` y `draga`. En esta obra, draga significa excavadora de orugas. Para consultar los datos, las métricas por clase y cómo abrir el piloto en el visor, véase [Detección de maquinaria](docs/deteccion-maquinaria.md).

## Obras ya registradas

En **http://127.0.0.1:8000/#obras** aparecen las obras ya registradas (por ejemplo `/obras/proeri-dias-completos/`). Desde ahí se abre el visor de cada una o se vuelve a analizar con barra de progreso, en la misma computadora y sin servicios de pago. La página ya no crea obras nuevas ni baja carpetas de Drive. Detalles: [Obras](docs/obras.md).

## Configurar la fuente

Para el catálogo público de Drive existente:

En una instalación nueva copia `.env.example` a `.env`, activa `OBRA_CONFIG=/app/config.drive.json` y completa `OBRA_DRIVE_FOLDER_URL` con tu enlace real. El valor de entorno tiene prioridad sobre un `drive_folder_id` de configuraciones externas. `.env` no se lee automáticamente al ejecutar Python directamente fuera de Compose; en ese caso debe exportarse la variable.

```bash
docker compose -f compose.yaml -f compose.drive.yaml up --build -d
docker compose cp ./data/drive-catalog.json obra:/data/drive-catalog.json
docker compose -f compose.yaml -f compose.drive.yaml exec obra obra drive-index --manifest /data/drive-catalog.json
docker compose -f compose.yaml -f compose.drive.yaml exec obra obra sample --limit 12
```

El archivo de referencias `data/drive-catalog.json` está excluido de Git. Contiene metadatos reales, no fotografías. Importar nuevas referencias invalida los resultados que ya no correspondan a la muestra; debe revisarse la nueva muestra antes de procesarla. No hace falta repetir estos comandos en el volumen configurado actual.

Para una carpeta de fotografías, configura `OBRA_IMAGES_PATH` con su ruta absoluta en `.env` y utiliza `compose.images.yaml` junto con `compose.yaml`. Las fotografías se montan en `/images` en modo de solo lectura; los resultados van al volumen separado `/data`:

```bash
docker compose -f compose.yaml -f compose.images.yaml up --build -d
docker compose -f compose.yaml -f compose.images.yaml exec obra obra inventory
docker compose -f compose.yaml -f compose.images.yaml exec obra obra sample --limit 12
```

No se usa una carpeta de resultados local ni se mueven los originales. El modo de carpeta puede crear vistas previas derivadas dentro del volumen; el modo Drive procesa las imágenes en memoria. Si Drive deniega acceso o limita las solicitudes, el visor muestra el error de lectura.

## Ejecutar detección de forma incremental

La imagen de la aplicación sirve las detecciones ya guardadas. Para ejecutar inferencia se usa el objetivo Docker `detection`, separado del servicio web. Requiere pesos `.pt` existentes y la inspección de la muestra documentada en `/data/reviews/<sample_id>.json`: `target_class`, `selection_reason`, y `inspected`/`observations` para cada imagen. La muestra actual ya tiene esa revisión.

Con la fuente Drive y los pesos existentes en `models/yolo11n.pt`:

```bash
export OBRA_MODELS_PATH="$PWD/models"
docker compose -f compose.yaml -f compose.drive.yaml -f compose.detection.yaml build obra
docker compose -f compose.yaml -f compose.drive.yaml -f compose.detection.yaml run --rm --no-deps obra obra detect --model /models/yolo11n.pt --confidence 0.35 --rotation 180
```

Los pesos se montan como solo lectura. El procesamiento verifica la fuente y reutiliza las detecciones cuando coinciden el contenido y los parámetros. No analiza toda la colección en cada ejecución ni descarga pesos automáticamente. Recarga el navegador para consultar resultados nuevos.

## Verificación

```bash
docker build --target test -t obra-en-el-tiempo:test .
```

67 pruebas Python aprobadas, incluidas las de configuración por entorno y rechazo de enlaces inválidos. El visor también se verifica en Chromium a 1440×1000 y 390×844 con fotografías reales. Un servidor sintético aislado comprueba cajas giradas, carga lenta, errores/reintento y diferencia entre cero detecciones y fotografía no procesada. Esas pruebas de interfaz no miden la precisión del modelo.

El visor se organiza en secciones (Fotos, Análisis, Comparar, Video e informe y Revisión); ver [docs/visor-secciones.md](docs/visor-secciones.md).

Los comandos de las pruebas de navegador están en [docs/visor-temporal.md](docs/visor-temporal.md). La evidencia anterior sobre la muestra está en [docs/hallazgos.md](docs/hallazgos.md); la implementación multicámara queda documentada como antecedente técnico en [docs/multicamara.md](docs/multicamara.md).

```bash
docker compose ps
docker compose logs -f obra
docker compose down
```

El volumen se conserva después de detener o reconstruir el servicio. No uses `down --volumes` si quieres mantener inventario y resultados. El puerto se expone únicamente en localhost y no se publica la aplicación ni las fotografías.

Para que los carros, camiones y buses de la calzada no cuenten como maquinaria ni como trabajo, véase [Vehículos de paso](docs/vehiculos-de-paso.md) (`obra passing-vehicles` con los pesos COCO `yolo11n.pt`).

Para marcar como dudosas las dragas de SiteSense que en realidad son retroexcavadoras, véase [Veto de retroexcavadoras](docs/veto-retroexcavadoras.md) (`obra backhoe-layer` con el modelo reentrenado y `obra backhoe-veto-sweep` para elegir el umbral).

Para guardar una copia del volumen (revisiones, índices, zonas; sin fotos ni pesos) y recuperarla, véase [Respaldar y restaurar los datos](docs/respaldo.md):

```bash
docker compose run --rm --no-deps -v "$PWD/../obra-respaldos:/respaldos" obra obra backup --output /respaldos --dry-run
docker compose run --rm --no-deps -v "$PWD/../obra-respaldos:/respaldos:ro" obra obra restore /respaldos/obra-respaldo-AAAAMMDD-HHMMSS.tar.gz
```

Para compartir cómo fue la semana de una obra (línea de tiempo, resumen diario y alertas, trabajando/parada y mapa de calor en una sola página imprimible), véase [Informe semanal por obra](docs/informe-semanal.md): botón «Informe semanal» en la línea de tiempo, http://127.0.0.1:8000/maquinaria/api/weekly-report.html o

```bash
docker compose run --rm obra obra weekly-report --week 2025-W46
```

## Comprobar secretos antes de un commit

```bash
bash scripts/check-secrets.sh
```

El comando utiliza Gitleaks en Docker, con resultados redactados y sin red durante el análisis. Revisa tanto lo preparado para commit como el código actual, incluidos archivos nuevos no ignorados. También bloquea archivos ignorados que se hayan añadido antes al índice. Las variantes de `.env`, credenciales, claves, catálogos y resultados quedan fuera de Git; el contexto Docker usa una lista explícita de archivos de código permitidos. El inventario generado ya no se versiona.

El comando no instala un hook automático: ejecútalo antes de preparar un commit. Alcance, resultados y límites de la comprobación: [docs/configuracion-y-secretos.md](docs/configuracion-y-secretos.md).
