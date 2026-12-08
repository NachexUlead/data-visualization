import { Component, computed, EventEmitter, Input, OnChanges, Output, signal, SimpleChanges } from '@angular/core';
import { ImagePanel, Entry, Detection } from './image-panel.component';

/** Detections and view of one photo, as /api/timeline returns them. */
export interface CompareImage { boxes: Detection[]; view_id?: string | null; }
export interface CompareView { id: string; description: string; }
interface Group { key: string; label: string; entries: Entry[]; }
type Difference = {status: 'unreliable'; reason: string} | {
  status: 'aligned'; before: string; after: string; map: string; shift: number[];
  overlap_percent: number; changed_percent: number;
};

const STORAGE = 'obra-comparar-giro:';

/**
 * Two photos of the same camera view, side by side or under a before/after slider.
 * Only reads data the viewer already has; never calls a new endpoint.
 *
 * A "view" is the detection-filter view of the photo when there is one, otherwise the
 * folder it came from. The 180° turn is remembered per view, so a camera mounted upside
 * down stays upright here even if another view of the same site is not.
 */
@Component({
  selector: 'compare-view', standalone: true, imports: [ImagePanel],
  template: `
    @if (groups().length) {
      <section class="compare" id="comparar" aria-labelledby="compare-title">
        <div class="activity-heading">
          <div>
            <span class="eyebrow">ANTES Y DESPUÉS</span>
            <h2 id="compare-title">Comparar dos fechas</h2>
            <p>Elige dos fotos de la misma vista. La más antigua queda a la izquierda.</p>
          </div>
          <div class="activity-controls">
              <label>Cámara o vista
                <select aria-label="Vista a comparar" [value]="groupKey()" (change)="chooseGroup(value($event))">
                  @for (g of groups(); track g.key) {<option [value]="g.key" [selected]="g.key===groupKey()">{{g.label}} ({{g.entries.length}})</option>}
                </select>
              </label>
            <div class="compare-modes" role="group" aria-label="Modo de comparación">
              <button class="subtle" [attr.aria-pressed]="mode()==='slider'" (click)="mode.set('slider')">Deslizador</button>
              <button class="subtle" [attr.aria-pressed]="mode()==='side'" (click)="mode.set('side')">Lado a lado</button>
            </div>
            <button class="subtle" [attr.aria-pressed]="rotation()===180" (click)="toggleRotation()">Girar esta vista 180°</button>
          </div>
        </div>

        <div class="compare-pickers">
          @for (side of sides; track side) {
            <fieldset class="compare-picker">
              <legend>{{side===0 ? 'Primera foto' : 'Segunda foto'}}</legend>
              <label>Fecha
                <select [attr.aria-label]="(side===0 ? 'Primera' : 'Segunda')+' fecha'" [value]="dateOf(side)" (change)="chooseDate(side, value($event))">
                  @for (d of dates(); track d) {<option [value]="d" [selected]="d===dateOf(side)" [disabled]="d===dateOf(side===0 ? 1 : 0)">{{formatDate(d)}}</option>}
                </select>
              </label>
              <label>Hora
                <select [attr.aria-label]="(side===0 ? 'Primera' : 'Segunda')+' hora'" [value]="ids()[side]" (change)="choosePhoto(side, value($event))">
                  @for (e of photosOn(dateOf(side)); track e.id) {<option [value]="e.id" [selected]="e.id===ids()[side]">{{time(e)}}</option>}
                </select>
              </label>
            </fieldset>
          }
        </div>

        @if (pair(); as p) {
          <p class="compare-gap" role="status">{{gapText(p[0], p[1])}}</p>
          <div class="compare-actions">
            <button class="primary" (click)="measure(p)" [disabled]="pending()===pairKey()">Calcular mapa de diferencias</button>
          </div>
          @if (pending()===pairKey()) {<p role="status">Alineando las fotografías…</p>}
          @if (difference(); as result) {
            @if (result.status==='aligned') {
              <figure class="panel difference-map">
                <figcaption><strong>{{result.changed_percent}} % de cambio visual</strong> sobre el área común ({{result.overlap_percent}} % del encuadre).</figcaption>
                <img [src]="result.map" alt="Mapa de diferencias. Las zonas en amarillo presentan diferencias de luminancia."/>
                <p>El amarillo marca diferencias visibles. Incluye cambios de infraestructura, tránsito, sombras u otros elementos de la escena.</p>
              </figure>
            } @else {<p role="status">{{result.reason}} La comparación visual sigue disponible.</p>}
          }
          @if (mode()==='slider') {
            <div class="compare-slider" [style.--split.%]="split()"
                 (pointerdown)="startDrag($event)" (pointermove)="drag($event)" (pointerup)="endDrag($event)" (pointercancel)="endDrag($event)">
              <img class="compare-base" [class.rotated]="!aligned() && rotation()===180" [src]="aligned()?.after || preview(p[1])" [alt]="'Después: '+p[1].path" draggable="false">
              <div class="compare-top" aria-hidden="true">
                <img [class.rotated]="!aligned() && rotation()===180" [src]="aligned()?.before || preview(p[0])" alt="" draggable="false">
              </div>
              <span class="compare-divider" aria-hidden="true"></span>
              <span class="compare-tag before">Antes · {{stamp(p[0])}}</span>
              <span class="compare-tag after">Después · {{stamp(p[1])}}</span>
            </div>
            <label class="compare-range">Mover el corte<input type="range" aria-label="Mover el corte entre antes y después" min="0" max="100" [value]="split()" (input)="split.set(+value($event))"></label>
          } @else {
            <div class="compare-side">
              @for (e of p; track e.id; let i = $index) {
                <figure>
                  <figcaption><strong>{{i===0 ? 'Antes' : 'Después'}}</strong> · {{stamp(e)}}</figcaption>
                  <image-panel [entry]="e" [apiBase]="apiBase" [detections]="keptBoxes(e)" [showDetections]="showDetections()" [rotation]="rotation()"/>
                </figure>
              }
            </div>
            @if (hasDetections()) {<label class="check"><input type="checkbox" [checked]="showDetections()" (change)="showDetections.set(checked($event))"> Mostrar detecciones</label>}
          }
          <div class="compare-actions">
            <button class="link" (click)="openPhoto.emit(p[0].id)">Ver la primera en el visor</button>
            <button class="link" (click)="openPhoto.emit(p[1].id)">Ver la segunda en el visor</button>
            <button class="link" (click)="copyLink()">{{copied() ? 'Enlace copiado' : 'Copiar enlace a esta comparación'}}</button>
          </div>
        } @else {
          <p class="activity-empty">Se necesitan dos fechas distintas de esta cámara o vista.</p>
        }
      </section>
    } @else {<p class="empty">Esta colección no tiene fotografías con fecha para comparar.</p>}
  `,
})
export class CompareViewPanel implements OnChanges {
  @Input() apiBase = '/api';
  @Input() entries: Entry[] = [];
  @Input() images: Record<string, CompareImage> | null = null;
  @Input() views: CompareView[] = [];
  @Input() captureViews: Record<string, string> = {};
  /** Turn of the main viewer: the starting point for views never turned here. */
  @Input() defaultRotation = 0;
  @Output() openPhoto = new EventEmitter<string>();

  readonly sides = [0, 1] as const;
  private entriesSig = signal<Entry[]>([]);
  private imagesSig = signal<Record<string, CompareImage>>({});
  private viewsSig = signal<CompareView[]>([]);
  private captureViewsSig = signal<Record<string, string>>({});
  private defaultRot = signal(0);
  private turns = signal<Record<string, number>>(loadTurns(this.apiBase));
  private dragging = false;
  private hashRead = false;

  groupKey = signal('');
  ids = signal<[string, string]>(['', '']);
  mode = signal<'slider' | 'side'>('slider');
  split = signal(50);
  showDetections = signal(true);
  copied = signal(false);
  pending = signal<string | null>(null);
  private measured = signal<{key: string; result: Difference} | null>(null);
  pairKey = computed(() => this.pair()?.map(p => p.id).join(':') + ':' + this.rotation());
  difference = computed(() => this.measured()?.key === this.pairKey() ? this.measured()?.result : null);
  aligned = computed(() => {
    const result = this.difference();
    return result?.status === 'aligned' ? result : null;
  });

  groups = computed<Group[]>(() => {
    const images = this.imagesSig();
    const byKey = new Map<string, Entry[]>();
    for (const entry of this.entriesSig()) {
      if (!entry.captured_date) continue;
      const key = this.keyOf(entry, images);
      if (!byKey.has(key)) byKey.set(key, []);
      byKey.get(key)!.push(entry);
    }
    return [...byKey.keys()].map(key => ({key, label: this.labelOf(key), entries: byKey.get(key)!}))
      .sort((a, b) => b.entries.length - a.entries.length || a.label.localeCompare(b.label));
  });
  group = computed(() => this.groups().find(g => g.key === this.groupKey()) ?? this.groups()[0] ?? null);
  dates = computed(() => [...new Set((this.group()?.entries ?? []).map(e => e.captured_date || 'undated'))].sort());
  rotation = computed(() => this.turns()[this.group()?.key ?? ''] ?? this.defaultRot());
  /** The two chosen photos, oldest first; null when the view has a single photo. */
  pair = computed<[Entry, Entry] | null>(() => {
    const entries = this.group()?.entries ?? [];
    const [a, b] = this.ids().map(id => entries.find(e => e.id === id));
    if (!a?.captured_date || !b?.captured_date || a.captured_date === b.captured_date) return null;
    return moment(a) <= moment(b) ? [a, b] : [b, a];
  });
  hasDetections = computed(() => (this.pair() ?? []).some(e => this.keptBoxes(e).length));

  ngOnChanges(changes: SimpleChanges) {
    if (changes['apiBase']) this.turns.set(loadTurns(this.apiBase));
    if (changes['entries']) this.entriesSig.set(this.entries || []);
    if (changes['images']) this.imagesSig.set(this.images || {});
    if (changes['views']) this.viewsSig.set(this.views || []);
    if (changes['captureViews']) this.captureViewsSig.set(this.captureViews || {});
    if (changes['defaultRotation']) this.defaultRot.set(this.defaultRotation === 180 ? 180 : 0);
    if (!this.hashRead && this.entriesSig().length) {
      this.hashRead = true;
      const match = /comparar=([^,&]+),([^&]+)/.exec(window.location.hash);
      if (match && this.openWith(decodeURIComponent(match[1]), decodeURIComponent(match[2]))) {
        setTimeout(() => document.getElementById('comparar')?.scrollIntoView({block: 'start'}));
        return;
      }
    }
    if (!this.group() || !this.group()!.entries.some(e => e.id === this.ids()[0])) this.chooseGroup(this.groups()[0]?.key ?? '');
  }

  /** Start comparing from a photo: its view, that photo, and another date of the same view. */
  openWith(id: string, otherId?: string): boolean {
    const entry = this.entriesSig().find(e => e.id === id);
    if (!entry) return false;
    const key = this.keyOf(entry, this.imagesSig());
    this.groupKey.set(key);
    const entries = this.group()?.entries ?? [];
    const other = entries.find(e => e.id === otherId && e.captured_date !== entry.captured_date) ?? this.counterpart(entry, entries);
    this.ids.set([entry.id, other?.id ?? entry.id]);
    return true;
  }

  chooseGroup(key: string) {
    this.groupKey.set(key);
    const entries = this.group()?.entries ?? [];
    if (!entries.length) {this.ids.set(['', '']); return;}
    // Default: the first photo of the view against the last one, at a similar hour.
    const first = entries[0];
    const last = this.counterpart(first, entries);
    this.ids.set([first.id, last?.id ?? first.id]);
  }
  chooseDate(side: 0 | 1, date: string) {
    const current = this.group()?.entries.find(e => e.id === this.ids()[side]);
    const candidates = this.photosOn(date);
    const pick = closestHour(current ?? null, candidates);
    if (pick) this.setSide(side, pick.id);
  }
  choosePhoto(side: 0 | 1, id: string) {this.setSide(side, id);}
  private setSide(side: 0 | 1, id: string) {
    const next = [...this.ids()] as [string, string];
    next[side] = id;
    this.ids.set(next);
    this.copied.set(false);
  }
  dateOf(side: 0 | 1) {
    const entry = this.group()?.entries.find(e => e.id === this.ids()[side]);
    return entry ? entry.captured_date || 'undated' : '';
  }
  photosOn(date: string) {return (this.group()?.entries ?? []).filter(e => (e.captured_date || 'undated') === date);}

  toggleRotation() {
    const key = this.group()?.key;
    if (key === undefined) return;
    const turns = {...this.turns(), [key]: this.rotation() === 180 ? 0 : 180};
    this.turns.set(turns);
    try {localStorage.setItem(STORAGE + this.apiBase, JSON.stringify(turns));} catch { /* sin almacenamiento: dura hasta recargar */ }
  }

  startDrag(event: PointerEvent) {
    if (event.button !== 0) return;
    this.dragging = true;
    (event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId);
    this.drag(event);
  }
  drag(event: PointerEvent) {
    if (!this.dragging) return;
    const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
    if (!rect.width) return;
    this.split.set(Math.round(Math.max(0, Math.min(100, (event.clientX - rect.left) / rect.width * 100))));
  }
  endDrag(event: PointerEvent) {
    this.dragging = false;
    (event.currentTarget as HTMLElement).releasePointerCapture?.(event.pointerId);
  }

  async copyLink() {
    const p = this.pair();
    if (!p) return;
    const url = new URL(window.location.href);
    const [a, b] = this.ids();
    url.hash = `comparar=${encodeURIComponent(a)},${encodeURIComponent(b)}`;
    history.replaceState(null, '', url.href);
    try {await navigator.clipboard.writeText(url.href);} catch { /* el enlace queda en la barra de direcciones */ }
    this.copied.set(true);
  }

  keptBoxes(entry: Entry) {
    return (this.imagesSig()[entry.id]?.boxes ?? []).filter(box => !box.filter || box.filter.status === 'kept');
  }
  preview(entry: Entry) {return `${this.apiBase}/images/${entry.id}/preview`;}
  value(event: Event) {return (event.target as HTMLInputElement).value;}
  checked(event: Event) {return (event.target as HTMLInputElement).checked;}
  time(entry: Entry) {return entry.captured_at?.slice(11, 16) || entry.path.split('/').pop() || 'Sin hora';}
  formatDate(date: string) {
    if (!date || date === 'undated') return 'Sin fecha';
    const [year, month, day] = date.split('-');
    return `${day}/${month}/${year}`;
  }
  stamp(entry: Entry) {
    const date = this.formatDate(entry.captured_date || 'undated');
    return entry.captured_at ? `${date} ${entry.captured_at.slice(11, 16)}` : date;
  }
  gapText(a: Entry, b: Entry) {
    if (!a.captured_date || !b.captured_date) return 'Una de las fotos no tiene fecha: no se puede calcular cuánto tiempo pasó.';
    const days = Math.round((Date.parse(b.captured_date) - Date.parse(a.captured_date)) / 86400000);
    if (days === 0) {
      const minutes = a.captured_at && b.captured_at ? Math.round((Date.parse(b.captured_at) - Date.parse(a.captured_at)) / 60000) : null;
      if (minutes === null) return 'Las dos fotos son del mismo día.';
      return minutes < 60 ? `Mismo día, ${minutes} min de diferencia.` : `Mismo día, ${Math.round(minutes / 60)} h de diferencia.`;
    }
    const span = days === 1 ? '1 día' : `${days} días`;
    const weeks = days >= 14 ? ` (unas ${Math.round(days / 7)} semanas)` : '';
    return `Pasaron ${span}${weeks} entre las dos fotos.`;
  }

  private counterpart(entry: Entry, entries: Entry[]) {
    const date = entry.captured_date || 'undated';
    const others = entries.filter(e => (e.captured_date || 'undated') !== date);
    if (!others.length) return null;
    // The farthest date, so the change is easy to see; then the closest hour of the day.
    const far = others.reduce((best, e) => Math.abs(dayNumber(e) - dayNumber(entry)) > Math.abs(dayNumber(best) - dayNumber(entry)) ? e : best);
    return closestHour(entry, others.filter(e => e.captured_date === far.captured_date));
  }
  private keyOf(entry: Entry, images: Record<string, CompareImage>) {
    const captureView = this.captureViewsSig()[entry.id];
    if (captureView) return captureView;
    const view = images[entry.id]?.view_id ?? (entry as Entry & {view_id?: string | null}).view_id;
    if (view) return 'vista:' + view;
    return 'carpeta:' + (entry.folder_hint || '.');
  }
  private labelOf(key: string) {
    if (key.startsWith('vista:')) {
      const id = key.slice(6);
      return this.viewsSig().find(v => v.id === id)?.description || id;
    }
    const folder = key.slice(key.indexOf(':') + 1);
    return folder === '.' ? 'Cámara principal' : folder;
  }

  async measure(pair: [Entry, Entry]) {
    const key = this.pairKey();
    this.pending.set(key);
    const params = new URLSearchParams({before: pair[0].id, after: pair[1].id, rotation: String(this.rotation())});
    try {
      const response = await fetch(this.apiBase + '/temporal?' + params);
      const value = await response.json();
      const result: Difference = response.ok ? value : {status: 'unreliable', reason: value.detail};
      if (this.pending() === key) this.measured.set({key, result});
    } catch {
      if (this.pending() === key) this.measured.set({key, result: {status: 'unreliable', reason: 'No se pudo cargar el análisis visual.'}});
    } finally {
      if (this.pending() === key) this.pending.set(null);
    }
  }
}

function moment(e: Entry) {return e.captured_at || e.captured_date || '~' + e.path;}
function dayNumber(e: Entry) {return e.captured_date ? Date.parse(e.captured_date) / 86400000 : 0;}
function minutesOfDay(e: Entry) {
  const t = e.captured_at?.slice(11, 16);
  return t ? +t.slice(0, 2) * 60 + +t.slice(3, 5) : 12 * 60;
}
function closestHour(reference: Entry | null, candidates: Entry[]) {
  if (!candidates.length) return null;
  if (!reference) return candidates[0];
  const target = minutesOfDay(reference);
  return candidates.reduce((best, e) => Math.abs(minutesOfDay(e) - target) < Math.abs(minutesOfDay(best) - target) ? e : best);
}
function loadTurns(apiBase: string): Record<string, number> {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE + apiBase) || '{}');
    return raw && typeof raw === 'object' ? raw : {};
  } catch {return {};}
}
