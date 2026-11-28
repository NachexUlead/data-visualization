# Comparar dos fechas de la misma vista

Bloque «Comparar dos fechas» del visor, debajo de la tira de capturas. Está en el registro (`/`) y en Maquinaria (`/maquinaria/`). Solo usa `/api/timeline` y las vistas previas que ya existen: no agrega rutas ni toca el detector.

## Cómo se usa

- **Vista.** Solo se comparan fotos de la misma vista. En Maquinaria, la vista es la de `detection_filters` (ver [filtro-detecciones.md](filtro-detecciones.md)). Sin vistas configuradas, cada carpeta de fotos cuenta como una vista. Si todo es una sola vista, el selector no aparece.
- **Primera y segunda foto.** Fecha y hora de cada una. Al cambiar la fecha se elige la foto con la hora del día más parecida, para que la luz sea comparable. Al abrir una vista se proponen la primera y la última fecha, a la misma hora.
- **«Comparar con otra fecha»** (junto a «Girar vista 180°» en el visor) abre el bloque con la foto que se está viendo y la fecha más lejana de su vista.
- **Deslizador.** La foto más antigua queda a la izquierda («Antes») y la más reciente a la derecha («Después»). El corte se arrastra sobre la foto o con la barra «Mover el corte» (también con teclado).
- **Lado a lado.** Las dos fotos con sus detecciones (solo las que pasan el filtro) y el enlace al original. «Mostrar detecciones» las oculta.
- **Girar esta vista 180°.** El giro se guarda por vista y por colección en el navegador (`localStorage`). Así una cámara montada al revés (por ejemplo proeri desde el 21-oct-2025, o las carpetas crudas de Limoncito) queda derecha sin girar las demás. Si una vista nunca se giró aquí, usa el giro actual del visor.
- **Copiar enlace a esta comparación.** Deja en la barra de direcciones un enlace `#comparar=ID1,ID2` que abre la misma pareja. Sirve para mandarla a un compañero que vea el mismo visor.
- Debajo de los selectores se dice cuánto tiempo pasó entre las dos fotos.

## Prueba en Chromium

`tests/browser_compare.cjs` contra `tests/browser_compare_fixture.py` (fotos sintéticas: dos carpetas en el registro y dos vistas en Maquinaria, una montada al revés):

```bash
python tests/browser_compare_fixture.py &
node tests/browser_compare.cjs                      # OBRA_SCREENSHOT_DIR=carpeta guarda capturas
```

Comprueba vistas, pareja inicial, hora más parecida, orden antes/después, deslizador con barra y arrastre, giro por vista que persiste al recargar, cajas en la foto girada, el botón del visor, el enlace compartible, el registro sin detección y que a 390 px no haya desplazamiento horizontal.
