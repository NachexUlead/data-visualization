import { Component, EventEmitter, Input, OnChanges, Output, signal } from '@angular/core';

interface DetailMatch {
  image_id: string;
  detection_id: string;
  path: string;
  captured_date: string | null;
  score: number;
  box: number[];
  verdict: 'found' | 'doubt' | 'not_found';
}

/** Marcar un detalle propio de la unidad, buscarlo en las otras dragas y confirmar con evidencia. */
@Component({
  selector: 'draga-detail',
  standalone: true,
  template: `
    <section class="draga-detail" aria-label="Detalle de la unidad">
      <h3>Marcar un detalle de esta draga</h3>
      <p>Arrastra sobre algo que solo tenga esta máquina: número económico, placa, calcomanía, golpe o parche. Se busca en las otras fotos y tú confirmas si es la misma unidad.</p>
      <div class="detail-canvas" (pointerdown)="start($event)" (pointermove)="move($event)" (pointerup)="end()" (pointerleave)="end()">
        <img [src]="cropUrl(imageId, detectionId)" alt="Recorte de la draga para marcar un detalle" draggable="false">
        @if (box(); as b) {
          <span class="detail-mark" [style.left.%]="b[0]*100" [style.top.%]="b[1]*100"
                [style.width.%]="(b[2]-b[0])*100" [style.height.%]="(b[3]-b[1])*100"></span>
        }
      </div>
      <label>¿Qué marcaste? <input [value]="note()" (input)="note.set($any($event.target).value)" maxlength="300" placeholder="Ej.: número 42 en la cabina"></label>
      <button type="button" class="primary" (click)="find()" [disabled]="!box() || busy()">Buscar este detalle</button>
      @if (busy()) {<p role="status">Buscando el detalle en las otras dragas…</p>}
      @if (error()) {<p role="alert">{{error()}}</p>}
      @if (matches(); as list) {
        @if (!list.length) {<p>No hay otras dragas en la colección.</p>}
        <p>{{count(list, 'found')}} con el detalle encontrado, {{count(list, 'doubt')}} para revisar y {{count(list, 'not_found')}} donde no aparece.
          @if (count(list, 'not_found')) {<button type="button" class="link" (click)="showAll.set(!showAll())">{{showAll() ? 'Ocultar' : 'Ver'}} las que no aparece</button>}</p>
        <ul class="detail-matches">
          @for (m of visible(list); track m.image_id + m.detection_id) {
            <li [attr.data-verdict]="m.verdict">
              <div class="detail-thumb">
                <img [src]="cropUrl(m.image_id, m.detection_id)" alt="" loading="lazy">
                <span class="detail-mark" [style.left.%]="m.box[0]*100" [style.top.%]="m.box[1]*100"
                      [style.width.%]="(m.box[2]-m.box[0])*100" [style.height.%]="(m.box[3]-m.box[1])*100"></span>
              </div>
              <strong>{{m.path.split('/').pop()}}</strong>
              <span>{{verdicts[m.verdict]}} · {{m.score.toFixed(2)}}</span>
              <label><input type="checkbox" [checked]="chosen().has(key(m))" (change)="toggle(m)"> Es la misma unidad</label>
              <button type="button" (click)="openPhoto.emit(m.image_id)">Ver foto</button>
            </li>
          }
        </ul>
        @if (chosen().size) {
          <div class="detail-confirm">
            <label>Identificador de la unidad <input [value]="unit()" (input)="unit.set($any($event.target).value)" maxlength="60" placeholder="Ej.: DRAGA-42"></label>
            <button type="button" class="primary" (click)="confirm()" [disabled]="!unit().trim() || busy()">
              Confirmar misma unidad ({{chosen().size + 1}} fotos)
            </button>
          </div>
        }
        @if (saved()) {<p role="status">{{saved()}}</p>}
      }
    </section>
  `,
})
export class DragaDetail implements OnChanges {
  @Input({required: true}) apiBase = '';
  @Input({required: true}) imageId = '';
  @Input({required: true}) detectionId = '';
  @Output() openPhoto = new EventEmitter<string>();
  @Output() confirmed = new EventEmitter<void>();
  readonly box = signal<number[] | null>(null);
  readonly note = signal('');
  readonly unit = signal('');
  readonly busy = signal(false);
  readonly error = signal('');
  readonly saved = signal('');
  readonly matches = signal<DetailMatch[] | null>(null);
  readonly chosen = signal<Set<string>>(new Set());
  readonly showAll = signal(false);
  count(list: DetailMatch[], verdict: string) { return list.filter(m => m.verdict === verdict).length; }
  visible(list: DetailMatch[]) { return this.showAll() ? list : list.filter(m => m.verdict !== 'not_found'); }
  readonly verdicts = {found: 'Detalle encontrado', doubt: 'Parecido, revisa', not_found: 'No aparece'};
  private anchor: number[] | null = null;
  private frame: DOMRect | null = null;

  ngOnChanges() {
    this.box.set(null); this.matches.set(null); this.showAll.set(false); this.chosen.set(new Set()); this.saved.set(''); this.error.set('');
  }

  cropUrl(imageId: string, detectionId: string) {
    return this.apiBase + '/images/' + encodeURIComponent(imageId) + '/dragas/' + encodeURIComponent(detectionId) + '/recorte';
  }

  key(m: DetailMatch) { return m.image_id + '/' + m.detection_id; }

  private point(event: PointerEvent) {
    const r = this.frame!;
    return [Math.min(1, Math.max(0, (event.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (event.clientY - r.top) / r.height))];
  }

  start(event: PointerEvent) {
    const target = event.currentTarget as HTMLElement;
    this.frame = target.querySelector('img')!.getBoundingClientRect();
    this.anchor = this.point(event);
    this.box.set(null);
    target.setPointerCapture?.(event.pointerId);
    event.preventDefault();
  }

  move(event: PointerEvent) {
    if (!this.anchor) return;
    const [x, y] = this.point(event);
    const [ax, ay] = this.anchor;
    this.box.set([Math.min(ax, x), Math.min(ay, y), Math.max(ax, x), Math.max(ay, y)]);
  }

  end() {
    this.anchor = null;
    const b = this.box();
    if (b && ((b[2] - b[0]) < .02 || (b[3] - b[1]) < .02)) this.box.set(null);
  }

  toggle(m: DetailMatch) {
    const next = new Set(this.chosen());
    next.has(this.key(m)) ? next.delete(this.key(m)) : next.add(this.key(m));
    this.chosen.set(next);
  }

  private async post(url: string, body: unknown) {
    const response = await fetch(this.apiBase + url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'No se pudo completar la acción.');
    return result;
  }

  async find() {
    this.busy.set(true); this.error.set(''); this.saved.set(''); this.matches.set(null);
    try {
      const base = '/images/' + encodeURIComponent(this.imageId) + '/dragas/' + encodeURIComponent(this.detectionId);
      const result = await this.post(base + '/detalle', {box: this.box(), note: this.note()});
      this.matches.set(result.matches);
      this.chosen.set(new Set(result.matches.filter((m: DetailMatch) => m.verdict === 'found').map((m: DetailMatch) => this.key(m))));
    } catch (error) {
      this.error.set(error instanceof Error ? error.message : 'No se pudo buscar el detalle.');
    } finally { this.busy.set(false); }
  }

  async confirm() {
    const list = (this.matches() || []).filter(m => this.chosen().has(this.key(m)));
    const what = this.note().trim() || 'detalle marcado';
    const evidence = `${what}: marcado en la foto consultada y revisado a ojo en ${list.length} foto(s) más.`;
    this.busy.set(true); this.error.set('');
    try {
      const base = '/images/' + encodeURIComponent(this.imageId) + '/dragas/' + encodeURIComponent(this.detectionId);
      const result = await this.post(base + '/confirmar', {
        members: list.map(m => ({image_id: m.image_id, detection_id: m.detection_id})), unit_id: this.unit().trim(), evidence});
      this.saved.set(`Guardado: unidad ${result.unit_id} con ${result.members} fotos.`);
      this.confirmed.emit();
    } catch (error) {
      this.error.set(error instanceof Error ? error.message : 'No se pudo guardar la confirmación.');
    } finally { this.busy.set(false); }
  }
}
