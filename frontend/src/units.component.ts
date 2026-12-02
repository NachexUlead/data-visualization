import { Component, EventEmitter, Input, OnInit, Output, computed, signal } from '@angular/core';

interface Member { image_id: string; detection_id: string; path: string; captured_at: string | null; captured_date: string | null; }
interface ConfirmedUnit { unit_id: string; evidence: string; photos: number; days: string[]; members: Member[]; }
interface Track { id: string; camera: string; start: string | null; end: string | null; photos: number; evidence: string; unit_ids: string[]; cover: Member; first: Member; }
interface Units { dragas: number; confirmed: ConfirmedUnit[]; tracks: Track[]; summary: { units: number; tracks: number; tracked_photos: number }; }

/** Sección «Unidades»: qué máquinas hay y con qué evidencia se sabe que son la misma. */
@Component({
  selector: 'units-view',
  standalone: true,
  template: `
    <section class="panel units" aria-labelledby="units-title">
      <h2 id="units-title">¿Es la misma máquina?</h2>
      <p class="units-lead">El visor responde con tres niveles. Solo el último dice qué unidad es.</p>
      <ol class="levels">
        <li data-level="similar"><strong>Parecido visual</strong><span>Forma y colores se parecen. Puede ser otra máquina igual.</span></li>
        <li data-level="tracked"><strong>Misma máquina · seguida foto a foto</strong><span>La cámara fija la ve sin interrupción en fotos seguidas. Es la misma en ese rato.</span></li>
        <li data-level="confirmed"><strong>Misma unidad confirmada</strong><span>Una persona marcó un detalle (número, calcomanía, golpe) y le puso un identificador.</span></li>
      </ol>
    </section>

    @if (loading()) {<p class="empty" role="status">Cargando unidades…</p>}
    @if (error()) {<p class="notice" role="alert">{{error()}}</p>}
    @if (data(); as d) {
      <div class="units-figures">
        <div><b>{{d.dragas}}</b><span>dragas detectadas</span></div>
        <div><b>{{d.summary.tracks}}</b><span>{{d.summary.tracks === 1 ? 'estancia seguida' : 'estancias seguidas'}} foto a foto</span></div>
        <div><b>{{d.summary.units}}</b><span>{{d.summary.units === 1 ? 'unidad confirmada' : 'unidades confirmadas'}}</span></div>
      </div>

      <section class="panel" aria-labelledby="confirmed-title">
        <h2 id="confirmed-title">Unidades confirmadas</h2>
        @if (!d.confirmed.length) {
          <p class="units-empty">Todavía no hay ninguna. En Fotos, elige una draga, pulsa «¿Es la misma máquina?» y luego «Marcar un detalle» para confirmarla con evidencia.</p>
        } @else {
          <ul class="unit-cards">
            @for (u of d.confirmed; track u.unit_id) {
              <li>
                <button type="button" (click)="openPhoto.emit(u.members[0].image_id)" [attr.aria-label]="'Ver la unidad ' + u.unit_id + ' en Fotos'">
                  <img [src]="crop(u.members[0])" alt="" loading="lazy">
                </button>
                <div>
                  <span class="badge confirmed">Misma unidad confirmada</span>
                  <h3>{{u.unit_id}}</h3>
                  <p>{{u.photos}} {{u.photos === 1 ? 'foto' : 'fotos'}} · {{u.days.length}} {{u.days.length === 1 ? 'día' : 'días'}}@if (u.days.length) {: {{formatDays(u.days)}}}</p>
                  <p class="evidence">{{u.evidence}}</p>
                </div>
              </li>
            }
          </ul>
        }
      </section>

      <section class="panel" aria-labelledby="tracks-title">
        <div class="tracks-head">
          <h2 id="tracks-title">Estancias seguidas foto a foto</h2>
          @if (days().length > 1) {
            <label>Día<select aria-label="Día de las estancias" (change)="day.set(value($event))"><option value="" [selected]="day()===''">Todos</option>@for (x of days(); track x) {<option [value]="x" [selected]="day()===x">{{formatDate(x)}}</option>}</select></label>
          }
        </div>
        @if (!d.tracks.length) {
          <p class="units-empty">No hay estancias. Hacen falta fotos seguidas de una cámara fija (cada pocos minutos) con la detección hecha, como las de una obra creada con «Analizar una carpeta».</p>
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
  value(event: Event) { return (event.target as HTMLSelectElement).value; }
  formatDate(date: string | null) { if (!date) return 'Sin fecha'; const [y, m, d] = date.split('-'); return `${d}/${m}/${y}`; }
  formatDays(days: string[]) { return days.length > 3 ? `${this.formatDate(days[0])} a ${this.formatDate(days[days.length - 1])}` : days.map(d => this.formatDate(d)).join(', '); }
}
