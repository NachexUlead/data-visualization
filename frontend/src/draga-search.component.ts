import { Component, EventEmitter, Input, OnDestroy, Output, signal } from '@angular/core';
import { Detection } from './image-panel.component';

interface SimilarPhoto {
  image_id: string;
  path: string;
  similarity: number;
  status: 'similar' | 'probable' | 'confirmed';
  evidence: string | null;
  unit_id: string | null;
}

@Component({
  selector: 'draga-search',
  standalone: true,
  template: `
    <section class="draga-search" aria-label="Búsqueda de dragas">
      <div class="search-actions">
        @for (draga of dragas; track draga.id; let i = $index) {
          <button type="button" (click)="search(draga.id)" [disabled]="loading()">
            Buscar fotos similares @if (dragas.length > 1) { · Draga {{i+1}} }
          </button>
        }
      </div>
      @if (loading()) {<p role="status">Buscando dragas similares…</p>}
      @if (error()) {<p role="alert">{{error()}}</p>}
      @if (results(); as photos) {
        <h3>Fotos similares</h3>
        @if (!photos.length) {<p>No hay otras fotos de dragas en el índice.</p>}
        @else {
          <p>La similitud visual sirve para proponer fotos candidatas. La identidad confirmada requiere evidencia de la unidad.</p>
          <ul class="similar-photos">
            @for (photo of photos; track photo.image_id) {
              <li>
                <button type="button" (click)="openPhoto.emit(photo.image_id)">
                  <img [src]="apiBase+'/images/'+photo.image_id+'/preview'" alt="" loading="lazy">
                  <strong>{{photo.path.split('/').pop()}}</strong>
                  <span>{{labels[photo.status]}}</span>
                  @if (photo.unit_id) {<span>Unidad {{photo.unit_id}}</span>}
                  @if (photo.evidence) {<span>{{photo.evidence}}</span>}
                  <small>Similitud visual {{photo.similarity.toFixed(2)}}</small>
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
  readonly labels = {similar: 'Parecido visual', probable: 'Misma unidad probable', confirmed: 'Misma unidad confirmada'};
  private request?: AbortController;

  async search(detectionId: string) {
    this.searching.emit();
    this.results.set(null);
    this.error.set('');
    this.loading.set(true);
    const request = new AbortController();
    this.request = request;
    try {
      const url = this.apiBase + '/images/' + encodeURIComponent(this.imageId) + '/dragas/' +
        encodeURIComponent(detectionId) + '/similar';
      const response = await fetch(url, {signal: request.signal, cache: 'no-store'});
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || 'No se pudo efectuar la búsqueda.');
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
