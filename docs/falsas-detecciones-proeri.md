# Falsas detecciones en proeri (días completos)

Revisión del 1-dic-2026 sobre la obra **Proeri dias completos** (`/obras/proeri-dias-completos/`): 518 fotos de 4 carpetas por día (18-nov-2025, 15-dic-2025, 16-mar-2026 y 27-mar-2026). Se analizaron con SiteSense YOLO26l a confianza 0,25.

Estas métricas son de **detección**. No se mezclan con las de Re-ID (misma draga).

## Qué fotos entraron

El control de calidad dejó fuera 259 fotos: son las de noche (antes de las 05:30 y después de las 18:00). Las 259 que quedan son de día. Las carpetas de noviembre y diciembre no tienen ninguna detección. Todas las detecciones son del 16-mar y el 27-mar.

Las cuatro carpetas son la **misma cámara**, en el mismo sitio. Por eso la zona de obra es la misma para las cuatro.

## Cómo se midió

Se miraron a mano las 228 cajas que dio SiteSense (139 dragas y 89 vagonetas), con su recorte y la foto completa. Cada caja quedó como verdadera o con su tipo de error. Las etiquetas están en `data/maquinaria-audit/fp-proeri/labels.json` (no van a Git) y los scripts `evalr.py` y `labels.py` en la misma carpeta.

«Verdadera» quiere decir una máquina de la obra. Una vagoneta real que pasa por la autopista cuenta como falsa, porque no es maquinaria de la obra.

Límite: se midió precisión (cuántas de las cajas son verdaderas) y si alguna verdadera se pierde con los filtros. Las máquinas que SiteSense no vio nunca no se buscaron.

## Qué eran las falsas

| Tipo | Draga | Vagoneta |
|---|---:|---:|
| Camión, furgón, camión de basura, pickup o carro en la autopista | – | 44 |
| Vagoneta real que pasa por la autopista | – | 10 |
| Segunda caja sobre la misma draga | 7 | – |
| Retroexcavadora tomada como draga | 7 | – |
| Estructura fija (jaula metálica, malla con conos) | 1 | 5 |
| Miniexcavadora marcada también como vagoneta | – | 3 |
| **Total falsas** | **15** | **62** |
| Verdaderas | 124 | 27 |

Las vagonetas falsas son casi todas tráfico. La cámara mira una autopista con la obra en una franja detrás de las barreras amarillas, y no tenía zona de obra dibujada. Las 2 vagonetas que ya quitaba la capa de vehículos de paso eran de esta lista.

## Antes y después

Precisión = verdaderas / cajas que quedan. «Verdaderas perdidas» = máquinas reales que el filtro esconde.

| Filtro | Draga: verdaderas / falsas | Precisión draga | Vagoneta: verdaderas / falsas | Precisión vagoneta | Verdaderas perdidas |
|---|---|---:|---|---:|---:|
| Como estaba (solo vehículos de paso) | 124 / 15 | 89 % | 27 / 60 | 31 % | 0 |
| + zona de obra | 124 / 8 | 94 % | 27 / 12 | 69 % | 0 |
| **+ cajas repetidas (aplicado)** | **124 / 1** | **99 %** | **27 / 11** | **71 %** | **0** |
| + vagoneta con confianza ≥ 0,40 (no aplicado) | 124 / 1 | 99 % | 25 / 6 | 81 % | 2 vagonetas |

Por día, con lo aplicado: el 16-mar la draga pasa de 98 % a 100 % y la vagoneta de 24 % a 57 %. El 27-mar la draga pasa de 84 % a 99 % y la vagoneta de 36 % a 79 %.

**El umbral de 0,40 para vagoneta no se aplicó.** El 16-mar quita la jaula metálica, pero el 27-mar solo quita una vagoneta verdadera y ninguna falsa. Ese número está ajustado a una sola mañana.

**El veto de retroexcavadoras (patch 0018) tampoco ayudó aquí.** Con `obra-real.pt` y umbral 0,5 no vetó ninguna caja. Seis de las siete retroexcavadoras quedan fuera de la zona de obra. La séptima (16-mar 06:32, confianza 0,73) sigue contando.

## Lo que se cambió

1. **Zona de obra** dibujada una vez y copiada a las 4 cámaras (en coordenadas de la foto como se ve, girada 180°): `[[0,0.1],[0.7,0.1],[0.7,0.2],[0.58,0.22],[0.58,0.345],[0,0.345]]`. Deja dentro la franja detrás de las barreras y la máquina lejana del fondo. Deja fuera los carriles de la autopista y la retroexcavadora del lado derecho. Se puede cambiar en `detection_filters.views` de la configuración de la obra.
2. **Regla nueva `duplicate`** («caja repetida»): una sola caja por máquina. Ver [Filtro de detecciones](filtro-detecciones.md).
3. **Regla nueva `low_confidence`**: mínimo de confianza por clase. Existe, pero queda apagada por lo que se ve en la tabla.
4. **Usar la zona en todas las cámaras**: casilla nueva al dibujar la zona, para obras con una carpeta por día.
5. Las obras nuevas traen `duplicates` activo.

Las detecciones guardadas y el detector no cambian: el filtro solo marca cajas. «Ver también lo filtrado» las sigue mostrando punteadas, con el motivo.

Respaldo de la configuración anterior de la obra: `config.json.antes-0025` y `obra.json.antes-0025` en `/data/obras/proeri-dias-completos/`.

## Lo que todavía falla

Quedan 11 vagonetas falsas (y 1 draga falsa) dentro de la zona:

- **Jaula metálica** detrás de las barreras, 4 veces la mañana del 16-mar (confianza 0,27–0,38).
- **Malla con conos** tomada como vagoneta, 1 vez (0,68).
- **Miniexcavadora** marcada como vagoneta, 2 veces (0,49 y 0,68). La tercera ya la quita la regla de cajas repetidas.
- **Camiones de la autopista** cuyo centro cae justo en el borde de la zona, 4 veces.
- **Retroexcavadora** dentro de la zona tomada como draga, 1 vez.

Para estas lo que sirve es **reentrenar con negativos duros**: agregar estas fotos como «sin vagoneta» (la jaula, la malla y la miniexcavadora con su clase correcta). Los filtros por posición o por confianza ya no las separan sin perder verdaderas.
