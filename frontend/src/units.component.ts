import { Component, EventEmitter, Input, OnInit, Output, computed, signal } from '@angular/core';

interface Member { image_id: string; detection_id: string; path: string; captured_at: string | null; captured_date: string | null; camera: string | null; confidence?: number; }
interface ConfirmedUnit { unit_id: string | null; class: string; evidence: string; photos: number; days: string[]; members: Member[]; }
interface Track { id: string; camera: string; start: string | null; end: string | null; photos: number; evidence: string; unit_ids: string[]; cover: Member; first: Member; }
interface Units { dragas: number; confirmed: ConfirmedUnit[]; probable: ConfirmedUnit[]; tracks: Track[]; summary: { units: number; tracks: number; tracked_photos: number }; }

/** Sección «Unidades»: qué máquinas hay y con qué evidencia se sabe que son la misma. */
@Component({
  selector: 'units-view',
  standalone: true,
  template: `
    @if (loading()) {<p role="status">Cargando grupos de maquinaria…</p>}
    @if (error()) {<p role="alert">{{error()}}</p>}
    @if (data(); as d) {
      <section class="panel" aria-labelledby="confirmed-title">
        <h2 id="confirmed-title">Grupos de maquinaria</h2>
        @if (!d.confirmed.length && !d.probable.length) {<p>Todavía no hay grupos revisados en esta colección.</p>}
        @for (u of d.confirmed.concat(d.probable); track $index) {
          <article class="machine-group">
            <h3>{{u.unit_id || (u.class === 'draga' ? 'Draga' : 'Vagoneta')}} · {{u.photos}} fotos</h3>
            <span class="badge" [class.confirmed]="u.unit_id">{{u.unit_id ? 'Misma unidad confirmada' : 'Misma unidad probable'}}</span>
            <p>{{u.evidence}}</p>
            <ul class="similar-photos">
              @for (photo of u.members; track photo.image_id + ':' + photo.detection_id) {
                <li><button (click)="openPhoto.emit(photo.image_id)">
                  <img [src]="crop(photo)" alt="" loading="lazy">
                  <strong>{{photo.path.split('/').pop()}}</strong>
                  <span>{{formatDate(photo.captured_date)}}@if (photo.camera && photo.camera!=='.') { · {{photo.camera}}}</span>
                  @if (photo.confidence != null) {<span>Detección {{(photo.confidence*100).toFixed(0)}} %</span>}
                </button></li>
              }
            </ul>
          </article>
        }
      </section>
      <section class="panel" aria-labelledby="tracks-title">
        <div class="tracks-head">
          <h2 id="tracks-title">Estancias seguidas foto a foto</h2>
          @if (days().length > 1) {
            <div class="view-buttons" role="group" aria-label="Día de las estancias">
              <button type="button" (click)="day.set('')" [attr.aria-pressed]="!day()">Todos los días</button>
              @for (date of days(); track date) {
                <button type="button" (click)="day.set(date)" [attr.aria-pressed]="day()===date">{{formatDate(date)}}</button>
              }
            </div>
          }
        </div>
        @if (!d.tracks.length) {
          <p class="units-empty">No hay estancias. El seguimiento requiere detecciones en capturas consecutivas de una cámara fija, separadas por pocos minutos.</p>
        } @else {
          <ul class="track-list">
            @for (t of shown(); track t.id) {
              <li>
                <img [src]="crop(t.cover)" alt="" loading="lazy">
                <div class="track-text">
                  <strong>{{formatDate(t.start?.slice(0,10) ?? null)}} · {{t.start?.slice(11,16)}} a {{t.end?.slice(11,16)}}</strong>
                  <span>{{t.photos}} fotos seguidas · cámara {{t.camera}}</span>
                  @if (t.unit_ids.length) {<span class="badge confirmed">Unidad {{t.unit_ids.join(', ')}}</span>} @else {<span class="badge tracked">Misma máquina en este rato</span>}
                </div>
                <button type="button" class="subtle" (click)="openPhoto.emit(t.first.image_id)">Ver en Fotos</button>
              </li>
            }
          </ul>
          <p class="units-note">Una estancia no se une con otros días: que una draga amanezca en el mismo sitio no prueba que sea la misma. Para eso está «Marcar un detalle».</p>
        }
      </section>
    }
  `,
})
export class UnitsView implements OnInit {
  @Input({required: true}) apiBase = '';
  @Output() openPhoto = new EventEmitter<string>();
  readonly data = signal<Units | null>(null);
  readonly loading = signal(true);
  readonly error = signal('');
  readonly day = signal('');
  readonly days = computed(() => [...new Set((this.data()?.tracks ?? []).map(t => t.start?.slice(0, 10) ?? ''))].filter(Boolean).sort());
  readonly shown = computed(() => (this.data()?.tracks ?? []).filter(t => !this.day() || t.start?.startsWith(this.day())));

  async ngOnInit() {
    try {
      const response = await fetch(this.apiBase + '/unidades', {cache: 'no-store'});
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || 'No se pudieron cargar las unidades.');
      this.data.set(body);
    } catch (error) {
      this.error.set(error instanceof Error ? error.message : 'No se pudieron cargar las unidades.');
    } finally {
      this.loading.set(false);
    }
  }

  crop(m: Member) {
    return this.apiBase + '/images/' + encodeURIComponent(m.image_id) + '/dragas/' + encodeURIComponent(m.detection_id) + '/recorte';
  }
  formatDate(date: string | null) { if (!date) return 'Sin fecha'; const [y, m, d] = date.split('-'); return `${d}/${m}/${y}`; }
}
