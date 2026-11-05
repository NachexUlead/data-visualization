# Configuración y revisión de secretos — 4 de noviembre de 2026

Se revisaron los archivos de código y documentación, el contenido preparado para el primer commit y las exclusiones de Git/Docker. El repositorio aún no tenía commits, por lo que no existe un historial anterior que auditar. No se buscaron ni se mostraron valores de credenciales de otros proyectos o cuentas.

## Hallazgos corregidos

- `docker/config.drive.json` contenía el identificador real de la carpeta y estaba preparado para commit. Se sustituyó por `null`; la referencia existente se migró a `OBRA_DRIVE_FOLDER_URL` dentro del `.env` ignorado. También se actualizó el contenido del índice de Git para retirar el identificador anterior.
- La documentación histórica incluía dos identificadores reales de fotografías de Drive. Se retiraron; las referencias detalladas permanecen en el volumen de resultados, fuera de Git.
- `.gitignore` excluía solo `.env`. Se ampliaron las exclusiones a variantes de entorno, archivos de credenciales, directorios de claves/configuración sensible, certificados privados, bases de datos y registros.
- `data/inventory.json` era una excepción versionada. Aunque solo contenía un estado pendiente, podía reemplazarse por rutas y referencias reales al ejecutar el inventario. Se retiró únicamente del índice, sin borrarlo del disco; `data/.gitkeep` es el único archivo versionado de esa carpeta.
- `.dockerignore` ya utilizaba una lista explícita de código permitido y se conservó: los archivos de entorno, credenciales, fotografías, pesos, catálogos y resultados no forman parte del contexto de construcción.

## Configuración de ejecución

`.env.example` contiene nombres y valores vacíos. El enlace se configura solo en `.env` mediante `OBRA_DRIVE_FOLDER_URL`; Compose lo pasa explícitamente al servicio. La imagen incluye `drive_folder_id: null`. No se usan argumentos de construcción ni variables Angular para el enlace.

Python acepta enlaces HTTPS de carpetas en `drive.google.com`, extrae únicamente el identificador y descarta consulta/fragmento. Rechaza otros dominios, credenciales en la URL, puertos explícitos y enlaces a archivos. Los errores no repiten el valor recibido. Las configuraciones externas de análisis mantienen compatibilidad con `drive_folder_id`; las configuraciones versionadas no contienen identificadores reales.

Los metadatos de resultados todavía incluyen referencias de Drive porque son necesarios para abrir las fotografías. Esos JSON permanecen en el volumen Docker o en directorios ignorados; no deben adjuntarse a un commit. El visor ofrece el enlace de origen en ejecución. Mover la configuración a `.env` evita incluirla en el código, pero no pretende ocultarla a quienes operan el contenedor o tienen acceso a la aplicación.

## Repetir la comprobación

```bash
bash scripts/check-secrets.sh
```

Se necesita Git, Bash, tar y Docker. El script utiliza Gitleaks `v8.24.2`; crea copias temporales del índice y del código no ignorado, las monta en modo de solo lectura y ejecuta el escáner sin red, con capacidades deshabilitadas y secretos redactados. Limpia las copias al finalizar. No monta `.env` ni directorios de credenciales. La descarga inicial de la imagen del escáner requiere red; el escaneo del código se ejecuta sin red.

La configuración `.gitleaks.toml` conserva las reglas predeterminadas y añade reglas para enlaces e identificadores reales de Drive. No se excluyeron globalmente los tests ni la documentación. Los identificadores de los tests son referencias ficticias breves y no acceden a Drive.

Resultado del escaneo del índice y del código: **cero hallazgos**. La búsqueda adicional por patrones no encontró claves privadas, tokens habituales de proveedores ni URLs con credenciales reales. Esto describe la comprobación ejecutada, no garantiza detectar cualquier secreto posible. No equivale a una auditoría de vulnerabilidades de toda la aplicación.

Pruebas de software: **67 aprobadas en Docker**, incluidas variables de entorno, precedencia, configuración ausente, validación de dominios y errores sin valores privados. Las pruebas de orientación/detección existentes también siguen aprobadas.

No se hizo commit, push ni publicación. No se cambió el acceso de la carpeta de Drive ni se alteraron las fotografías.

Referencias de la configuración: [interpolación de variables de Compose](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/) y [modos de escaneo y redacción de Gitleaks](https://github.com/gitleaks/gitleaks#usage).
