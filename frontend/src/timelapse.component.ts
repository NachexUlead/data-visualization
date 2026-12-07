import { Component, computed, Input, OnDestroy, OnInit, signal } from '@angular/core';

interface ViewOption { id: string; label: string; photos: number; useful: number; }
interface ExportFile { file: string; bytes: number; }
interface ExportItem {
  stem: string; view_label: string | null; status: string; message: string | null; updated_at: string | null;
  options: { date_from: string | null; date_to: string | null; fps: number; boxes: boolean; work_state: boolean } | null;
  summary: { frames: number; seconds: number; first: string | null; last: string | null } | null;
  files: ExportFile[]; total_bytes: number;
}
interface Job { state: string; stem?: string; frame?: number; frames?: number; message?: string | null; }
export interface TimelapsePlan {
  obra: string; mode: string; view: string | null; view_label: string | null; views: ViewOption[];
  detection_available: boolean; available_classes: string[]; filters_configured: boolean;
  work_state: { requested: boolean; available: boolean; note: string | null };
  summary: {
    photos_in_range: number; frames: number; with_machines: number; first: string | null; last: string | null;
    seconds: number; parts: number; width: number; height: number; estimated_bytes: number; free_bytes: number;
    skipped: Record<string, number>; skipped_labels: Record<string, string>;
  };
  web_max_frames: number; job: Job; exports: ExportItem[];
}

const STATUS: Record<string, string> = {
  completo: 'Listo', en_curso: 'Generando', sin_espacio: 'Detenido por falta de espacio',
  cancelado: 'Cancelado', error: 'Error',
};

@Component({
  selector: 'timelapse-export',
  standalone: true,
  template: `
    @if (data(); as t) {
      <section class="timelapse" aria-labelledby="timelapse-title">
        <div class="activity-heading">
          <div>
            <span class="eyebrow">PARA COMPARTIR</span>
            <h2 id="timelapse-title">Video timelapse</h2>
            <p>Un MP4 corto de una vista con las fotos útiles: deja fuera las de noche, las de periodos no usables y las que el control de calidad marcó.</p>
          </div>
        </div>
        <div class="activity-controls timelapse-controls">
          <label>Desde<input type="date" aria-label="Desde" [value]="from()" (change)="from.set(value($event)); load()"></label>
          <label>Hasta<input type="date" aria-label="Hasta" [value]="to()" (change)="to.set(value($event)); load()"></label>
          @if (t.views.length > 1) {
            <label>Vista
              <select aria-label="Vista" [value]="t.view ?? ''" (change)="view.set(value($event)); load()">
                @for (v of t.views; track v.id) {<option [value]="v.id">{{v.label}} ({{v.useful}} útiles)</option>}
              </select>
            </label>
          }
          <label>Espaciado
            <select aria-label="Espaciado entre fotos" [value]="every()" (change)="every.set(+value($event)); load()">
              <option value="0">Todas las fotos</option><option value="30">Una cada 30 min</option>
              <option value="60">Una por hora</option><option value="180">Una cada 3 h</option>
              <option value="720">Dos por día</option><option value="1440">Una por día</option>
            </select>
          </label>
          <label>Velocidad
            <select aria-label="Velocidad" [value]="fps()" (change)="fps.set(+value($event)); load()">
              <option value="4">Lenta · 4 fotos/s</option><option value="8">Normal · 8 fotos/s</option>
              <option value="12">Rápida · 12 fotos/s</option><option value="24">Muy rápida · 24 fotos/s</option>
            </select>
          </label>
        </div>
        <div class="timelapse-options">
          @if (t.available_classes.length) {
            <label class="check"><input type="checkbox" [checked]="boxes() || workState()" [disabled]="workState()" (change)="boxes.set(checked($event)); load()"> Dibujar cajas de maquinaria</label>
            <label class="check"><input type="checkbox" [checked]="workState()" (change)="workState.set(checked($event)); load()"> Mostrar si la draga trabaja o está parada</label>
            <label class="check"><input type="checkbox" [checked]="onlyMachines()" (change)="onlyMachines.set(checked($event)); load()"> Solo fotos con maquinaria</label>
          }
          <label class="check"><input type="checkbox" [checked]="night()" (change)="night.set(checked($event)); load()"> Incluir fotos de noche</label>
          <label class="check"><input type="checkbox" [checked]="join()" (change)="join.set(checked($event))"> Unir las partes en un solo archivo</label>
        </div>
        @if (t.work_state.requested && !t.work_state.available) {<p class="activity-filter-note">{{t.work_state.note}}</p>}

        <div class="activity-cards">
          <div class="activity-card"><strong>Fotos en el video</strong><span class="big">{{t.summary.frames}} <small>de {{t.summary.photos_in_range}}</small></span><span>{{range(t)}}</span></div>
          <div class="activity-card"><strong>Duración</strong><span class="big">{{duration(t.summary.seconds)}}</span><span>{{t.summary.parts}} {{t.summary.parts === 1 ? 'parte' : 'partes'}} · {{t.summary.width}}×{{t.summary.height}}</span></div>
          <div class="activity-card"><strong>Tamaño estimado</strong><span class="big">{{size(t.summary.estimated_bytes)}}</span><span>Quedan {{size(t.summary.free_bytes)}} libres en disco</span></div>
        </div>
        @if (skippedList(t).length) {
          <p class="activity-note timelapse-skipped">Fuera del video: @for (s of skippedList(t); track s.key; let last = $last) {<span>{{s.count}} {{s.label.toLowerCase()}}{{last ? '.' : ' · '}}</span>}</p>
        }

        @if (running()) {
          <div class="timelapse-progress" role="status" aria-live="polite">
            <progress [value]="job().frame ?? 0" [max]="job().frames ?? 1"></progress>
            <span>Generando: {{job().frame ?? 0}} de {{job().frames}} fotos</span>
            <button type="button" (click)="cancel()">Cancelar</button>
          </div>
        } @else {
          <div class="timelapse-actions">
            <button type="button" class="primary" (click)="start()" [disabled]="t.summary.frames < 2 || t.summary.frames > t.web_max_frames || busy()">Generar video</button>
            @if (t.summary.frames > t.web_max_frames) {<span class="activity-filter-note">Más de {{t.web_max_frames}} fotos: sube el espaciado, acorta el rango o usa <code>obra timelapse</code>.</span>}
            @if (t.summary.frames < 2) {<span class="activity-filter-note">Hacen falta al menos 2 fotos útiles.</span>}
          </div>
        }
        @if (job().state === 'sin_espacio' || job().state === 'error' || job().state === 'cancelado') {<p class="notice" role="alert">{{job().message}}</p>}

        @if (t.exports.length) {
          <h3 class="timelapse-subtitle">Videos generados</h3>
          @if (preview(); as p) {
            <video class="timelapse-video" controls muted playsinline [src]="fileUrl(p.stem, p.file)" aria-label="Vista previa del último video"></video>
          }
          <ul class="timelapse-list">
            @for (item of t.exports; track item.stem) {
              <li>
                <div>
                  <strong>{{item.view_label}}</strong> · {{exportRange(item)}}
                  <small>{{statusText(item.status)}} · {{item.summary?.frames}} fotos · {{duration(item.summary?.seconds ?? 0)}} · {{size(item.total_bytes)}}@if (item.options?.boxes) { · con cajas}@if (item.options?.work_state) { · trabajando/parada}</small>
                </div>
                <div class="timelapse-files">
                  @for (f of item.files; track f.file; let i = $index) {
                    <a class="button-link" [href]="fileUrl(item.stem, f.file)" [attr.download]="f.file">{{item.files.length > 1 ? 'Parte ' + (i + 1) : 'Descargar MP4'}}</a>
                  }
                  <button type="button" class="subtle" (click)="remove(item.stem)" [disabled]="running() && job().stem === item.stem" [attr.aria-label]="'Borrar video de ' + item.view_label">Borrar</button>
                </div>
              </li>
            }
          </ul>
        }
        <p class="activity-note">El video se arma por partes de hasta un minuto y se detiene antes de llenar el disco; si se corta, vuelve a pulsar «Generar video» y retoma donde quedó. Las cajas y el estado trabajando/parada son los mismos de la línea de tiempo.</p>
      </section>
    }
    @if (error()) {<p class="notice" role="alert">{{error()}}</p>}
  `,
})
export class TimelapseExport implements OnInit, OnDestroy {
  @Input({ required: true }) apiBase!: string;
  data = signal<TimelapsePlan | null>(null);
  error = signal('');
  job = signal<Job>({ state: 'libre' });
  busy = signal(false);
  from = signal(''); to = signal(''); view = signal<string | null>(null);
  every = signal(0); fps = signal(8);
  boxes = signal(false); workState = signal(false); onlyMachines = signal(false); night = signal(false); join = signal(true);
  running = computed(() => this.job().state === 'en_curso');
  preview = computed(() => {
    const item = this.data()?.exports.find(e => e.files.length);
    return item ? { stem: item.stem, file: item.files[0].file } : null;
  });
  private timer: ReturnType<typeof setInterval> | null = null;

  private body() {
    return {
      date_from: this.from() || null, date_to: this.to() || null, view: this.view(),
      every_minutes: this.every(), fps: this.fps(), boxes: this.boxes() || this.workState(),
      work_state: this.workState(), only_machines: this.onlyMachines(), include_night: this.night(),
    };
  }
  private query() {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(this.body())) {
      if (value === null || value === false || value === '' || (key === 'every_minutes' && value === 0)) continue;
      params.set(key, String(value));
    }
    return params.toString();
  }

  ngOnInit() { void this.load(); }
  ngOnDestroy() { this.stopPolling(); }
  value(event: Event) { return (event.target as HTMLInputElement).value; }
  checked(event: Event) { return (event.target as HTMLInputElement).checked; }
  fileUrl(stem: string, file: string) { return `${this.apiBase}/timelapse/exports/${encodeURIComponent(stem)}/${encodeURIComponent(file)}`; }
  statusText(state: string) { return STATUS[state] ?? state; }
  size(bytes: number) {
    if (bytes >= 1024 ** 3) return (bytes / 1024 ** 3).toFixed(1).replace('.', ',') + ' GB';
    if (bytes >= 1024 ** 2) return Math.max(1, Math.round(bytes / 1024 ** 2)) + ' MB';
    return Math.max(1, Math.round(bytes / 1024)) + ' KB';
  }
  duration(seconds: number) {
    const s = Math.round(seconds);
    return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s`;
  }
  stamp(at: string | null) {
    if (!at) return '?';
    const [y, m, d] = at.slice(0, 10).split('-');
    return `${d}/${m}/${y}`;
  }
  range(t: TimelapsePlan) { return t.summary.first ? `${this.stamp(t.summary.first)} a ${this.stamp(t.summary.last)}` : 'Sin fotos útiles en el rango'; }
  exportRange(item: ExportItem) { return item.summary?.first ? `${this.stamp(item.summary.first)} a ${this.stamp(item.summary.last)}` : ''; }
  skippedList(t: TimelapsePlan) {
    return Object.entries(t.summary.skipped).map(([key, count]) => ({ key, count, label: t.summary.skipped_labels[key] ?? key }));
  }

  async load() {
    this.error.set('');
    try {
      const response = await fetch(this.apiBase + '/timelapse' + (this.query() ? '?' + this.query() : ''), { cache: 'no-store' });
      if (!response.ok) throw new Error((await response.json().catch(() => null))?.detail || 'No se pudo preparar el timelapse.');
      const data: TimelapsePlan = await response.json();
      if (this.view() === null && data.view !== null) this.view.set(data.view);
      this.data.set(data);
      this.job.set(data.job);
      if (data.job.state === 'en_curso') this.startPolling();
    } catch (e) {
      this.error.set(e instanceof Error ? e.message : 'No se pudo preparar el timelapse.');
    }
  }

  async start() {
    this.error.set('');
    this.busy.set(true);
    try {
      const response = await fetch(this.apiBase + '/timelapse', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...this.body(), join: this.join() }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(body?.detail || 'No se pudo iniciar el video.');
      this.job.set(body);
      this.startPolling();
    } catch (e) {
      this.error.set(e instanceof Error ? e.message : 'No se pudo iniciar el video.');
    } finally {
      this.busy.set(false);
    }
  }

  async cancel() {
    await fetch(this.apiBase + '/timelapse/cancel', { method: 'POST' }).catch(() => null);
  }

  async remove(stem: string) {
    const response = await fetch(this.apiBase + '/timelapse/exports/' + encodeURIComponent(stem), { method: 'DELETE' });
    if (!response.ok) this.error.set((await response.json().catch(() => null))?.detail || 'No se pudo borrar el video.');
    await this.load();
  }

  private startPolling() {
    if (this.timer) return;
    this.timer = setInterval(async () => {
      const response = await fetch(this.apiBase + '/timelapse/job', { cache: 'no-store' }).catch(() => null);
      if (!response?.ok) return;
      const job: Job = await response.json();
      this.job.set(job);
      if (job.state !== 'en_curso') {
        this.stopPolling();
        await this.load();
      }
    }, 1000);
  }
  private stopPolling() { if (this.timer) { clearInterval(this.timer); this.timer = null; } }
}
