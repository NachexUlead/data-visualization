import { Component, computed, EventEmitter, Input, OnInit, Output, signal } from '@angular/core';

type Counts = Record<string, number>;
type WorkStateName = 'trabajando' | 'parada' | 'sin_dato';
interface Work { hours: Record<WorkStateName, number>; photos: Record<WorkStateName, number>; }
interface ClassDay {
  photos: number; detections: number; max_simultaneous: number;
  first_seen: string | null; last_seen: string | null; approx_hours: number; first_photo_id: string | null;
  work?: Work | null;
}
interface ActivityDay {
  date: string; photos: number; processed: number; timed_photos: number;
  hours: (Counts | null)[]; by_class: Record<string, ClassDay>;
  hour_states?: (Record<string, WorkStateName> | null)[];
}
interface ClassSummary {
  days: number; photos: number; approx_hours: number; max_simultaneous: number;
  first_day: string | null; last_day: string | null; work?: Work | null;
}
export interface Activity {
  classes: string[]; detection_available: boolean; sample_error: string | null;
  parameters: { include_filtered?: boolean; min_score: number | null; model_confidence: number | null; gap_minutes: number; weights_name: string | null; capture_timezone: string | null; };
  summary: { days_with_photos: number; days_processed: number; undated_photos: number; unprocessed_photos: number; by_class: Record<string, ClassSummary>; };
  days: ActivityDay[];
  filters?: { configured: boolean; error: string | null; removed: Record<string, Record<string, number>>; };
  work_state?: { available: boolean; classes: string[]; note: string | null; generated_at: string | null; change_threshold: number | null; };
}

const LABELS: Record<string, [string, string]> = { draga: ['draga', 'dragas'], vagoneta: ['vagoneta', 'vagonetas'] };

@Component({
  selector: 'activity-timeline',
  standalone: true,
  template: `
    @if (activity(); as a) {
      @if (a.classes.length) {
        <section class="activity" aria-labelledby="activity-title">
          <div class="activity-heading">
            <div>
              <span class="eyebrow">ACTIVIDAD POR DÍA</span>
              <h2 id="activity-title">Línea de tiempo de maquinaria</h2>
              <p>Qué días aparece maquinaria en las fotos, a qué horas y cuántas máquinas se ven a la vez.</p>
            </div>
            <div class="activity-controls">
              <label>Confianza mínima
                <select aria-label="Confianza mínima" [value]="score()" (change)="changeScore(value($event))">
                  <option value="">Del modelo · {{decimal(a.parameters.model_confidence)}}</option>
                  <option value="0.5">0,50</option>
                  <option value="0.7">0,70</option>
                </select>
              </label>
              @if (a.filters?.configured) {<label class="check"><input type="checkbox" [checked]="includeFiltered()" (change)="changeIncludeFiltered(checked($event))"> Incluir lo filtrado</label>}
              <a class="button-link" [href]="csvUrl()" download>Descargar CSV</a>
              <a class="button-link" [href]="weeklyUrl()" target="_blank" rel="noopener">Informe semanal</a>
            </div>
          </div>
          @if (a.filters?.configured && removedText(a)) {
            <p class="activity-filter-note">{{includeFiltered() ? 'Incluye' : 'Sin'}} las detecciones filtradas: {{removedText(a)}}.</p>
          }
          <div class="activity-cards">
            @for (name of a.classes; track name) {
              @if (a.summary.by_class[name]; as s) {
                <div class="activity-card" [attr.data-class]="name">
                  <span class="swatch" aria-hidden="true"></span>
                  <strong>{{title(name)}}</strong>
                  <span class="big">{{s.days}} <small>{{s.days === 1 ? 'día' : 'días'}}</small></span>
                  <span>{{s.photos}} {{s.photos === 1 ? 'foto' : 'fotos'}} · ~{{hours(s.approx_hours)}} de actividad</span>
                  <span>Hasta {{s.max_simultaneous}} a la vez</span>
                  @if (s.first_day) {<span>{{formatDate(s.first_day)}} – {{formatDate(s.last_day)}}</span>}
                  @if (s.work; as w) {<span class="work-line">Trabajando ~{{hours(w.hours.trabajando)}} · parada ~{{hours(w.hours.parada)}}@if (w.hours.sin_dato) { · sin dato ~{{hours(w.hours.sin_dato)}} }</span>}
                </div>
              }
            }
            <div class="activity-card">
              <strong>Fotos revisadas</strong>
              <span class="big">{{a.summary.days_processed}} <small>de {{a.summary.days_with_photos}} días</small></span>
              @if (a.summary.unprocessed_photos) {<span>{{a.summary.unprocessed_photos}} fotos sin procesar</span>}
              @if (a.summary.undated_photos) {<span>{{a.summary.undated_photos}} fotos sin fecha (fuera de la línea)</span>}
            </div>
          </div>
          @if (a.work_state && !a.work_state.available && a.work_state.note) {
            <p class="activity-filter-note">Trabajando o parada · {{a.work_state.note}}</p>
          }
          @if (a.days.length) {
            <div class="activity-filters">
              <label class="check"><input type="checkbox" [checked]="onlyActive()" (change)="onlyActive.set(checked($event))"> Solo días con maquinaria</label>
              <span class="legend">
                @for (name of a.classes; track name) {<span [attr.data-class]="name"><i aria-hidden="true"></i>{{title(name)}}</span>}
                @if (a.work_state?.available) {
                  <span data-class="draga" data-state="parada"><i aria-hidden="true"></i>Draga parada</span>
                  <span data-class="draga" data-state="sin_dato"><i aria-hidden="true"></i>Draga sin dato</span>
                }
                <span data-class="none"><i aria-hidden="true"></i>Foto sin maquinaria</span>
                <span data-class="empty"><i aria-hidden="true"></i>Sin foto</span>
              </span>
            </div>
            <div class="activity-table" role="table" aria-label="Actividad de maquinaria por día" [style.--class-cols]="a.classes.length">
              <div class="activity-row head" role="row">
                <span role="columnheader">Fecha</span>
                <span role="columnheader" class="hour-scale" aria-label="Horas del día">@for (h of hourMarks; track h) {<span [style.grid-column]="h + 1">{{h}}h</span>}</span>
                @for (name of a.classes; track name) {<span role="columnheader">{{title(name)}}</span>}
              </div>
              @for (day of visibleDays(); track day.date) {
                <div class="activity-row" role="row">
                  <span role="cell"><button type="button" class="day-button" (click)="openDay.emit(day.date)" [attr.aria-label]="'Ver fotos del ' + formatDate(day.date)">{{formatDate(day.date)}}</button>
                    <small>{{day.processed}}/{{day.photos}} fotos</small></span>
                  <span role="cell" class="hours" [attr.aria-label]="hoursLabel(day)">
                    @for (slot of day.hours; track $index; let hour = $index) {
                      <span class="hour" [class.no-photo]="!slot" [attr.title]="slotTitle($index, slot, day)">
                        @for (name of a.classes; track name) {<i [attr.data-class]="name" [attr.data-state]="stateAt(day, hour, name)" [class.on]="!!slot && slot[name] > 0"></i>}
                      </span>
                    }
                  </span>
                  @for (name of a.classes; track name) {
                    @if (day.by_class[name]; as k) {
                      <span role="cell" class="class-cell">
                        @if (k.photos) {
                          <button type="button" class="link" (click)="openPhoto.emit(k.first_photo_id!)" [attr.aria-label]="'Abrir la primera foto con ' + label(name, 1) + ' del ' + formatDate(day.date)">
                            {{k.first_seen === k.last_seen ? k.first_seen : k.first_seen + '–' + k.last_seen}}</button>
                          <small>{{k.photos}} {{k.photos === 1 ? 'foto' : 'fotos'}} · ~{{hours(k.approx_hours)}}@if (k.max_simultaneous > 1) { · {{k.max_simultaneous}} a la vez }</small>
                          @if (k.work; as w) {<small class="work-line">Trabaja ~{{hours(w.hours.trabajando)}} · parada ~{{hours(w.hours.parada)}}</small>}
                        } @else {<small>{{day.processed ? '—' : 'Sin procesar'}}</small>}
                      </span>
                    }
                  }
                </div>
              } @empty {<p class="activity-empty">Ningún día tiene maquinaria con esta confianza.</p>}
            </div>
          }
          <p class="activity-note">Las horas son aproximadas: cada foto con maquinaria cuenta la mitad del tiempo hasta la foto anterior y la siguiente, contando como máximo {{a.parameters.gap_minutes}} minutos entre dos fotos. «A la vez» es el máximo de máquinas en una misma foto; no identifica cuál máquina es cuál. Horario de {{a.parameters.capture_timezone || 'la cámara'}}.@if (a.work_state?.available) { Trabajando o parada se estima comparando la zona de la draga con las fotos vecinas de la misma cámara: es aproximado. Los vehículos detectados y la calzada fuera de la zona de obra no cuentan; un carro que ningún detector marca todavía puede hacer que una draga quieta cuente como trabajando. }</p>
        </section>
      }
    }
    @if (error()) {<p class="notice" role="alert">{{error()}}</p>}
  `,
})
export class ActivityTimeline implements OnInit {
  @Input({ required: true }) apiBase = '/api';
  @Output() openDay = new EventEmitter<string>();
  @Output() openPhoto = new EventEmitter<string>();
  readonly hourMarks = [0, 6, 12, 18];
  activity = signal<Activity | null>(null);
  error = signal('');
  score = signal('');
  onlyActive = signal(true);
  visibleDays = computed(() => {
    const a = this.activity();
    if (!a) return [];
    return this.onlyActive() ? a.days.filter(d => a.classes.some(n => d.by_class[n]?.photos)) : a.days;
  });
  includeFiltered = signal(false);
  private query = computed(() => {
    const params = new URLSearchParams();
    if (this.score()) params.set('min_score', this.score());
    if (this.includeFiltered()) params.set('include_filtered', 'true');
    const text = params.toString();
    return text ? '?' + text : '';
  });
  csvUrl = computed(() => this.apiBase + '/activity.csv' + this.query());
  weeklyUrl = computed(() => this.apiBase + '/weekly-report.html' + (this.includeFiltered() ? '?include_filtered=true' : ''));

  ngOnInit() { void this.load(); }
  value(event: Event) { return (event.target as HTMLSelectElement).value; }
  checked(event: Event) { return (event.target as HTMLInputElement).checked; }
  changeScore(value: string) { this.score.set(value); void this.load(); }
  changeIncludeFiltered(value: boolean) { this.includeFiltered.set(value); void this.load(); }
  removedText(a: Activity) {
    const reasons: Record<string, string> = { outside_zone: 'fuera de zona', passing_vehicle: 'vehículo de paso', backhoe_doubt: 'dudosa: retroexcavadora', low_confidence: 'confianza baja', duplicate: 'caja repetida', static: 'objeto fijo', isolated: 'foto aislada' };
    return a.classes.flatMap(name => Object.entries(a.filters?.removed[name] || {})
      .map(([status, n]) => `${n} ${this.label(name, n)} (${reasons[status] || status})`)).join(', ');
  }
  async load() {
    this.error.set('');
    try {
      const response = await fetch(this.apiBase + '/activity' + this.query(), { cache: 'no-store' });
      if (!response.ok) throw new Error();
      this.activity.set(await response.json());
    } catch { this.error.set('No se pudo calcular la actividad de maquinaria.'); }
  }
  label(name: string, count: number) { return LABELS[name]?.[count === 1 ? 0 : 1] ?? name; }
  title(name: string) { const text = this.label(name, 2); return text.charAt(0).toUpperCase() + text.slice(1); }
  decimal(value: number | null) { return value === null ? 'sin dato' : value.toFixed(2).replace('.', ','); }
  hours(value: number) {
    if (value < 1) return Math.round(value * 60) + ' min';
    return value.toFixed(1).replace('.', ',') + ' h';
  }
  formatDate(date: string | null) { if (!date) return ''; const [y, m, d] = date.split('-'); return `${d}/${m}/${y}`; }
  stateAt(day: ActivityDay, hour: number, name: string) { return day.hour_states?.[hour]?.[name] ?? null; }
  slotTitle(hour: number, slot: Counts | null, day?: ActivityDay) {
    const range = `${String(hour).padStart(2, '0')}:00`;
    if (!slot) return `${range} · sin fotos`;
    const states: Record<string, string> = { trabajando: 'trabajando', parada: 'parada', sin_dato: 'sin dato' };
    const parts = (this.activity()?.classes || []).filter(n => slot[n]).map(n => {
      const state = day ? this.stateAt(day, hour, n) : null;
      return `${slot[n]} ${this.label(n, slot[n])}` + (state ? ` (${states[state]})` : '');
    });
    return `${range} · ${parts.join(', ') || 'sin maquinaria'}`;
  }
  hoursLabel(day: ActivityDay) {
    const active = day.hours.map((s, h) => s && Object.values(s).some(v => v > 0) ? h : -1).filter(h => h >= 0);
    return active.length ? 'Maquinaria a las ' + active.map(h => h + ' h').join(', ') : 'Sin maquinaria en las fotos';
  }
}
