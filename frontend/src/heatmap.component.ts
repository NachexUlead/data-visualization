import { Component, computed, EventEmitter, Input, OnInit, Output, signal } from '@angular/core';

interface ViewOption { id: string; label: string; photos: number; }
export interface Heatmap {
  obra: string; view: string | null; view_label: string | null; views: ViewOption[];
  classes: string[]; available_classes: string[]; detection_available: boolean;
  parameters: { date_from: string | null; date_to: string | null; include_filtered: boolean; filters_configured: boolean; rotation: number; };
  summary: {
    processed_photos: number; photos_with_machines: number; first_day: string | null; last_day: string | null;
    peak_photos: number; peak_percent: number; hotspot: { x: number; y: number } | null;
    by_class: Record<string, { photos: number; boxes: number }>;
  };
  reference: { id: string; path: string; captured_at: string | null; machines: number } | null;
}

const PLURAL: Record<string, string> = { draga: 'dragas', vagoneta: 'vagonetas' };

@Component({
  selector: 'heatmap-view',
  standalone: true,
  template: `
    @if (data(); as h) {
      @if (h.available_classes.length) {
        <section class="heatmap" aria-labelledby="heatmap-title">
          <div class="activity-heading">
            <div>
              <span class="eyebrow">USO DEL TERRENO</span>
              <h2 id="heatmap-title">Mapa de calor de maquinaria</h2>
              <p>Dónde estuvieron las máquinas: cuanto más oscuro el azul, en más fotos había una máquina en ese punto.</p>
            </div>
            <div class="activity-controls">
              <label>Desde<input type="date" aria-label="Desde" [value]="from()" (change)="from.set(value($event)); load()"></label>
              <label>Hasta<input type="date" aria-label="Hasta" [value]="to()" (change)="to.set(value($event)); load()"></label>
              <label>Máquinas
                <select aria-label="Máquinas" [value]="cls()" (change)="cls.set(value($event)); load()">
                  <option value="">Todas</option>
                  @for (name of h.available_classes; track name) {<option [value]="name">{{plural(name)}}</option>}
                </select>
              </label>
              @if (h.views.length > 1) {
                <label>Vista
                  <select aria-label="Vista" [value]="h.view ?? ''" (change)="view.set(value($event)); load()">
                    @for (v of h.views; track v.id) {<option [value]="v.id">{{v.label}} ({{v.photos}})</option>}
                  </select>
                </label>
              }
              @if (h.parameters.filters_configured) {<label class="check"><input type="checkbox" [checked]="includeFiltered()" (change)="includeFiltered.set(checked($event)); load()"> Contar también lo filtrado</label>}
              <a class="button-link" [href]="pngUrl()" [attr.download]="fileName()">Descargar PNG</a>
            </div>
          </div>
          @if (h.summary.processed_photos) {
            <figure class="heatmap-figure">
              <img [src]="pngUrl()" [alt]="altText(h)" (load)="loadingImage.set(false)" (error)="loadingImage.set(false)" [class.loading]="loadingImage()">
              <figcaption>
                {{h.summary.processed_photos}} fotos procesadas, {{h.summary.photos_with_machines}} con {{classText(h)}}.
                @if (h.summary.peak_photos) {
                  El punto más usado tuvo una máquina en {{h.summary.peak_photos}} {{h.summary.peak_photos === 1 ? 'foto' : 'fotos'}} ({{percent(h.summary.peak_percent)}}).
                } @else { No hubo máquinas en este rango. }
                @if (h.reference) {
                  Fondo: <button type="button" class="link" (click)="openPhoto.emit(h.reference.id)">foto del {{stamp(h.reference.captured_at)}}</button>.
                }
              </figcaption>
            </figure>
            <div class="activity-cards">
              @for (name of h.classes; track name) {
                @if (h.summary.by_class[name]; as k) {
                  <div class="activity-card">
                    <strong>{{title(name)}}</strong>
                    <span class="big">{{k.photos}} <small>{{k.photos === 1 ? 'foto' : 'fotos'}}</small></span>
                    <span>{{k.boxes}} {{k.boxes === 1 ? 'detección' : 'detecciones'}} en el mapa</span>
                  </div>
                }
              }
            </div>
          } @else {<p class="activity-empty">No hay fotos procesadas en ese rango para esta vista.</p>}
          <p class="activity-note">Cada foto cuenta una vez por punto, aunque haya varias máquinas encima. Las cajas rodean la máquina, así que el mapa muestra dónde estuvo, no su huella exacta en el suelo.@if (h.parameters.filters_configured && !h.parameters.include_filtered) { No cuenta las detecciones que descarta el filtro de zonas.}</p>
        </section>
      }
    }
    @if (error()) {<p class="notice" role="alert">{{error()}}</p>}
  `,
})
export class HeatmapView implements OnInit {
  @Input({ required: true }) apiBase!: string;
  @Output() openPhoto = new EventEmitter<string>();
  data = signal<Heatmap | null>(null);
  error = signal('');
  from = signal(''); to = signal(''); cls = signal(''); view = signal<string | null>(null);
  includeFiltered = signal(false);
  loadingImage = signal(true);
  private query = computed(() => {
    const params = new URLSearchParams();
    if (this.from()) params.set('date_from', this.from());
    if (this.to()) params.set('date_to', this.to());
    if (this.cls()) params.set('classes', this.cls());
    if (this.view() !== null) params.set('view', this.view()!);
    if (this.includeFiltered()) params.set('include_filtered', 'true');
    return params.toString();
  });
  pngUrl = computed(() => this.apiBase + '/heatmap.png' + (this.query() ? '?' + this.query() : ''));
  fileName = computed(() => ['mapa-calor', this.data()?.view || 'obra', this.from(), this.to()].filter(Boolean).join('-') + '.png');

  ngOnInit() { void this.load(); }
  value(event: Event) { return (event.target as HTMLInputElement).value; }
  checked(event: Event) { return (event.target as HTMLInputElement).checked; }
  plural(name: string) { return PLURAL[name] ?? name; }
  title(name: string) { const p = this.plural(name); return p[0].toUpperCase() + p.slice(1); }
  classText(h: Heatmap) { return h.classes.map(n => this.plural(n)).join(' o ') || 'maquinaria'; }
  percent(value: number) { return value.toFixed(1).replace('.', ',') + ' %'; }
  stamp(at: string | null) {
    if (!at) return 'fecha desconocida';
    const [y, m, d] = at.slice(0, 10).split('-');
    return `${d}/${m}/${y} ${at.slice(11, 16)}`;
  }
  altText(h: Heatmap) {
    return `Mapa de calor de ${this.classText(h)} en ${h.obra}, vista ${h.view_label}: ${h.summary.photos_with_machines} de ${h.summary.processed_photos} fotos con maquinaria.`;
  }

  async load() {
    this.error.set('');
    try {
      const response = await fetch(this.apiBase + '/heatmap' + (this.query() ? '?' + this.query() : ''), { cache: 'no-store' });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(body?.detail || 'No se pudo calcular el mapa de calor.');
      }
      const data: Heatmap = await response.json();
      if (this.view() === null && data.view !== null) this.view.set(data.view);
      this.loadingImage.set(true);
      this.data.set(data);
    } catch (e) {
      this.error.set(e instanceof Error ? e.message : 'No se pudo calcular el mapa de calor.');
    }
  }
}
