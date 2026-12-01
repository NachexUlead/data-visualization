# Visor por secciones

El visor deja de ser una sola página larga. Cada colección (Obra principal, Maquinaria o una obra creada desde la página) tiene un menú lateral con estas secciones:

| Sección | Qué contiene | Enlace |
|---|---|---|
| Fotos | Foto grande, detecciones, reproducción, tira de capturas y, en Maquinaria, «Buscar fotos similares» | `#fotos` |
| Análisis | Línea de tiempo de maquinaria (con CSV e informe semanal) y mapa de calor | `#analisis` |
| Comparar | Dos fechas de la misma vista, con deslizador o lado a lado | `#comparar` |
| Video e informe | Video timelapse e informe semanal imprimible | `#exportar` |
| Revisión | Cola de revisión de pre-etiquetas (solo Maquinaria) | `#revision` |

- «Analizar una carpeta» está siempre en el menú y abre `/#obras`, donde se elige la carpeta y se ve el avance del análisis.
- Si una colección todavía no tiene detección, Análisis y Video e informe lo dicen y llevan a «Analizar una carpeta».
- Los enlaces que abren una foto desde otra sección (un día de la línea de tiempo, el fondo del mapa de calor, «Ver en el visor» en Comparar) cambian a Fotos con esa captura.
- «Comparar con otra fecha» en Fotos abre Comparar con la foto en pantalla. Los enlaces `#comparar=a,b` siguen funcionando.
- En pantallas de menos de 860 px el menú se abre con el botón «Menú».

## Archivos

- `frontend/src/main.ts`: esqueleto con menú y secciones; la sección vive en el hash.
- `frontend/src/shell.css`: colores, menú lateral y distribución. Se carga después de `styles.css`, que no cambia.
- `tests/browser_*.cjs`: las pruebas de navegador entran por la sección que prueban.

## Pruebas

Contra sus fixtures sintéticos pasan `browser_activity`, `browser_compare`, `browser_filters`, `browser_heatmap`, `browser_obras`, `browser_review` y `browser_timelapse`. `browser_timeline` con `OBRA_BROWSER_MODE=fixture` falla en el mismo paso antes y después de este cambio (avance a la captura siguiente tras cambiar la fecha), así que es un fallo anterior.
