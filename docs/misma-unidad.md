# ¿Es la misma máquina?

El buscador de Detección de maquinaria presenta cuatro niveles. Cada nivel dice en qué se apoya:

| Nivel | En qué se apoya | Lo decide |
|---|---|---|
| **Misma unidad confirmada** | Un detalle propio de la unidad (número, placa, calcomanía, golpe) marcado y revisado por una persona, con identificador de unidad | La persona |
| **Misma unidad · seguida foto a foto** | La draga aparece en fotos seguidas de la misma cámara, casi en el mismo lugar, sin hueco largo | El sistema (`unit-tracks.json`) |
| **Misma unidad probable** | Grupo revisado con evidencia, sin identificador | La persona |
| **Parecido visual** | Color (firma de color) y forma (DINOv2) | Sugerencia |

## Seguimiento foto a foto (`obra/unit_tracks.py`)

En una cámara fija con fotos cada pocos minutos (proeri: cada 5 min), una draga que sigue en el mismo sitio en la foto siguiente es la misma máquina. Las fotos seguidas se encadenan en **estancias** (de qué hora a qué hora, en cuántas fotos). Reglas:

- Misma cámara y mismo día, con un hueco máximo de 2,5 veces el ritmo de la cámara (entre 10 y 60 min) o `unit_tracks.max_gap_minutes`. Con fotos cada 2 h no se sigue nada: dos cajas en el mismo sitio a 2 h pueden ser otra máquina o un objeto fijo confundido.
- Las cajas se solapan (IoU ≥ 0,3) o el centro se movió poco (≤ 0,5 del tamaño de la caja), con tamaño parecido. Si hay firma de color, el paso no puede tener «colores distintos».
- Si dos dragas pueden ser la continuación de la misma caja, el paso es ambiguo y no se une: se corta la estancia antes que mezclar dos máquinas.
- Se tolera una foto sin detección en medio (`skip`).
- **Reaparición:** si el detector no ve la máquina en varias fotos (un camión la tapa) y vuelve a aparecer en el mismo sitio (IoU ≥ 0,6) antes de 30 min, sin colores distintos y sin otra draga en ese sitio mientras tanto, la estancia se une. Tiene que ser la única opción de cada lado y al menos un lado ya debe ser una estancia.
- **Cajas duplicadas:** si el detector pone una caja dentro de otra (≥ 90 %) sobre la misma máquina, la chica se une a la estancia de la grande en vez de volver ambiguo el paso.
- No une días distintos. Entre días, la misma unidad queda como «probable» o se confirma con un detalle.

Se calcula solo al buscar, o con `obra --config CONFIG unit-tracks`. Solo sirve si la corrida de detección incluye las fotos seguidas (por ejemplo, una obra completa procesada con `obra detect`), no una muestra de 5 fotos por día.

## Detalle marcado (`obra/unit_detail.py`)

1. En el visor, «Marcar un detalle» muestra el recorte de la draga (derecho, aunque la cámara esté invertida). Se arrastra sobre algo que solo tenga esa máquina y se escribe qué es.
2. «Buscar este detalle» lo busca en todas las otras dragas: correlación normalizada por canal (luz y dos ejes de color), a 9 escalas, y comparación del color medio. Cada candidata sale como «Detalle encontrado» (≥ 0,62), «Parecido, revisa» (0,48–0,62) o «No aparece», con el lugar marcado sobre su recorte.
3. La persona marca las que de verdad son la misma unidad, escribe el identificador y pulsa «Confirmar misma unidad». Se guarda en `reid-review.json` como grupo `confirmed`, con la evidencia escrita. Desde ahí el buscador muestra «Misma unidad confirmada».

Prueba con el piloto: se marcó la calcomanía blanca y roja de la pluma en `excavadora_038`. La 039 salió primera como «Detalle encontrado» (0,70), en el lugar correcto. La Deere 036, que con la versión solo en gris también daba «encontrado» por una raya roja, bajó al usar los canales de color. La 037 (vista desde atrás, la pluma casi no se ve) quedó como «Parecido, revisa» en otro lugar, como corresponde. Desde la 037, la calcomanía del contrapeso encontró la de la 039 en el lugar correcto, como «Parecido, revisa».

Límites: el detalle tiene que verse desde un ángulo parecido y con suficientes píxeles. Con cámaras lejanas (proeri), un número económico puede medir pocos píxeles; ahí el seguimiento foto a foto es la evidencia principal.

## Por qué no se compara el detalle automáticamente

Se probó comparar trozo a trozo las dos dragas con DINOv2 (emparejamiento mutuo y consistencia espacial). En proeri parecía muy bueno (top-1 0,95), pero el control con **solo el fondo** alrededor de la caja daba casi lo mismo (0,88): reconocía «mismo lugar, misma hora», no la máquina. Sin pares de dos unidades iguales con identidad conocida no se puede demostrar que distinga unidades, así que no se activó.

## Medición con etiquetas a mano (2-dic-2026)

Se marcó a mano, mirando cada recorte y la foto completa, qué máquina es cada detección. Hay tres conjuntos:

| Conjunto | Fotos | Detecciones | Máquinas reales | Falsas |
|---|---|---|---|---|
| proeri, 4 días completos (1 foto cada ~5 min) | 518 | 273 | 259 (7 máquinas-día) | 11 |
| proeri, 164 días (5 fotos por día) | 777 | 106 | 91 (Volvo, CAT, 3 minis, 2 retros) | 9 |
| Limoncito, abr–jul 2026 (3 fotos por día) | 229 | 26 | 19 (manipulador, grúa araña) | 2 |

Entre días, «la misma máquina» es **aparente**: mismo modelo y color y presencia seguida en la obra. No se ve placa ni número. Las retros de diciembre y de marzo no se comparan entre sí porque no se puede saber si son la misma. Se mide con `obra unit-evaluate --reference REF` (estancias y color) y `obra reid-evaluate --reference REF --ranking forma|color|mixto` (búsqueda). Una referencia puede marcar `unit_id: "no-es-maquina"` en las detecciones falsas.

**Seguida foto a foto (proeri, 4 días):**

| | Antes (v1) | Ahora (v2) |
|---|---|---|
| Estancias | 41 | 32 |
| Pares dentro de una estancia que son máquinas distintas | 0 de 932 | **0 de 1 593** |
| Detecciones falsas dentro de una estancia | 0 | 0 |
| Máquinas reales seguidas | 219 de 259 (85 %) | **233 de 259 (90 %)** |
| Estancias por máquina y día | 5,9 | 4,6 |

Las estancias que siguen cortadas se deben a que la máquina se movió de sitio o la cámara cambió de zoom entre dos fotos. No se unen: no hay continuidad que lo pruebe. Con 5 fotos por día (proeri 164 días) no se sigue nada a propósito: con el tope anterior de 180 min, dos detecciones falsas de un objeto fijo quedaban «seguidas».

**Búsqueda entre días** (la mejor candidata de otro día, ¿es la misma máquina?):

| Orden | proeri 164 días: top-1 | top-5 | Limoncito: top-1 |
|---|---|---|---|
| Solo forma | 0,83 | 0,93 | 0,84 |
| Solo color | 0,80 | 0,96 | 0,89 |
| **Color y forma** | **0,90** | 0,96 | **0,89** |
| Al azar | 0,45 | | 0,45 |

Errores de «color y forma» en proeri: CAT confundida con la mini oscura (3), retro de marzo con la CAT (2), mini oscura con la CAT (2), una retro y una Volvo.

**«Colores coinciden»:** con el umbral anterior (0,75), el 31 % de los pares de máquinas distintas del mismo día y el 24 % entre días salían «coinciden». Con el nuevo (0,85) son el 2,4 % y el 1,6 % (proeri 4 días), y el 1,2 % y el 1,1 % entre días en proeri 164 días y Limoncito. A cambio, «coinciden» aparece menos: 22 % de los pares de la misma máquina el mismo día y 9–16 % entre días. Lo normal ahora es «parecidos».

**Qué significa:**

- Dentro de un día con fotos frecuentes, «Misma unidad · seguida foto a foto» no tuvo ningún error en 1 593 pares.
- Entre días, el buscador pone primero la máquina correcta 9 de cada 10 veces cuando las máquinas son de distinto tipo o color. Es una sugerencia, no una confirmación: comparando un par suelto, el parecido de color y forma separa poco (AUC 0,73).
- Dos unidades del mismo modelo y color (dos CAT amarillas) no se pueden separar por apariencia. En estos datos no hay un caso así comprobado. Para afirmarlo hace falta el detalle marcado (número o placa) o la bitácora de la obra.
- En el buscador, las fotos se muestran con el recorte de la draga ya orientado, también en cámaras montadas al revés.
