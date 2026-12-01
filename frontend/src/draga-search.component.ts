import { Component, EventEmitter, Input, OnDestroy, Output, signal } from '@angular/core';
import { Detection } from './image-panel.component';
import { DragaDetail } from './draga-detail.component';

interface PaletteColor { name: string; hex: string; share: number; }

interface ColorMatch { score: number; verdict: 'same' | 'close' | 'different'; palette: PaletteColor[] | null; }

interface SimilarPhoto {
  image_id: string;
  detection_id?: string;
  path: string;
  similarity: number | null;
  score: number;
  color: ColorMatch | null;
  status: 'similar' | 'probable' | 'tracked' | 'confirmed';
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
    <section class="draga-search" aria-label="Búsqueda de dragas">
      <div class="search-order" role="group" aria-label="Ordenar las fotos similares">
        <span>Ordenar por</span>
        @for (option of orders; track option.id) {
          <button type="button" [attr.aria-pressed]="order() === option.id" (click)="setOrder(option.id)"
                  [disabled]="loading()">{{option.label}}</button>
        }
      </div>
      <div class="search-actions">
        @for (draga of dragas; track draga.id; let i = $index) {
          <button type="button" (click)="search(draga.id)" [disabled]="loading()">
            Buscar fotos similares @if (dragas.length > 1) { · Draga {{i+1}} }
          </button>
          <button type="button" [attr.aria-pressed]="marking() === draga.id" (click)="toggleMarking(draga.id)">
            Marcar un detalle @if (dragas.length > 1) { · Draga {{i+1}} }
          </button>
        }
      </div>
      @if (marking(); as detectionId) {
        <draga-detail [apiBase]="apiBase" [imageId]="imageId" [detectionId]="detectionId"
          (openPhoto)="openPhoto.emit($event)" (confirmed)="search(detectionId)"/>
      }
      @if (loading()) {<p role="status">Buscando dragas similares…</p>}
      @if (error()) {<p role="alert">{{error()}}</p>}
      @if (results(); as photos) {
        <h3>Fotos similares</h3>
        @if (queryPalette(); as palette) {
          <div class="color-profile">
            <span>Colores de esta draga</span>
            <span class="palette-strip" aria-hidden="true">
              @for (c of palette; track c.name) {<i [style.background]="c.hex" [style.flex-grow]="c.share"></i>}
            </span>
            <small>{{describe(palette)}}</small>
          </div>
        }
        @if (!photos.length) {<p>No hay otras fotos de dragas en el índice.</p>}
        @else {
          <p>El color y la forma proponen fotos candidatas. Colores que coinciden hacen probable que sea la misma draga, pero dos máquinas iguales pintadas igual también coinciden: la identidad confirmada requiere evidencia de la unidad.</p>
          <ul class="similar-photos">
            @for (photo of photos; track photo.image_id) {
              <li>
                <button type="button" (click)="openPhoto.emit(photo.image_id)">
                  <img [src]="thumb(photo)" alt="" loading="lazy">
                  <strong>{{photo.path.split('/').pop()}}</strong>
                  <span>{{labels[photo.status]}}</span>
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
  readonly labels = {similar: 'Parecido visual', probable: 'Misma unidad probable', tracked: 'Misma unidad · seguida foto a foto', confirmed: 'Misma unidad confirmada'};
  readonly verdicts = {same: 'Colores coinciden', close: 'Colores parecidos', different: 'Colores distintos'};
  readonly orders: {id: Order, label: string}[] = [
    {id: 'mixto', label: 'Color y forma'}, {id: 'color', label: 'Solo color'}, {id: 'forma', label: 'Solo forma'}];
  private request?: AbortController;
  private lastDetection = '';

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
