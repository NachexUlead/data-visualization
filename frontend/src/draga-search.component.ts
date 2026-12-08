import { Component, EventEmitter, Input, OnDestroy, Output, computed, signal } from '@angular/core';
import { Detection } from './image-panel.component';
import { DragaDetail } from './draga-detail.component';

interface PaletteColor { name: string; hex: string; share: number; }

interface ColorMatch { score: number; verdict: 'same' | 'close' | 'different'; palette: PaletteColor[] | null; }

interface SimilarPhoto {
  image_id: string;
  detection_id?: string;
  path: string;
  captured_date?: string | null;
  camera?: string | null;
  confidence?: number;
  similarity: number | null;
  score: number;
  color: ColorMatch | null;
  status: 'similar' | 'probable' | 'tracked' | 'confirmed' | 'different';
  evidence: string | null;
  unit_id: string | null;
  warning: string | null;
}

type Order = 'mixto' | 'color' | 'forma';

@Component({
  selector: 'draga-search',
  standalone: true,
  imports: [DragaDetail],
  template: `
    <section class="draga-search" id="misma-maquina" aria-label="¿Es la misma máquina?">
      <h2 class="same-title">¿Es la misma máquina?</h2>
      <div class="search-actions">
        @for (draga of dragas; track draga.id; let i = $index) {
          <button type="button" class="primary" (click)="search(draga.id)" [disabled]="loading()">
            Buscar fotos · {{draga.class === 'vagoneta' ? 'Vagoneta' : 'Draga'}} @if (dragas.length > 1) { {{i+1}} }
          </button>
          <button type="button" [attr.aria-pressed]="marking() === draga.id" (click)="toggleMarking(draga.id)">
            Marcar un detalle @if (dragas.length > 1) { · {{i+1}} }
          </button>
        }
      </div>
      @if (marking(); as detectionId) {
        <draga-detail [apiBase]="apiBase" [imageId]="imageId" [detectionId]="detectionId"
          (openPhoto)="openPhoto.emit($event)" (confirmed)="search(detectionId)"/>
      }
      @if (loading()) {<p role="status">Buscando máquinas similares…</p>}
      @if (error()) {<p role="alert">{{error()}}</p>}
      @if (verdict(); as v) {
        <div class="verdict" [attr.data-level]="v.level" role="status">
          <span class="verdict-kicker">Respuesta</span>
          <strong class="verdict-title">{{v.title}}</strong>
          <p>{{v.detail}}</p>
          @if (v.evidence) {<p class="verdict-evidence">{{v.evidence}}</p>}
          <ul class="verdict-counts">
            @for (c of v.counts; track c.label) {<li [attr.data-level]="c.level"><b>{{c.n}}</b> {{c.label}}</li>}
          </ul>
          @if (v.level !== 'confirmed' && dragas.length) {
            <button type="button" class="subtle" (click)="toggleMarking(lastDetection || dragas[0].id)">Confirmar con un detalle</button>
          }
        </div>
      }
      @if (results(); as photos) {
        <div class="search-order" role="group" aria-label="Ordenar las fotos similares">
          <span>Ordenar por</span>
          @for (option of orders; track option.id) {
            <button type="button" [attr.aria-pressed]="order() === option.id" (click)="setOrder(option.id)"
                    [disabled]="loading()">{{option.label}}</button>
          }
        </div>
        <h3>Fotos de máquinas parecidas</h3>
        @if (queryPalette(); as palette) {
          <div class="color-profile">
            <span>Colores de esta máquina</span>
            <span class="palette-strip" aria-hidden="true">
              @for (c of palette; track c.name) {<i [style.background]="c.hex" [style.flex-grow]="c.share"></i>}
            </span>
            <small>{{describe(palette)}}</small>
          </div>
        }
        @if (!photos.length) {<p>No hay otras fotos de esta clase en el índice.</p>}
        @else {
          <p>El color y la forma proponen fotos candidatas. Colores que coinciden hacen probable que sea la misma draga, pero dos máquinas iguales pintadas igual también coinciden: la identidad confirmada requiere evidencia de la unidad.</p>
          <ul class="similar-photos">
            @for (photo of photos; track photo.image_id) {
              <li>
                <button type="button" [attr.data-status]="photo.status" (click)="openPhoto.emit(photo.image_id)">
                  <img [src]="thumb(photo)" alt="" loading="lazy">
                  <strong>{{photo.path.split('/').pop()}}</strong>
                  @if (photo.captured_date || photo.camera) {<span>{{photo.captured_date}} @if (photo.camera && photo.camera!=='.') { · {{photo.camera}} }</span>}
                  @if (photo.confidence != null) {<small>Detección {{(photo.confidence*100).toFixed(0)}} %</small>}
                  <span class="status-badge" [attr.data-status]="photo.status">{{labels[photo.status]}}</span>
                  @if (photo.unit_id) {<span>Unidad {{photo.unit_id}}</span>}
                  @if (photo.evidence) {<span>{{photo.evidence}}</span>}
                  @if (photo.color; as color) {
                    <span class="color-verdict" [attr.data-verdict]="color.verdict">{{verdicts[color.verdict]}} · {{color.score.toFixed(2)}}</span>
                    @if (color.palette; as palette) {
                      <span class="palette-strip" [attr.title]="describe(palette)" aria-hidden="true">
                        @for (c of palette; track c.name) {<i [style.background]="c.hex" [style.flex-grow]="c.share"></i>}
                      </span>
                    }
                  }
                  @if (photo.warning) {<span class="color-warning" role="note">{{photo.warning}}</span>}
                  @if (photo.similarity !== null) {<small>Forma (DINOv2) {{photo.similarity.toFixed(2)}}</small>}
                </button>
              </li>
            }
          </ul>
        }
      }
    </section>
  `,
})
export class DragaSearch implements OnDestroy {
  @Input({required: true}) apiBase = '';
  @Input({required: true}) imageId = '';
  @Input({required: true}) dragas: Detection[] = [];
  @Output() searching = new EventEmitter<void>();
  @Output() openPhoto = new EventEmitter<string>();
  readonly loading = signal(false);
  readonly error = signal('');
  readonly results = signal<SimilarPhoto[] | null>(null);
  readonly queryPalette = signal<PaletteColor[] | null>(null);
  readonly order = signal<Order>('mixto');
  readonly labels = {similar: 'Parecido visual', probable: 'Misma unidad probable', tracked: 'Seguimiento compatible', confirmed: 'Misma unidad confirmada', different: 'Identificador de otra unidad'};
  readonly verdicts = {same: 'Colores coinciden', close: 'Colores parecidos', different: 'Colores distintos'};
  readonly orders: {id: Order, label: string}[] = [
    {id: 'mixto', label: 'Color y forma'}, {id: 'color', label: 'Solo color'}, {id: 'forma', label: 'Solo forma'}];
  private request?: AbortController;
  lastDetection = '';

  /** Resumen en una frase de la mejor evidencia entre los resultados. */
  readonly verdict = computed(() => {
    const photos = this.results();
    if (!photos) return null;
    const n = (status: SimilarPhoto['status']) => photos.filter(p => p.status === status).length;
    const otherColor = photos.filter(p => p.status === 'similar' && p.color?.verdict === 'different').length;
    const counts = [
      {level: 'confirmed', label: 'misma unidad confirmada', n: n('confirmed')},
      {level: 'tracked', label: 'seguidas foto a foto', n: n('tracked')},
      {level: 'probable', label: 'misma unidad probable', n: n('probable')},
      {level: 'similar', label: 'solo parecido visual', n: n('similar')},
      {level: 'different', label: 'con otro identificador', n: n('different')},
    ].filter(c => c.n);
    if (otherColor) counts.push({level: 'different', label: 'con colores distintos', n: otherColor});
    const first = (status: SimilarPhoto['status']) => photos.find(p => p.status === status);
    const confirmed = first('confirmed');
    if (confirmed) return {level: 'confirmed', title: `Sí. Es la unidad ${confirmed.unit_id}.`,
      detail: `Aparece en ${n('confirmed')} ${n('confirmed') === 1 ? 'foto más' : 'fotos más'} con la misma unidad confirmada.`, evidence: confirmed.evidence, counts};
    const tracked = first('tracked');
    if (tracked) return {level: 'tracked', title: 'El seguimiento es compatible con la misma máquina.',
      detail: 'La cámara la siguió sin interrupción en fotos seguidas. Para unirla con otros días o saber qué unidad es, confírmala con un detalle.', evidence: tracked.evidence, counts};
    const probable = first('probable');
    if (probable) return {level: 'probable', title: 'Probablemente es la misma.',
      detail: 'Hay un grupo revisado con evidencia, pero sin identificador de unidad.', evidence: probable.evidence, counts};
    if (photos.length) return {level: 'similar', title: 'No se puede afirmar.',
      detail: `Hay ${photos.length} ${photos.length === 1 ? 'máquina parecida' : 'máquinas parecidas'}, pero nada prueba que sea la misma: dos máquinas iguales pintadas igual también se parecen.`, evidence: null, counts};
    return {level: 'none', title: 'No hay otras fotos de esta máquina.', detail: 'El índice no tiene otras máquinas con qué compararla.', evidence: null, counts};
  });

  readonly marking = signal<string | null>(null);

  toggleMarking(detectionId: string) {
    this.marking.set(this.marking() === detectionId ? null : detectionId);
  }

  /** Recorte de la draga ya orientado (cámaras invertidas incluidas); sin detección, la foto entera. */
  thumb(photo: SimilarPhoto) {
    return photo.detection_id === undefined
      ? this.apiBase + '/images/' + photo.image_id + '/preview'
      : this.apiBase + '/images/' + encodeURIComponent(photo.image_id) + '/dragas/' + encodeURIComponent(photo.detection_id) + '/recorte';
  }

  describe(palette: PaletteColor[]) {
    return palette.map(c => `${c.name} ${Math.round(c.share * 100)} %`).join(', ');
  }

  setOrder(order: Order) {
    this.order.set(order);
    if (this.lastDetection) this.search(this.lastDetection);
  }

  async search(detectionId: string) {
    this.lastDetection = detectionId;
    this.queryPalette.set(null);
    this.searching.emit();
    this.results.set(null);
    this.error.set('');
    this.loading.set(true);
    const request = new AbortController();
    this.request = request;
    try {
      const url = this.apiBase + '/images/' + encodeURIComponent(this.imageId) + '/dragas/' +
        encodeURIComponent(detectionId) + '/similar?orden=' + this.order();
      const response = await fetch(url, {signal: request.signal, cache: 'no-store'});
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || 'No se pudo efectuar la búsqueda.');
      this.queryPalette.set(result.query_palette ?? null);
      this.results.set(result.matches);
    } catch (error) {
      if (!request.signal.aborted) {
        this.error.set(error instanceof Error ? error.message : 'No se pudo efectuar la búsqueda.');
      }
    } finally {
      if (!request.signal.aborted) this.loading.set(false);
    }
  }

  ngOnDestroy() { this.request?.abort(); }
}
