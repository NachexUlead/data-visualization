# Obra en el Tiempo

Visor local de fotografías de obra con Angular y FastAPI. Docker Compose ejecuta un solo servicio en el puerto 8000.

## Iniciar el visor

1. Instala Docker con Compose. En una instalación nueva, copia `.env.example` a `.env`.
2. Para cargar las detecciones conservadas, coloca la colección en `data/maquinaria-audit/`. El montaje espera `holdout-config.json`, las fotografías en `holdout/` y las detecciones, revisiones e índices en `holdout-results/`.
3. Para Visualización temporal, configura `OBRA_DRIVE_FOLDER_URL` y `OBRA_CONFIG=/app/config.drive.json` si usas Drive público. Para un directorio local, usa `compose.images.yaml` y `OBRA_IMAGES_PATH`. Las obras ya registradas leen sus fotografías de `OBRA_FOTOS_PATH`.

~~~powershell
docker compose -f compose.yaml -f compose.datos.yaml up -d --build
docker compose ps
~~~

Si esos dos archivos ya figuran en `COMPOSE_FILE` en `.env`, basta con `docker compose up -d --build`. El volumen `results` conserva el catálogo y los resultados de la obra principal entre reconstrucciones.

Si `OBRA_CONFIG=/app/config.drive.json` y `OBRA_DRIVE_FOLDER_URL` apunta a Proeri, el primer arranque sin un inventario carga automáticamente las 12 referencias de `docker/drive-proeri.json`. Las fotografías se leen desde Drive al abrirlas. Para otra carpeta de Drive, importa sus referencias con `obra drive-index --manifest RUTA` dentro del contenedor. Para una carpeta local, ejecuta `docker compose exec obra obra inventory`. Para trasladar resultados existentes, consulta [cómo respaldar y restaurar resultados](docs/respaldo.md).

Si todavía no tienes los archivos locales de maquinaria, inicia la visualización temporal con `docker compose -f compose.yaml up -d --build`.

## Detección de maquinaria

Abre [Detección de maquinaria](http://localhost:8000/). La colección muestra directamente los originales, las cajas y la confianza de SiteSense para dragas y vagonetas. **¿Es la misma máquina?** abre las coincidencias por evidencia, color y forma. **Marcar un detalle** permite contrastar una marca visible y confirmar una identidad con evidencia. **Grupos de maquinaria** reúne las fotos asociadas.

Para reproducir el caso revisado, abre el grupo **Misma unidad probable** con `excavadora_037.PNG`, `excavadora_038.PNG` y `excavadora_039.PNG`. Las tres vistas corresponden a una LiuGong de apariencia coincidente. La confirmación de una unidad física requiere evidencia identificable. El navegador usa los resultados guardados y el índice existente. Los pasos para reproducir la inferencia y el índice están en [Detección de vagonetas y dragas](docs/deteccion-maquinaria.md).

## Visualización temporal

Abre [Visualización temporal](http://localhost:8000/#comparar), elige la vista y dos fechas. Mueve el deslizador con el puntero o el teclado. **Calcular mapa de diferencias** usa los originales y mide el cambio visual sobre la zona común. Para reproducir la comprobación de Proeri, selecciona el **16/04/2026 a las 15:58** y el **17/04/2026 a las 12:42**. [Controles de comparación](docs/comparar-fechas.md).

## Estructura y pruebas

| Ruta | Contenido |
| --- | --- |
| `frontend/src/` | Interfaz amarilla y sus dos secciones |
| `obra/` | API, procesamiento, detección, Re-ID y comparación temporal |
| `docker/` y `compose*.yaml` | Configuración del servicio y montajes de datos |
| `tests/` | Pruebas de Python y Chromium |
| `evaluacion/` | Manifiesto versionado de prueba con fotografías reales |
| `data/`, `models/` | Originales, resultados y pesos locales excluidos de Git |

~~~powershell
docker build --target test -t obra-en-el-tiempo:test .
docker build -f tests/browser.Dockerfile -t obra-browser-qa:temporary tests
$servicio = docker compose ps -q obra
$pruebas = (Resolve-Path tests).Path
docker run --rm --network "container:$servicio" --mount "type=bind,source=$pruebas,target=/tests,readonly" obra-browser-qa:temporary node /tests/browser_modules.cjs
~~~

La prueba de Chromium anterior requiere tanto la colección de maquinaria como la muestra real de Proeri. Consulta la [auditoría de integración](docs/reestructuracion.md) para ver los resultados y los archivos retirados.
