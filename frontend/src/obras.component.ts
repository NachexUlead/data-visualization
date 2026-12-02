import { Component, computed, OnDestroy, signal } from '@angular/core';

interface Step { id: string; titulo: string; estado: string; hechos: number; total: number | null; nota: string | null; restante_segundos?: number; }
interface Job { plan: string; estado: string; mensaje: string | null; pasos: Step[]; inicio: string; fin: string | null; }
interface Camera { id: string; photos: number; dated: number; first: string | null; last: string | null; photo_id: string; rotation: number; zone: number[][] | null; }
interface Detector { installed: boolean; model: string | null; coco_model: string | null; ready: boolean; message: string | null; }
interface ObraSummary { slug: string; nombre: string; url: string; fotos: number | null; analizadas: number; creada: string; origen: { tipo: string; ruta?: string; url?: string }; cada_minutos: number; trabajo: Job | null; }
interface ObraDetail extends ObraSummary { camaras: Camera[]; por_analizar: number; estimado_segundos: number; frecuencias: number[]; errores_lectura: number; detector: Detector; }
interface Folder { name: string; path: string; photos_here: number; subfolders: number; }
interface Browse { path: string | null; parent: string | null; folders: Folder[]; here: Folder | null; }
interface FolderCheck { path: string; photos: number; bytes: number; cameras: Record<string, number>; truncated: boolean; free_bytes: number | null; estimate_seconds: number; }
interface DriveCheck { photos: number; bytes: number; bytes_exact: boolean; cameras: Record<string, number>; free_bytes: number; needed_bytes: number; reserve_bytes: number; ok: boolean; warning: string | null; }

const ACTIVE = ['en_cola', 'corriendo'];
const STATE_LABELS: Record<string, string> = { en_cola: 'En cola', corriendo: 'Analizando', listo: 'Listo', error: 'Con error', cancelado: 'Cancelado', interrumpido: 'Interrumpido' };

@Component({
  selector: 'obras-page',
  standalone: true,
  template: `
    <div class="page-heading">
      <span class="eyebrow">OBRAS</span>
      <h1>Analiza una carpeta de fotos.</h1>
      <p>Elige la carpeta de una obra y el programa hace todo solo: ordena las fotos por fecha y cámara, deja fuera las malas, detecta dragas y vagonetas y arma la línea de tiempo y los resúmenes. Todo corre en esta computadora, sin internet ni servicios de pago.</p>
    </div>
    @if (error()) {<p class="error" role="alert">{{error()}}</p>}
    @if (detector(); as d) { @if (!d.ready) {<p class="notice" role="status"><strong>Sin detector:</strong> {{d.message}}</p>} }

    @if (detail(); as o) {
      <section class="obra-panel" aria-labelledby="obra-title">
        <button type="button" class="link back" (click)="openList()">← Todas las obras</button>
        <div class="activity-heading">
          <div>
            <span class="eyebrow">OBRA</span>
            <h2 id="obra-title">{{o.nombre}}</h2>
            <p>{{origin(o)}} · {{o.fotos ?? 0}} fotos · {{o.analizadas}} analizadas</p>
          </div>
          <div class="activity-controls">
            @if (o.analizadas) {<a class="button-link primary" [href]="o.url">Abrir la obra →</a>}
          </div>
        </div>

        @if (o.trabajo; as job) {
          <div class="job" [class.job-active]="active(job)" role="status" aria-live="polite">
            <div class="job-head">
              <strong>{{planLabel(job)}}: {{stateLabel(job.estado)}}</strong>
              @if (active(job)) {<button type="button" class="subtle" (click)="cancel(o.slug)" [disabled]="busy()">Cancelar</button>}
            </div>
            <ol class="job-steps">
              @for (step of job.pasos; track step.id) {
                <li [class]="'step-' + step.estado">
                  <span class="step-mark" aria-hidden="true">{{mark(step.estado)}}</span>
                  <span class="step-text">
                    <span>{{step.titulo}}</span>
                    @if (step.estado === 'corriendo') {
                      @if (step.total) {
                        <progress [value]="step.hechos" [max]="step.total" [attr.aria-label]="step.titulo"></progress>
                        <small>{{step.hechos}} de {{step.total}} fotos@if (step.restante_segundos) { · faltan {{duration(step.restante_segundos)}}}</small>
                      } @else {
                        <progress [attr.aria-label]="step.titulo"></progress>
                        @if (step.hechos) {<small>{{step.hechos}} fotos leídas</small>}
                      }
                    }
                    @if (step.nota) {<small>{{step.nota}}</small>}
                  </span>
                </li>
              }
            </ol>
            @if (job.mensaje) {<p class="job-message">{{job.mensaje}}</p>}
          </div>
        }

        @if (o.camaras.length) {
          <h3>1. Revisa las cámaras</h3>
          <p class="hint">Cada subcarpeta es una cámara. Si una foto se ve de cabeza, marca «Está al revés»: el programa la gira antes de buscar máquinas. La zona de obra es opcional y se puede dibujar después.</p>
          <div class="camera-grid">
            @for (cam of o.camaras; track cam.id) {
              <figure class="camera-card">
                <img [src]="o.url + 'api/images/' + cam.photo_id + '/preview'" [class.rotated]="rotation(cam) === 180" [alt]="'Foto de la cámara ' + cameraName(cam)" loading="lazy">
                <figcaption>
                  <strong>{{cameraName(cam)}}</strong>
                  <span>{{cam.photos}} fotos · {{range(cam)}}</span>
                  @if (cam.dated < cam.photos) {<span class="warn">{{cam.photos - cam.dated}} sin fecha</span>}
                  <label class="check"><input type="checkbox" [checked]="rotation(cam) === 180" [disabled]="running()" (change)="setRotation(cam, checked($event))"> Está al revés (girar 180°)</label>
                  <button type="button" class="subtle" [disabled]="running()" (click)="editZone(cam)">{{cam.zone ? 'Cambiar zona de obra' : 'Dibujar zona de obra'}}</button>
                </figcaption>
              </figure>
            }
          </div>

          <h3>2. Analiza</h3>
          <div class="analyze-row">
            <label>Fotos a analizar
              <select aria-label="Fotos a analizar" [value]="o.cada_minutos" [disabled]="running()" (change)="setFrequency(+value($event))">
                @for (m of o.frecuencias; track m) {<option [value]="m">{{m ? 'Una cada ' + (m === 60 ? 'hora' : m + ' min') + ' por cámara' : 'Todas las fotos'}}</option>}
              </select>
            </label>
            <p class="hint">Se analizarán <strong>{{o.por_analizar}}</strong> fotos (menos las de noche o malas). Tiempo aproximado: <strong>{{duration(o.estimado_segundos)}}</strong> en esta computadora.</p>
            <button type="button" class="primary" (click)="analyze(o.slug)" [disabled]="running() || busy() || !o.detector.ready">{{analyzeLabel(o)}}</button>
          </div>
        }

        @if (zoneCam(); as cam) {
          <div class="zone-editor" role="dialog" aria-modal="false" aria-labelledby="zone-title">
            <h3 id="zone-title">Zona de obra · {{cameraName(cam)}}</h3>
            <p class="hint">Haz clic alrededor de la zona donde se trabaja. Lo que quede fuera (por ejemplo, la calle) no cuenta como maquinaria. Mínimo 3 puntos.</p>
            <div class="zone-surface" (click)="addPoint($event)">
              <img [src]="o.url + 'api/images/' + cam.photo_id + '/preview'" [class.rotated]="rotation(cam) === 180" alt="Foto para dibujar la zona" draggable="false">
              <svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true">
                @if (points().length > 1) {<polygon class="zone-outline" [attr.points]="svgPoints()"/>}
                @for (p of points(); track $index) {<circle [attr.cx]="p[0] * 1000" [attr.cy]="p[1] * 1000" r="7" class="zone-point"/>}
              </svg>
            </div>
            @if (o.camaras.length > 1) {
              <label class="check"><input type="checkbox" [checked]="zoneForAll()" (change)="zoneForAll.set($any($event.target).checked)"> Usar esta zona en todas las cámaras que se ven igual ({{sameRotation(cam)}}; por ejemplo, una carpeta por día)</label>
            }
            <div class="search-actions">
              <button type="button" (click)="undoPoint()" [disabled]="!points().length">Deshacer punto</button>
              <button type="button" (click)="points.set([])" [disabled]="!points().length">Borrar zona</button>
              <button type="button" class="primary" (click)="saveZone(o.slug, cam)" [disabled]="busy() || (points().length > 0 && points().length < 3)">Guardar</button>
              <button type="button" (click)="zoneCam.set(null)">Cerrar</button>
            </div>
          </div>
        }

        <div class="danger-zone">
          @if (!confirmDelete()) {<button type="button" class="subtle" (click)="confirmDelete.set(true)" [disabled]="running()">Quitar esta obra</button>}
          @else {
            <span>Se borran los resultados del análisis. Tus fotos originales no se tocan.</span>
            <button type="button" class="subtle" (click)="remove(o.slug)">Sí, quitar</button>
            <button type="button" class="subtle" (click)="confirmDelete.set(false)">No</button>
          }
        </div>
      </section>
    } @else if (creating()) {
      <section class="obra-panel" aria-labelledby="new-title">
        <button type="button" class="link back" (click)="openList()">← Todas las obras</button>
        <h2 id="new-title">Nueva obra</h2>
        <div class="source-tabs" role="radiogroup" aria-label="Origen de las fotos">
          <label class="check"><input type="radio" name="origen" [checked]="kind() === 'carpeta'" (change)="kind.set('carpeta')"> Una carpeta de esta computadora o de la red</label>
          <label class="check"><input type="radio" name="origen" [checked]="kind() === 'drive'" (change)="kind.set('drive')"> Un link de Google Drive</label>
        </div>

        @if (kind() === 'carpeta') {
          @if (browse(); as b) {
            @if (!b.folders.length && !b.path) {
              <p class="notice">No hay carpetas compartidas con el programa. En el archivo <code>.env</code> pon <code>OBRA_FOTOS_PATH</code> con la carpeta donde guardas las fotos (por ejemplo <code>D:/Fotos</code>) y reinicia con <code>docker compose up -d</code>.</p>
            } @else {
              <div class="folder-browser">
                <div class="folder-path">
                  @if (b.path) {<button type="button" class="subtle" (click)="go(b.parent)">↑ Subir</button><code>{{b.path}}</code>} @else {<span>Carpetas compartidas</span>}
                </div>
                <ul>
                  @for (f of b.folders; track f.path) {
                    <li><button type="button" class="folder" (click)="go(f.path)"><span aria-hidden="true">📁</span> {{f.name}} <small>{{f.photos_here ? f.photos_here + ' fotos' : ''}}{{f.photos_here && f.subfolders ? ' · ' : ''}}{{f.subfolders ? f.subfolders + ' carpetas' : ''}}</small></button></li>
                  } @empty {<li class="hint">Sin subcarpetas.</li>}
                </ul>
                @if (b.path) {<button type="button" (click)="checkFolder(b.path)" [disabled]="busy()">Usar esta carpeta</button>}
              </div>
            }
          }
          @if (folderCheck(); as f) {
            <p class="check-result">@if (f.photos) {<strong>{{f.photos}} fotos</strong> ({{size(f.bytes)}}) en {{cameraCount(f.cameras)}}.@if (f.truncated) { Hay más; se leerán todas al crear la obra.} No se copian: el programa las lee de su lugar.} @else {Esta carpeta no tiene fotos.}</p>
          }
        } @else {
          <label class="wide">Link de la carpeta de Drive<input type="url" placeholder="https://drive.google.com/drive/folders/…" [value]="driveUrl()" (input)="driveUrl.set(value($event)); driveCheck.set(null)"></label>
          <button type="button" (click)="checkDrive()" [disabled]="busy() || !driveUrl()">Revisar link</button>
          <p class="hint">La carpeta debe estar compartida como «Cualquier persona con el enlace». Las fotos se bajan una vez a la carpeta de resultados. Si ya tienes Google Drive para escritorio, es mejor elegir la carpeta como carpeta normal: no ocupa disco extra.</p>
          @if (driveCheck(); as d) {
            <p class="check-result" [class.warn]="!d.ok"><strong>{{d.photos}} fotos</strong> ({{d.bytes_exact ? '' : 'unos '}}{{size(d.bytes)}}) en {{cameraCount(d.cameras)}}. Espacio libre: {{size(d.free_bytes)}}.@if (!d.ok) { No alcanza: se necesita dejar al menos {{size(d.reserve_bytes)}} libres.}</p>
            @if (d.warning) {<p class="hint">{{d.warning}}</p>}
          }
        }

        <label class="wide">Nombre de la obra<input type="text" maxlength="80" [value]="name()" (input)="name.set(value($event))" placeholder="Por ejemplo: Puente sobre el río Frío"></label>
        <button type="button" class="primary" (click)="create()" [disabled]="!canCreate() || busy()">Crear obra y leer las fotos</button>
      </section>
    } @else {
      <div class="obra-list-head">
        <h2>Tus obras</h2>
        <button type="button" class="primary" (click)="startNew()">+ Nueva obra</button>
      </div>
      @if (obras().length) {
        <div class="activity-cards">
          @for (o of obras(); track o.slug) {
            <div class="activity-card obra-card">
              <strong>{{o.nombre}}</strong>
              <span>{{o.fotos ?? '…'}} fotos · {{o.analizadas}} analizadas</span>
              @if (o.trabajo; as job) {
                <span class="state" [class.warn]="job.estado === 'error'">{{planLabel(job)}}: {{stateLabel(job.estado)}}</span>
                @if (active(job) && current(job); as step) {<progress [value]="step.hechos" [max]="step.total || 1" [attr.aria-label]="step.titulo"></progress>}
              }
              <div class="search-actions">
                @if (o.analizadas) {<a class="button-link" [href]="o.url">Abrir</a>}
                <button type="button" (click)="openObra(o.slug)">Configurar y analizar</button>
              </div>
            </div>
          }
        </div>
      } @else if (loaded()) {
        <p class="empty">Todavía no hay obras. Pulsa «Nueva obra» y elige la carpeta con las fotos.</p>
      }
    }
  `,
})
export class ObrasPage implements OnDestroy {
  obras = signal<ObraSummary[]>([]);
  detector = signal<Detector | null>(null);
  detail = signal<ObraDetail | null>(null);
  creating = signal(false);
  loaded = signal(false);
  error = signal('');
  busy = signal(false);
  kind = signal<'carpeta' | 'drive'>('carpeta');
  browse = signal<Browse | null>(null);
  folderCheck = signal<FolderCheck | null>(null);
  driveUrl = signal('');
  driveCheck = signal<DriveCheck | null>(null);
  name = signal('');
  zoneCam = signal<Camera | null>(null);
  points = signal<number[][]>([]);
  zoneForAll = signal(false);
  confirmDelete = signal(false);
  running = computed(() => { const job = this.detail()?.trabajo; return !!job && this.active(job); });
  canCreate = computed(() => !!this.name().trim() && (this.kind() === 'carpeta' ? !!this.folderCheck()?.photos : !!this.driveCheck()?.ok && !!this.driveCheck()?.photos));
  svgPoints = computed(() => this.points().map(p => `${p[0] * 1000},${p[1] * 1000}`).join(' '));
  private timer: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    const slug = window.location.hash.match(/^#obras\/([a-z0-9-]+)/)?.[1];
    if (slug) void this.openObra(slug); else void this.loadList();
  }
  ngOnDestroy() { if (this.timer) clearTimeout(this.timer); }

  value(event: Event) { return (event.target as HTMLInputElement).value; }
  checked(event: Event) { return (event.target as HTMLInputElement).checked; }
  active(job: Job) { return ACTIVE.includes(job.estado); }
  current(job: Job) { return job.pasos.find(s => s.estado === 'corriendo') ?? null; }
  stateLabel(state: string) { return STATE_LABELS[state] ?? state; }
  planLabel(job: Job) { return job.plan === 'preparar' ? 'Lectura de la carpeta' : job.plan === 'zonas' ? 'Actualizar zonas' : 'Análisis'; }
  mark(state: string) { return state === 'listo' ? '✓' : state === 'corriendo' ? '✱' : state === 'omitido' ? '–' : state === 'detenido' ? '✕' : '○'; }
  cameraName(cam: Camera) { return cam.id === '.' ? 'Cámara principal' : cam.id; }
  cameraCount(cameras: Record<string, number>) { const n = Object.keys(cameras).length; return n === 1 ? '1 cámara' : `${n} cámaras`; }
  origin(o: ObraSummary) { return o.origen.tipo === 'drive' ? 'Google Drive' : o.origen.ruta ?? ''; }
  rotation(cam: Camera) { return cam.rotation; }
  range(cam: Camera) {
    const f = (d: string | null) => { if (!d) return '?'; const [y, m, day] = d.split('-'); return `${day}/${m}/${y}`; };
    return cam.first ? (cam.first === cam.last ? f(cam.first) : `${f(cam.first)} al ${f(cam.last)}`) : 'sin fechas';
  }
  analyzeLabel(o: ObraDetail) {
    const state = o.trabajo?.plan === 'analizar' ? o.trabajo.estado : null;
    if (state === 'cancelado' || state === 'interrumpido' || state === 'error') return 'Seguir analizando';
    return o.analizadas ? 'Analizar de nuevo' : 'Analizar';
  }
  size(bytes: number) {
    if (bytes >= 1024 ** 3) return (bytes / 1024 ** 3).toFixed(1).replace('.', ',') + ' GB';
    return Math.max(1, Math.round(bytes / 1024 ** 2)) + ' MB';
  }
  duration(seconds: number) {
    if (seconds < 90) return 'menos de 2 minutos';
    const minutes = Math.round(seconds / 60);
    if (minutes < 90) return `unos ${minutes} minutos`;
    const hours = seconds / 3600;
    return `unas ${hours < 10 ? hours.toFixed(1).replace('.', ',') : Math.round(hours)} horas`;
  }

  private async call<T>(url: string, init?: RequestInit): Promise<T> {
    const response = await fetch(url, { cache: 'no-store', ...init, headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) } });
    const body = await response.json().catch(() => null);
    if (!response.ok) throw new Error(body?.detail && typeof body.detail === 'string' ? body.detail : 'La acción no se pudo completar.');
    return body as T;
  }
  private async run(action: () => Promise<void>) {
    this.busy.set(true); this.error.set('');
    try { await action(); } catch (e) { this.error.set(e instanceof Error ? e.message : 'Algo salió mal.'); } finally { this.busy.set(false); }
  }
  private schedule(active: boolean) {
    if (this.timer) clearTimeout(this.timer);
    this.timer = undefined;
    if (active) this.timer = setTimeout(() => { void (this.detail() ? this.refreshDetail() : this.loadList()); }, 1500);
  }

  async loadList() {
    try {
      const data = await this.call<{ obras: ObraSummary[]; detector: Detector }>('/api/obras');
      this.obras.set(data.obras); this.detector.set(data.detector);
      this.schedule(data.obras.some(o => o.trabajo && this.active(o.trabajo)));
    } catch (e) { this.error.set(e instanceof Error ? e.message : 'No se pudieron leer las obras.'); }
    finally { this.loaded.set(true); }
  }
  openList() {
    this.detail.set(null); this.creating.set(false); this.zoneCam.set(null); this.confirmDelete.set(false);
    history.replaceState(null, '', '#obras');
    void this.loadList();
  }
  async openObra(slug: string) {
    this.creating.set(false); this.confirmDelete.set(false);
    history.replaceState(null, '', '#obras/' + slug);
    await this.run(() => this.refreshDetail(slug));
  }
  async refreshDetail(slug = this.detail()?.slug) {
    if (!slug) return;
    const data = await this.call<ObraDetail>('/api/obras/' + slug);
    this.detail.set(data); this.detector.set(data.detector);
    this.schedule(!!data.trabajo && this.active(data.trabajo));
  }
  startNew() {
    this.creating.set(true); this.folderCheck.set(null); this.driveCheck.set(null); this.name.set('');
    void this.go(null);
  }
  async go(path: string | null) {
    this.folderCheck.set(null);
    await this.run(async () => {
      this.browse.set(await this.call<Browse>('/api/obras/carpetas' + (path ? '?ruta=' + encodeURIComponent(path) : '')));
    });
  }
  async checkFolder(path: string) {
    await this.run(async () => {
      const result = await this.call<FolderCheck>('/api/obras/revisar-carpeta?ruta=' + encodeURIComponent(path));
      this.folderCheck.set(result);
      if (!this.name()) this.name.set(path.split('/').filter(Boolean).pop() || '');
    });
  }
  async checkDrive() {
    await this.run(async () => {
      this.driveCheck.set(await this.call<DriveCheck>('/api/obras/revisar-drive', { method: 'POST', body: JSON.stringify({ url: this.driveUrl() }) }));
    });
  }
  async create() {
    const origen = this.kind() === 'carpeta' ? { tipo: 'carpeta', ruta: this.folderCheck()?.path } : { tipo: 'drive', url: this.driveUrl() };
    await this.run(async () => {
      const obra = await this.call<ObraDetail>('/api/obras', { method: 'POST', body: JSON.stringify({ nombre: this.name().trim(), origen }) });
      this.creating.set(false);
      history.replaceState(null, '', '#obras/' + obra.slug);
      this.detail.set(obra);
      this.schedule(true);
    });
  }
  private async put(slug: string, body: object) {
    await this.run(async () => {
      this.detail.set(await this.call<ObraDetail>('/api/obras/' + slug, { method: 'PUT', body: JSON.stringify(body) }));
    });
  }
  setRotation(cam: Camera, upsideDown: boolean) { void this.put(this.detail()!.slug, { rotaciones: { [cam.id]: upsideDown ? 180 : 0 } }); }
  setFrequency(minutes: number) { void this.put(this.detail()!.slug, { cada_minutos: minutes }); }
  async analyze(slug: string) {
    await this.run(async () => {
      await this.call('/api/obras/' + slug + '/analizar', { method: 'POST' });
      await this.refreshDetail(slug);
    });
  }
  async cancel(slug: string) {
    await this.run(async () => { await this.call('/api/obras/' + slug + '/cancelar', { method: 'POST' }); });
  }
  async remove(slug: string) {
    await this.run(async () => {
      await this.call('/api/obras/' + slug, { method: 'DELETE' });
      this.openList();
    });
  }
  editZone(cam: Camera) { this.zoneCam.set(cam); this.zoneForAll.set(false); this.points.set(cam.zone ? cam.zone.map(p => [...p]) : []); }
  addPoint(event: MouseEvent) {
    const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
    const x = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
    const y = Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height));
    if (this.points().length < 60) this.points.set([...this.points(), [Math.round(x * 1e4) / 1e4, Math.round(y * 1e4) / 1e4]]);
  }
  sameRotation(cam: Camera) { return this.detail()?.camaras.filter(o => this.rotation(o) === this.rotation(cam)).length ?? 0; }
  undoPoint() { this.points.set(this.points().slice(0, -1)); }
  async saveZone(slug: string, cam: Camera) {
    const zonas: Record<string, number[][] | null> = {};
    for (const other of this.detail()!.camaras) zonas[other.id] = other.zone;
    const zone = this.points().length >= 3 ? this.points() : null;
    // Misma cámara en varias carpetas (una por día): se dibuja una vez y vale para todas las que giran igual.
    for (const other of this.detail()!.camaras) {
      if (other.id === cam.id || (this.zoneForAll() && this.rotation(other) === this.rotation(cam))) zonas[other.id] = zone;
    }
    await this.run(async () => {
      this.detail.set(await this.call<ObraDetail>('/api/obras/' + slug + '/zonas', { method: 'PUT', body: JSON.stringify({ zonas }) }));
      this.zoneCam.set(null); this.zoneForAll.set(false);
      this.schedule(true);
    });
  }
}
