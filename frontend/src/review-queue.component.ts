import { Component, computed, HostListener, Input, OnInit, signal } from '@angular/core';

export const REVIEW_CLASSES = ['draga', 'retroexcavadora', 'manipulador', 'grúa', 'vagoneta'] as const;
const CLASS_LABELS: Record<string, string> = {
  draga: 'Draga', retroexcavadora: 'Retroexcavadora', manipulador: 'Manipulador', 'grúa': 'Grúa', vagoneta: 'Vagoneta',
};
const REASON_LABELS: Record<string, string> = {
  dudosa: 'Confianza dudosa', desacuerdo: 'Los modelos no coinciden', vecinas: 'Contradice a las vecinas', vacia: 'Vacía para equilibrar',
};
const STATUS_LABELS: Record<string, string> = {
  accepted: 'Aceptada', corrected: 'Corregida', empty: 'Vacía', bad_photo: 'Foto mala',
};

interface Source { class: string; score: number; }
interface Prelabel { id: string; class: string; score: number; box: number[]; agreement: string; sources: Record<string, Source>; }
interface EditBox { class: string; box: number[]; origin: string; score?: number; agreement?: string; sources?: Record<string, Source>; }
interface Label { status: string; boxes: EditBox[]; reviewer: string; reviewed_at: string; edits: Record<string, number>; }
interface Item {
  image_id: string; path: string; folder_hint: string | null; captured_at: string | null; rotation: number;
  group: string; score: number; reasons: Record<string, number>; details: string[]; prelabels: Prelabel[]; label: Label | null;
}
interface Batch { id: string; created_at: string; items: Item[]; models: { name: string; weights: string }[]; parameters: { band: number[] }; }
interface BatchSummary { id: string; created_at: string; photos: number; reviewed: number; by_status: Record<string, number>; }
interface Queue {
  batches: BatchSummary[];
  totals: { reviewed: number; usable: number; by_status: Record<string, number>; edits: Record<string, number> };
  disk: { free_bytes: number };
}

@Component({
  selector: 'review-queue',
  standalone: true,
  template: `
    <div class="page-heading">
      <span class="eyebrow">ETIQUETADO</span>
      <h1>Revisión rápida</h1>
      <p>Cada foto llega con las cajas de los dos modelos. Acepta, corrige la clase, borra o dibuja cajas, y pasa a la siguiente.</p>
    </div>
    @if (error()) {<div class="error" role="alert">{{error()}} <button (click)="load()">Reintentar</button></div>}
    @if (queue(); as q) {
      @if (!q.batches.length) {
        <section class="empty"><h2>Aún no hay lotes para revisar.</h2>
          <p>Arma uno con <code>obra review-queue --model sitesense=… --model obra-real=… --frozen-test …</code> y recarga esta página.</p>
          <button (click)="load()">Actualizar</button></section>
      } @else {
        <section class="review-bar" aria-label="Avance">
          <label>Lote
            <select aria-label="Lote" [value]="batch()?.id ?? ''" (change)="openBatch(value($event))">
              @for (b of q.batches; track b.id) {<option [value]="b.id">{{b.id}} · {{b.reviewed}}/{{b.photos}}</option>}
            </select>
          </label>
          <div class="review-totals">
            <strong>{{q.totals.usable}} fotos etiquetadas en la cola</strong>
            <span>{{statusSummary(q.totals.by_status)}} · {{gb(q.disk.free_bytes)}} libres</span>
          </div>
          <label>Tu nombre<input aria-label="Tu nombre" [value]="reviewer()" (input)="setReviewer(value($event))" placeholder="Quién revisa"></label>
        </section>
      }
    }
    @if (item(); as it) {
      <section class="viewer review" aria-label="Foto en revisión">
        <div class="viewer-heading">
          <div><span class="eyebrow">FOTO {{index()+1}} DE {{items().length}} · {{done()}} REVISADAS</span>
            <h2>{{it.folder_hint || 'Cámara'}} · {{stamp(it.captured_at)}}</h2></div>
          <div class="review-why">
            @for (r of reasons(it); track r) {<span class="chip">{{r}}</span>}
            @if (it.label) {<span class="chip saved">{{statusLabel(it.label.status)}} por {{it.label.reviewer}}</span>}
          </div>
        </div>
        @if (it.details.length) {<ul class="review-details">@for (d of it.details; track d) {<li>{{d}}</li>}</ul>}
        <div class="review-surface" [class.drawing]="drawing()" (pointerdown)="startDraw($event)" (pointermove)="moveDraw($event)" (pointerup)="endDraw($event)" (pointercancel)="draft.set(null)">
          <img [class.rotated]="it.rotation===180" [src]="apiBase+'/images/'+it.image_id+'/preview'" [alt]="'Foto en revisión: '+it.path" draggable="false">
          <svg viewBox="0 0 1000 1000" preserveAspectRatio="none">
            @for (b of boxes(); track $index; let i=$index) {
              <rect [attr.x]="shown(b.box)[0]*1000" [attr.y]="shown(b.box)[1]*1000" [attr.width]="(b.box[2]-b.box[0])*1000" [attr.height]="(b.box[3]-b.box[1])*1000"
                [attr.class]="'review-box c'+classIndex(b.class)+(i===selected() ? ' selected' : '')" (pointerdown)="pick($event, i)"/>
            }
            @if (draft(); as d) {<rect class="review-box draft" [attr.x]="Math.min(d[0],d[2])*1000" [attr.y]="Math.min(d[1],d[3])*1000" [attr.width]="Math.abs(d[2]-d[0])*1000" [attr.height]="Math.abs(d[3]-d[1])*1000"/>}
          </svg>
          @for (b of boxes(); track $index; let i=$index) {
            <button type="button" class="box-label review-label" [class.selected]="i===selected()" [style.left.%]="shown(b.box)[0]*100" [style.top.%]="shown(b.box)[1]*100" (pointerdown)="pick($event, i)">
              {{i+1}}. {{classLabel(b.class)}}@if (b.score !== undefined) { · {{pct(b.score)}}}
            </button>
          }
        </div>
        <div class="review-tools" role="toolbar" aria-label="Clase de la caja">
          @for (name of classes; track name; let k=$index) {
            <button type="button" [class]="'class-button c'+k" [attr.aria-pressed]="currentClass()===name" (click)="setClass(name)">{{k+1}} · {{classLabel(name)}}</button>
          }
          <button type="button" (click)="removeSelected()" [disabled]="selected()<0">Supr · Borrar caja</button>
        </div>
        <p class="review-hint">
          @if (selected() >= 0) {Caja {{selected()+1}} seleccionada{{sourceText(boxes()[selected()])}}. Pulsa 1–5 para cambiar su clase.}
          @else {Arrastra sobre la foto para dibujar una caja de {{classLabel(currentClass())}}. Toca una caja para seleccionarla.}
        </p>
        <div class="review-actions">
          <button (click)="go(-1)" [disabled]="index()===0 || saving()" aria-label="Foto anterior">←</button>
          <button class="primary" (click)="save(boxes().length ? 'accepted' : 'empty')" [disabled]="saving()">Enter · {{boxes().length ? 'Guardar y seguir' : 'Vacía y seguir'}}</button>
          <button (click)="save('empty')" [disabled]="saving()">V · Sin maquinaria</button>
          <button (click)="save('bad_photo')" [disabled]="saving()">M · Foto mala</button>
          <button (click)="reset()" [disabled]="saving()">R · Volver a la pre-etiqueta</button>
          <button (click)="go(1)" [disabled]="index()>=items().length-1 || saving()" aria-label="Foto siguiente">→</button>
        </div>
        <p class="playback-status" aria-live="polite">{{status()}}</p>
      </section>
      <section class="filmstrip review-strip" aria-label="Fotos del lote">@for (x of items(); track x.image_id; let i=$index) {
        <button [class.selected]="i===index()" [class.done]="!!x.label" (click)="openItem(i)" [attr.aria-label]="'Foto '+(i+1)+(x.label ? ', revisada' : '')">
          <img loading="lazy" [class.rotated]="x.rotation===180" [src]="apiBase+'/images/'+x.image_id+'/preview'" alt="">
          <span>{{x.label ? statusLabel(x.label.status) : 'Pendiente'}}</span></button>
      }</section>
      <p class="notice">Atajos: 1–5 clase · Supr borrar · Enter guardar · V vacía · M mala · R deshacer · ← → moverse. <a [href]="apiBase+'/review-queue/manifest.json'">Descargar manifiesto</a></p>
    }
  `,
})
export class ReviewQueue implements OnInit {
  @Input() apiBase = '/maquinaria/api';
  readonly classes = REVIEW_CLASSES;
  readonly Math = Math;
  queue = signal<Queue | null>(null);
  batch = signal<Batch | null>(null);
  index = signal(0);
  boxes = signal<EditBox[]>([]);
  selected = signal(-1);
  currentClass = signal<string>('draga');
  draft = signal<number[] | null>(null);
  drawing = computed(() => this.draft() !== null);
  saving = signal(false);
  status = signal('');
  error = signal('');
  reviewer = signal(this.storedName());
  items = computed(() => this.batch()?.items ?? []);
  item = computed(() => this.items()[this.index()] ?? null);
  done = computed(() => this.items().filter(i => i.label).length);

  ngOnInit() { void this.load(); }
  value(event: Event) { return (event.target as HTMLInputElement).value; }

  private storedName() { try { return localStorage.getItem('obra-revisor') || ''; } catch { return ''; } }
  setReviewer(name: string) { this.reviewer.set(name); try { localStorage.setItem('obra-revisor', name); } catch { /* sin almacenamiento */ } }

  async load() {
    this.error.set('');
    try {
      const response = await fetch(this.apiBase + '/review-queue', { cache: 'no-store' });
      if (!response.ok) throw new Error();
      const queue: Queue = await response.json();
      this.queue.set(queue);
      const open = queue.batches.find(b => b.reviewed < b.photos) ?? queue.batches[0];
      if (open && open.id !== this.batch()?.id) await this.openBatch(open.id);
    } catch { this.error.set('No se pudo cargar la cola de revisión.'); }
  }

  async openBatch(id: string) {
    const response = await fetch(`${this.apiBase}/review-queue/${encodeURIComponent(id)}`, { cache: 'no-store' });
    if (!response.ok) { this.error.set('No se pudo abrir el lote.'); return; }
    const batch: Batch = await response.json();
    this.batch.set(batch);
    const pending = batch.items.findIndex(i => !i.label);
    this.openItem(pending < 0 ? 0 : pending);
  }

  openItem(index: number) {
    this.index.set(Math.max(0, Math.min(this.items().length - 1, index)));
    this.reset();
    this.status.set('');
  }

  reset() {
    const it = this.item();
    if (!it) return;
    this.boxes.set(it.label
      ? it.label.boxes.map(b => ({ ...b, ...this.meta(it, b.origin) }))
      : it.prelabels.map(p => ({ class: p.class, box: p.box, origin: p.id, score: p.score, agreement: p.agreement, sources: p.sources })));
    this.selected.set(-1);
    this.draft.set(null);
  }

  private meta(it: Item, origin: string) {
    const p = it.prelabels.find(x => x.id === origin);
    return p ? { score: p.score, agreement: p.agreement, sources: p.sources } : {};
  }

  go(delta: number) { this.openItem(this.index() + delta); }

  shown(box: number[]) { return this.item()?.rotation === 180 ? [1 - box[2], 1 - box[3], 1 - box[0], 1 - box[1]] : box; }
  classIndex(name: string) { return Math.max(0, (this.classes as readonly string[]).indexOf(name)); }
  classLabel(name: string) { return CLASS_LABELS[name] ?? name; }
  statusLabel(name: string) { return STATUS_LABELS[name] ?? name; }
  pct(score: number) { return Math.round(score * 100) + '%'; }
  stamp(value: string | null) { return value ? `${value.slice(8, 10)}/${value.slice(5, 7)}/${value.slice(0, 4)} ${value.slice(11, 16)}` : 'sin fecha'; }
  gb(bytes: number) { return (bytes / 1024 ** 3).toFixed(1).replace('.', ',') + ' GB'; }
  reasons(it: Item) {
    const [low, high] = this.batch()?.parameters.band ?? [0.3, 0.6];
    return Object.keys(it.reasons).map(k => k === 'dudosa' ? `Confianza entre ${low} y ${high}`.replace(/\./g, ',') : REASON_LABELS[k] ?? k);
  }
  statusSummary(counts: Record<string, number>) {
    return Object.entries(counts).map(([k, n]) => `${STATUS_LABELS[k] ?? k}: ${n}`).join(' · ') || 'Nada revisado todavía';
  }
  sourceText(b: EditBox | undefined) {
    if (!b?.sources) return ' (dibujada a mano)';
    return ' (' + Object.entries(b.sources).map(([model, s]) => `${model}: ${this.classLabel(s.class)} ${this.pct(s.score)}`).join(' · ') + ')';
  }

  setClass(name: string) {
    this.currentClass.set(name);
    const i = this.selected();
    if (i >= 0) this.boxes.update(list => list.map((b, k) => k === i ? { ...b, class: name } : b));
  }
  removeSelected() {
    const i = this.selected();
    if (i < 0) return;
    this.boxes.update(list => list.filter((_, k) => k !== i));
    this.selected.set(-1);
  }
  pick(event: PointerEvent, index: number) {
    event.stopPropagation();
    this.selected.set(index === this.selected() ? -1 : index);
    const b = this.boxes()[index];
    if (b && index === this.selected()) this.currentClass.set(b.class);
  }

  private point(event: PointerEvent) {
    const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
    const u = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    const v = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));
    return [u, v];
  }
  startDraw(event: PointerEvent) {
    if (event.button !== 0) return;
    const [u, v] = this.point(event);
    (event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId);
    this.selected.set(-1);
    this.draft.set([u, v, u, v]);
  }
  moveDraw(event: PointerEvent) {
    const d = this.draft();
    if (!d) return;
    const [u, v] = this.point(event);
    this.draft.set([d[0], d[1], u, v]);
  }
  endDraw(event: PointerEvent) {
    const d = this.draft();
    this.draft.set(null);
    if (!d) return;
    const [u, v] = this.point(event);
    let box = [Math.min(d[0], u), Math.min(d[1], v), Math.max(d[0], u), Math.max(d[1], v)];
    if (box[2] - box[0] < 0.01 || box[3] - box[1] < 0.01) return;
    if (this.item()?.rotation === 180) box = [1 - box[2], 1 - box[3], 1 - box[0], 1 - box[1]];
    box = box.map(x => Math.round(x * 100000) / 100000);
    this.boxes.update(list => [...list, { class: this.currentClass(), box, origin: 'manual' }]);
    this.selected.set(this.boxes().length - 1);
  }

  async save(status: string) {
    const it = this.item(), batch = this.batch();
    if (!it || !batch || this.saving()) return;
    if (!this.reviewer().trim()) { this.status.set('Escribe tu nombre arriba antes de guardar.'); return; }
    const boxes = status === 'empty' || status === 'bad_photo' ? [] : this.boxes();
    this.saving.set(true);
    this.status.set('Guardando…');
    try {
      const response = await fetch(`${this.apiBase}/review-queue/${encodeURIComponent(batch.id)}/items/${encodeURIComponent(it.image_id)}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status, reviewer: this.reviewer().trim(), boxes: boxes.map(b => ({ class: b.class, box: b.box, origin: b.origin })) }),
      });
      const body = await response.json();
      if (!response.ok) { this.status.set(typeof body.detail === 'string' ? body.detail : 'No se pudo guardar.'); return; }
      this.batch.update(b => b && ({ ...b, items: b.items.map(x => x.image_id === it.image_id ? { ...x, label: body } : x) }));
      this.queue.update(q => q && ({
        ...q, totals: { ...q.totals, reviewed: q.totals.reviewed + (it.label ? 0 : 1), usable: q.totals.usable + (status === 'bad_photo' ? 0 : it.label ? 0 : 1) },
        batches: q.batches.map(b => b.id === batch.id ? { ...b, reviewed: this.done() } : b),
      }));
      const next = this.items().findIndex((x, k) => k > this.index() && !x.label);
      if (next >= 0) this.openItem(next);
      else { this.status.set(this.done() === this.items().length ? 'Lote completo. El manifiesto ya está actualizado.' : 'Guardado.'); this.reset(); }
    } catch { this.status.set('No se pudo guardar. Revisa la conexión.'); }
    finally { this.saving.set(false); }
  }

  @HostListener('document:keydown', ['$event'])
  onKey(event: KeyboardEvent) {
    const target = event.target as HTMLElement;
    if (!this.item() || ['INPUT', 'SELECT', 'TEXTAREA'].includes(target?.tagName)) return;
    const key = event.key.toLowerCase();
    if (key >= '1' && key <= '5') this.setClass(this.classes[+key - 1]);
    else if (key === 'delete' || key === 'backspace') this.removeSelected();
    else if (key === 'enter' && target?.tagName !== 'BUTTON') void this.save(this.boxes().length ? 'accepted' : 'empty');
    else if (key === 'v') void this.save('empty');
    else if (key === 'm') void this.save('bad_photo');
    else if (key === 'r') this.reset();
    else if (key === 'arrowleft') this.go(-1);
    else if (key === 'arrowright') this.go(1);
    else if (key === 'escape') this.selected.set(-1);
    else return;
    event.preventDefault();
  }
}
