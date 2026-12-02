# Respaldar y restaurar los datos

Todo lo que el proyecto aprende vive en el volumen Docker `results`, montado en `/data`: inventario, muestras, revisiones y anotaciones, detecciones guardadas, índice de búsqueda de dragas, configuración de zonas y multicámara, línea de tiempo, trabajando/parada y mapas de calor. Si el volumen se borra (por ejemplo con `docker compose down --volumes`), se pierden las revisiones hechas a mano. `obra backup` y `obra restore` guardan y recuperan esa carpeta.

## Qué entra y qué no

Entra cada archivo de `/data` salvo:

| Queda fuera | Por qué |
|---|---|
| Fotos y videos (`.jpg`, `.png`, `.webp`, `.mp4`…) en cualquier carpeta | Las fotos viven en Drive o en la carpeta de origen. Los PNG de mapas de calor se regeneran con `obra heatmap`. |
| `previews/` | Vistas previas de fotos; el visor las vuelve a crear al abrir cada foto. |
| `ultralytics/` | Configuración interna de Ultralytics. |
| Pesos (`.pt`, `.onnx`, `.safetensors`…) | Están en `models/`, fuera del volumen. |
| `*.tmp`, `*.part`, carpetas `.restaurando-*` y `.antes-de-restaurar-*` | Temporales o copias de una restauración anterior. |
| Enlaces simbólicos | No se siguen. |

El archivo es un `.tar.gz` con los datos bajo `data/` y un `manifest.json` con la fecha, el tamaño y el SHA-256 de cada archivo y un resumen de lo que quedó fuera. Al lado se escribe `NOMBRE.tar.gz.sha256` con el SHA-256 del archivo completo (formato de `sha256sum`). Los resultados son casi todos JSON, así que comprimidos ocupan poco.

Los JSON incluyen referencias de Drive (identificadores de fotos). Trata el respaldo como los datos del volumen: no lo subas a Git ni lo compartas públicamente.

## Respaldar (en la PC, PowerShell)

El servicio puede seguir corriendo: cada archivo se lee de una vez y la aplicación siempre escribe con reemplazo atómico. Primero mira cuánto ocuparía, sin escribir nada:

```powershell
cd C:\Users\Justin\Desktop\data-visualization
mkdir C:\Users\Justin\Desktop\obra-respaldos -Force
docker compose run --rm --no-deps -v C:\Users\Justin\Desktop\obra-respaldos:/respaldos obra obra backup --output /respaldos --dry-run
```

Muestra cuántos archivos y megabytes entran, qué se deja fuera y el espacio libre en el disco de destino. Si está bien, el mismo comando sin `--dry-run`:

```powershell
docker compose run --rm --no-deps -v C:\Users\Justin\Desktop\obra-respaldos:/respaldos obra obra backup --output /respaldos
```

Queda `obra-respaldo-AAAAMMDD-HHMMSS.tar.gz` y su `.sha256` en `C:\Users\Justin\Desktop\obra-respaldos`. Usa los mismos `-f compose.*.yaml` que uses para levantar el servicio; `run --rm` crea un contenedor de paso que se borra al terminar y no publica el puerto 8000, así que no choca con el servicio.

Protecciones para el disco:

- Se niega si después de escribir quedaría menos de 1 GB libre (`--reserve-gb` para cambiarlo).
- Si los datos sin comprimir pasan de 2 GB, no escribe y pide repetir con `--yes` (`--limit-gb` para cambiar el umbral).
- No sobrescribe un respaldo existente ni acepta guardarlo dentro de `/data` (crecería el propio volumen).
- Escribe primero `…tar.gz.part` y lo renombra al final; si algo falla, borra el parcial.

Para liberar espacio, borra respaldos viejos de esa carpeta a mano; el comando nunca borra respaldos.

## Restaurar

Verificar un respaldo sin escribir nada (revisa el `.sha256`, el manifiesto y el SHA-256 de cada archivo):

```powershell
docker compose run --rm --no-deps -v C:\Users\Justin\Desktop\obra-respaldos:/respaldos:ro obra obra restore /respaldos/obra-respaldo-20261128-070000.tar.gz --dry-run
```

Restaurar (mejor con el servicio detenido, para que no lea datos a medias):

```powershell
docker compose stop obra
docker compose run --rm --no-deps -v C:\Users\Justin\Desktop\obra-respaldos:/respaldos:ro obra obra restore /respaldos/obra-respaldo-20261128-070000.tar.gz
docker compose start obra
```

Cómo se comporta:

1. Comprueba que haya espacio y extrae todo a una carpeta temporal `/data/.restaurando-…`, verificando el SHA-256 de cada archivo contra el manifiesto. Si algo no coincide, falta, sobra o trae rutas raras (`..`, rutas absolutas, enlaces), se detiene, borra la carpeta temporal y **no toca nada**.
2. Si en `/data` ya hay archivos con el mismo nombre y contenido distinto, se detiene y lo dice. Con `--replace` los reemplaza y guarda los anteriores en `/data/.antes-de-restaurar-AAAAMMDD-HHMMSS/`; bórrala cuando confirmes que todo está bien (`docker compose run --rm --no-deps obra sh -c "rm -rf /data/.antes-de-restaurar-*"`).
3. Archivos iguales se dejan como están. Archivos de `/data` que no están en el respaldo **no se borran**.

Para un volumen nuevo (otra PC, o después de `down --volumes`) basta el comando de restaurar: el volumen se crea vacío y no hay nada que reemplazar. Las vistas previas se regeneran solas al navegar.

## Fuera de Docker

Con Python instalado, lo mismo sobre la carpeta de `output_dir` de la configuración:

```bash
obra --config config.local.json backup --output ~/obra-respaldos --dry-run
obra --config config.local.json backup --output ~/obra-respaldos
obra --config config.local.json restore ~/obra-respaldos/obra-respaldo-20261128-070000.tar.gz
```

`--data CARPETA` respalda o restaura otra carpeta, por ejemplo `--data /audit` para la carpeta del piloto de maquinaria (aunque esa ya está en la PC como `data/maquinaria-audit` y se puede copiar directamente).

La salida JSON (archivos, bytes, SHA-256, lo reemplazado) va a la salida estándar; los avisos legibles, a la salida de errores.

## Validación

`tests/test_backup.py` (17 pruebas, datos sintéticos): ida y vuelta a una carpeta vacía con contenido idéntico byte a byte; la aplicación muestra el mismo `/api/state` y `/api/activity` después de borrar los resultados y restaurarlos; exclusión de fotos, vistas previas, pesos y temporales; `--dry-run` sin escribir; límites de tamaño y de espacio libre; conflictos con y sin `--replace` y copia aparte; detección de archivo alterado, faltante, manifiesto ausente y `.tar.gz` corrupto; rechazo de rutas `..`, absolutas, fuera de `data/` y enlaces; y el comando `obra` de punta a punta.
