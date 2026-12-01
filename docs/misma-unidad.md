# ¿Es la misma máquina?

El buscador de Maquinaria responde con tres niveles. Cada nivel dice en qué se apoya:

| Nivel | En qué se apoya | Lo decide |
|---|---|---|
| **Misma unidad confirmada** | Un detalle propio de la unidad (número, placa, calcomanía, golpe) marcado y revisado por una persona, con identificador de unidad | La persona |
| **Misma unidad · seguida foto a foto** | La draga aparece en fotos seguidas de la misma cámara, casi en el mismo lugar, sin hueco largo | El sistema (`unit-tracks.json`) |
| **Misma unidad probable** | Grupo revisado con evidencia, sin identificador | La persona |
| **Parecido visual** | Color (firma de color) y forma (DINOv2) | Sugerencia |

## Seguimiento foto a foto (`obra/unit_tracks.py`)

En una cámara fija con fotos cada pocos minutos (proeri: cada 5 min), una draga que sigue en el mismo sitio en la foto siguiente es la misma máquina. Las fotos seguidas se encadenan en **estancias** (de qué hora a qué hora, en cuántas fotos). Reglas:

- Misma cámara y mismo día, con un hueco máximo de 2,5 veces el ritmo de la cámara (entre 10 y 180 min) o `unit_tracks.max_gap_minutes`.
- Las cajas se solapan (IoU ≥ 0,3) o el centro se movió poco (≤ 0,5 del tamaño de la caja), con tamaño parecido. Si hay firma de color, el paso no puede tener «colores distintos».
- Si dos dragas pueden ser la continuación de la misma caja, el paso es ambiguo y no se une: se corta la estancia antes que mezclar dos máquinas.
- Se tolera una foto sin detección en medio (`skip`).
- No une días distintos. Entre días, la misma unidad queda como «probable» o se confirma con un detalle.

Se calcula solo al buscar, o con `obra --config CONFIG unit-tracks`. Solo sirve si la corrida de detección incluye las fotos seguidas (por ejemplo, una obra completa analizada desde «Nueva obra»), no una muestra de 5 fotos por día.

## Detalle marcado (`obra/unit_detail.py`)

1. En el visor, «Marcar un detalle» muestra el recorte de la draga (derecho, aunque la cámara esté invertida). Se arrastra sobre algo que solo tenga esa máquina y se escribe qué es.
2. «Buscar este detalle» lo busca en todas las otras dragas: correlación normalizada por canal (luz y dos ejes de color), a 9 escalas, y comparación del color medio. Cada candidata sale como «Detalle encontrado» (≥ 0,62), «Parecido, revisa» (0,48–0,62) o «No aparece», con el lugar marcado sobre su recorte.
3. La persona marca las que de verdad son la misma unidad, escribe el identificador y pulsa «Confirmar misma unidad». Se guarda en `reid-review.json` como grupo `confirmed`, con la evidencia escrita. Desde ahí el buscador muestra «Misma unidad confirmada».

Prueba con el piloto: se marcó la calcomanía blanca y roja de la pluma en `excavadora_038`. La 039 salió primera como «Detalle encontrado» (0,70), en el lugar correcto. La Deere 036, que con la versión solo en gris también daba «encontrado» por una raya roja, bajó al usar los canales de color. La 037 (vista desde atrás, la pluma casi no se ve) quedó como «Parecido, revisa» en otro lugar, como corresponde. Desde la 037, la calcomanía del contrapeso encontró la de la 039 en el lugar correcto, como «Parecido, revisa».

Límites: el detalle tiene que verse desde un ángulo parecido y con suficientes píxeles. Con cámaras lejanas (proeri), un número económico puede medir pocos píxeles; ahí el seguimiento foto a foto es la evidencia principal.

## Por qué no se compara el detalle automáticamente

Se probó comparar trozo a trozo las dos dragas con DINOv2 (emparejamiento mutuo y consistencia espacial). En proeri parecía muy bueno (top-1 0,95), pero el control con **solo el fondo** alrededor de la caja daba casi lo mismo (0,88): reconocía «mismo lugar, misma hora», no la máquina. Sin pares de dos unidades iguales con identidad conocida no se puede demostrar que distinga unidades, así que no se activó.

## Prueba con días completos de proeri

Cuatro días completos de la cámara de proeri (18-nov-2025, 15-dic-2025, 16-mar-2026 y
27-mar-2026; 518 fotos, una cada ~5 min) con el detector SiteSense:

| Día | Fotos | Dragas detectadas | En una estancia |
|---|---|---|---|
| 2025-11-18 | 120 | 38 | 29 |
| 2025-12-15 | 112 | 88 | 74 |
| 2026-03-16 | 146 | 53 | 46 |
| 2026-03-27 | 140 | 94 | 70 |

Resultado: 41 estancias y 219 de 273 detecciones (80 %) seguidas foto a foto. Revisadas a ojo,
ninguna estancia mezcla dos máquinas. Las detecciones falsas de noche quedan sueltas. Cuando la
cámara cambia de zoom o de vista durante el día, la estancia se corta en dos (se prefiere cortar
a unir mal); unir esos tramos queda para la detección de cámara movida.

En el buscador, las fotos se muestran con el recorte de la draga ya orientado, también en
cámaras montadas al revés.
