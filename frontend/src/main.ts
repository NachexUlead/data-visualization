import { Component, computed, effect, HostListener, OnDestroy, signal, ViewChild } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { ImagePanel, Entry, Detection, PassingVehicle, FILTER_LABELS } from './image-panel.component';
import { DragaSearch } from './draga-search.component';
import { ActivityTimeline } from './activity-timeline.component';
import { HeatmapView } from './heatmap.component';
import { TimelapseExport } from './timelapse.component';
import { CompareViewPanel } from './compare-view.component';
import { ReviewQueue } from './review-queue.component';
import { ObrasPage } from './obras.component';
import { UnitsView } from './units.component';

interface DetectionResult { processed_at: string | null; boxes: Detection[]; view_id?: string | null; passing_vehicles?: PassingVehicle[]; }
interface FilterView { id: string; description: string; zone: number[][] | null; }
interface Filters { configured: boolean; error?: string; views?: FilterView[]; summary?: Record<string, Record<string, number>>; passing_vehicles_layer?: { photos: number } | null; }
interface TimelineState {
  pilot_available?: boolean;
  obras_available?: boolean;
  obra_name?: string | null;
  inventory: {
    status: string; entries: Entry[]; scope?: string; source_name?: string;
    source_url?: string; capture_timezone_assumed?: string;
  };
  detection: {
    parameters: { weights_name?: string; class?: string; classes?: string[]; confidence?: number; rotation?: number; };
    processed_at: string | null; images: Record<string, DetectionResult>; filters?: Filters | null;
  } | null;
  sample_error: string | null;
}

@Component({
  selector: 'app-root', standalone: true, imports: [ImagePanel, DragaSearch, ActivityTimeline, HeatmapView, TimelapseExport, CompareViewPanel, ReviewQueue, ObrasPage, UnitsView],
  template: `
    <div class="shell" [class.nav-open]="menuOpen()">
      <aside class="side" aria-label="Navegación">
        <div class="side-top">
          <a class="brand" href="/" aria-label="Obra en el Tiempo, inicio"><span class="brand-mark" aria-hidden="true"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.5"/><path d="M12 6.5V12h5"/></svg></span><span>Obra en el Tiempo</span></a>
          <button class="menu-toggle" (click)="menuOpen.set(!menuOpen())" [attr.aria-expanded]="menuOpen()" aria-controls="side-nav">{{menuOpen() ? 'Cerrar' : 'Menú'}}</button>
        </div>
        <div class="side-body" id="side-nav">
          @if (!obrasPage()) {
            <p class="side-label">{{collectionName()}}</p>
            <nav class="sections" aria-label="Secciones">
              <a [href]="here + '#fotos'" (click)="nav($event, 'fotos')" [attr.aria-current]="!review() && active()==='fotos' ? 'page' : null"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 16 5-5 4 4 3-3 6 6"/></svg>Fotos</a>
              <a [href]="here + '#analisis'" (click)="nav($event, 'analisis')" [attr.aria-current]="!review() && active()==='analisis' ? 'page' : null"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/></svg>Análisis</a>
              <a [href]="here + '#comparar'" (click)="nav($event, 'comparar')" [attr.aria-current]="!review() && active()==='comparar' ? 'page' : null"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M12 3v18"/></svg>Comparar</a>
              <a [href]="here + '#unidades'" (click)="nav($event, 'unidades')" [attr.aria-current]="!review() && active()==='unidades' ? 'page' : null"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 17h11l3-5h3v5h1M6 17v-4h6l2 4M7 20a2 2 0 1 0 0-.1M16 20a2 2 0 1 0 0-.1"/></svg>Unidades</a>
              <a [href]="here + '#exportar'" (click)="nav($event, 'exportar')" [attr.aria-current]="!review() && active()==='exportar' ? 'page' : null"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11m-5-5 5 5 5-5M4 20h16"/></svg>Video e informe</a>
              @if (isMachinery) {<a [href]="here + '#revision'" (click)="menuOpen.set(false)" [attr.aria-current]="review() ? 'page' : null"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m4 12 5 5L20 6"/></svg>Revisión</a>}
            </nav>
          }
          <p class="side-label">Colecciones</p>
          <nav class="collections" aria-label="Colecciones">
            <a href="/" [attr.aria-current]="isMachinery || obraSlug || obrasPage() ? null : 'page'">Obra principal</a>
            @if (isMachinery || state()?.pilot_available) {<a href="/maquinaria/" [attr.aria-current]="isMachinery ? 'page' : null">Maquinaria</a>}
            @if (obraSlug) {<a [href]="'/obras/' + obraSlug + '/'" aria-current="page">{{state()?.obra_name || 'Obra nueva'}}</a>}
            <a href="/#obras" (click)="openObras($event)" [attr.aria-current]="obrasPage() ? 'page' : null">Todas las obras</a>
          </nav>
          <a class="side-cta" href="/#obras" (click)="openObras($event)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>Analizar una carpeta</a>
          @if (state()?.detection; as d) {<p class="side-model">Modelo: {{d.parameters.weights_name || 'configurado'}}<br>Umbral {{d.parameters.confidence ?? '—'}}</p>}
        </div>
      </aside>
      <main>
      @if (obrasPage()) {<obras-page/>} @else if (review()) {<review-queue [apiBase]="apiBase"/>} @else {
      @if (error()) {<div class="error" role="alert">{{error()}} <button (click)="reload()" [disabled]="loading()">Reintentar</button></div>}
      @if (loading()) {<div class="empty" role="status">Cargando fotografías…</div>}
      @if (!loading() && state(); as s) {
        <header class="page-head">
          <div>
            <p class="crumb">{{sectionTitle()}}</p>
            <h1>{{s.obra_name || s.inventory.source_name || 'Fotografías de la obra'}}</h1>
            @if (entries().length) {<p class="facts"><span>{{entries().length}} capturas</span><span>{{dates().length}} fechas</span>@if (entries().length) {<span>{{formatDate(dates()[0])}} a {{formatDate(dates()[dates().length-1])}}</span>}@if (s.inventory.scope==='partial_selection') {<span>Selección parcial</span>}<span [class.ok]="!!s.detection">{{s.detection ? 'Detección lista' : 'Sin detección todavía'}}</span></p>}
          </div>
          @if (active()==='fotos' && entries().length) {
            <label class="day-pick">Fecha<select aria-label="Fecha" (change)="changeDay(value($event))"><option value="" [selected]="day()===''">Todas las fechas</option>@for (date of dates(); track date) {<option [value]="date" [selected]="day()===date">{{date==='undated' ? 'Sin fecha' : formatDate(date)}}</option>}</select></label>
          }
        </header>
        @if (entries().length) {
          @if (active()==='fotos') {
          @if (current(); as e) {
            <section class="viewer" aria-label="Evolución de la obra">
              <div class="viewer-stage">
                @for (capture of [e]; track capture.id) {
                  <image-panel [entry]="capture" [apiBase]="apiBase" [detections]="boxes()" [showDetections]="showDetections()" [rotation]="rotation()" [zone]="showFiltered() ? zone() : null" [vehicles]="showVehicles() ? vehicles() : []" (imageReady)="onImageReady(capture.id,$event)"/>
                }
                <div class="playback" aria-label="Controles de reproducción">
                  <button class="primary play" (click)="togglePlayback()" [disabled]="filtered().length<2 || imageFailed()" [attr.aria-label]="playing() ? 'Pausar secuencia' : 'Reproducir secuencia'">{{playing() ? 'Ⅱ Pausar' : '▶ Reproducir'}}</button>
                  <button (click)="step(-1)" [disabled]="index()===0" aria-label="Captura anterior">←</button>
                  <button (click)="step(1)" [disabled]="index()>=filtered().length-1" aria-label="Captura siguiente">→</button>
                  <label class="timeline-label"><span class="sr-only">Línea de tiempo</span><input type="range" aria-label="Recorrer capturas" min="0" [max]="filtered().length-1" [value]="index()" (input)="seek(+value($event))" [disabled]="filtered().length<2"></label>
                  <span class="counter">{{index()+1}} / {{filtered().length}}</span>
                </div>
                <p class="playback-status" aria-live="polite">{{playbackStatus()}}</p>
              </div>
              <div class="viewer-side">
                <div class="viewer-heading"><span class="crumb">Captura {{index()+1}} de {{filtered().length}}</span><h2>{{formatDate(e.captured_date)}}</h2><span class="capture-time">{{e.captured_at?.slice(11,19) || 'Sin hora'}}<small>Fecha y hora inferidas del nombre</small></span></div>
                @if (dragas().length) {
                  <button type="button" class="primary same-button" (click)="askSame()">¿Es la misma máquina?</button>
                }
                <div class="detect-summary" [class.has]="boxes().length">
                  @if (!processed()) {<strong>Sin detección</strong><span>Esta captura aún no tiene detección procesada.</span>}
                  @else if (!boxes().length) {<strong>Nada detectado</strong><span>El modelo no detectó {{targetLabel()}} con el umbral configurado.</span>}
                  @else {<strong>{{boxes().length}} {{boxes().length===1 ? 'detección' : 'detecciones'}} en esta captura</strong><span>{{classCounts()}}</span>}
                </div>
                <p class="detection-status" role="status">
                  @if (hidden().length) {
                    <span class="filter-note">{{hidden().length===1 ? 'Una detección filtrada' : hidden().length + ' detecciones filtradas'}} ({{hiddenSummary()}}).@if (!showFiltered()) { Activa «Ver también lo filtrado» para verlas.}</span>
                    @if (showFiltered()) {<ul class="filter-reasons">@for (d of hidden(); track d.id) {<li><strong>{{pluralClass(d.class, 1)}} {{(d.score*100).toFixed(0)}}%:</strong> {{d.filter?.reason}}</li>}</ul>}
                  }
                  @if (processed()) {<span>La puntuación expresa confianza del modelo; puede haber errores u omisiones.</span>}
                </p>
                <div class="view-checks">
                  <label class="check"><input type="checkbox" [checked]="showDetections()" (change)="showDetections.set(checked($event))"> Mostrar detecciones</label>
                  @if (filtersOn()) {<label class="check"><input type="checkbox" [checked]="showFiltered()" (change)="showFiltered.set(checked($event))"> Ver también lo filtrado</label>}
                  @if (vehicleLayer()) {<label class="check"><input type="checkbox" [checked]="showVehicles()" (change)="showVehicles.set(checked($event))"> Vehículos de paso</label>}
                </div>
                <div class="view-buttons">
                  @if (entries().length>1) {<button class="subtle" (click)="compareFrom(e.id)">Comparar con otra fecha</button>}
                  <button class="subtle" [attr.aria-pressed]="rotation()===180" (click)="rotation.set(rotation()===180 ? 0 : 180)">Girar vista 180°</button>
                </div>
                <label class="speed">Ritmo de reproducción<select aria-label="Ritmo" (change)="changeInterval(+value($event))"><option value="800" [selected]="interval()===800">Rápido · 0,8 s</option><option value="1500" [selected]="interval()===1500">Normal · 1,5 s</option><option value="3000" [selected]="interval()===3000">Pausado · 3 s</option></select></label>
              </div>
            </section>
            @if (dragas().length) {
              @for (capture of [e]; track capture.id) {
                <section class="panel">
                  <draga-search #same [apiBase]="apiBase" [imageId]="capture.id" [dragas]="dragas()"
                    (searching)="pause()" (openPhoto)="openCapture($event)"/>
                </section>
              }
            }
            <section class="filmstrip" aria-label="Capturas de la secuencia">@for (item of filtered(); track item.id; let i=$index) {
              <button [class.selected]="i===index()" [attr.aria-pressed]="i===index()" (click)="seek(i)" [attr.aria-label]="'Ver captura '+(i+1)+': '+item.path"><img loading="lazy" [class.rotated]="rotation()===180" [src]="apiBase+'/images/'+item.id+'/preview'" alt=""><span>{{formatDate(item.captured_date)}}</span><small>{{item.captured_at?.slice(11,19) || 'Sin hora'}}</small></button>
            }</section>
          }
          }
          @if (active()==='unidades') {
            @if (s.detection) {<units-view [apiBase]="apiBase" (openPhoto)="showPhoto($event)"/>}
            @else {<section class="empty"><h2>Estas fotos todavía no tienen detección.</h2><p>Analízalas para ver qué máquinas hay y cuándo estuvieron.</p><p><a class="button-link primary" href="/#obras" (click)="openObras($event)">Analizar una carpeta</a></p></section>}
          }
          @if (active()==='comparar') {
            @if (entries().length>1) {<compare-view #compare [apiBase]="apiBase" [entries]="entries()" [images]="s.detection?.images ?? null" [views]="s.detection?.filters?.views ?? []" [defaultRotation]="rotation()" (openPhoto)="showPhoto($event)"/>}
            @else {<section class="empty"><h2>Hace falta más de una foto para comparar.</h2></section>}
          }
          @if (active()==='analisis' || active()==='exportar') {
            @if (s.detection) {
              @if (active()==='analisis') {
                <activity-timeline [apiBase]="apiBase" (openDay)="showDay($event)" (openPhoto)="showPhoto($event)"/>
                <heatmap-view [apiBase]="apiBase" (openPhoto)="showPhoto($event)"/>
              } @else {
                @if (entries().length>1) {<timelapse-export [apiBase]="apiBase"/>}
                <section class="panel export-report"><div><h2>Informe semanal</h2><p>Una página por semana con horas de draga, vagonetas, fotos recibidas y alertas de cámara. Se abre lista para imprimir o guardar en PDF.</p></div><a class="button-link primary" [href]="apiBase + '/weekly-report.html'" target="_blank" rel="noopener">Abrir informe semanal</a></section>
              }
            } @else {
              <section class="empty"><h2>Estas fotos todavía no tienen detección.</h2><p>Analízalas para ver la línea de tiempo, el mapa de calor, el video y el informe.</p><p><a class="button-link primary" href="/#obras" (click)="openObras($event)">Analizar una carpeta</a></p></section>
            }
          }
          @if (s.detection?.filters?.error) {<p class="notice" role="alert">El filtro de detecciones no se aplicó: {{s.detection?.filters?.error}}</p>}
          @if (s.sample_error) {<p class="notice">Las detecciones necesitan actualizarse porque cambió la selección de fotografías.</p>}
          <footer>
            @if (s.detection; as d) {<span>Detección: {{d.parameters.weights_name || 'modelo configurado'}} · {{targetLabel(' y ')}} · umbral {{d.parameters.confidence ?? 'no registrado'}}.</span>}
            <span>La reproducción recorre las fotografías disponibles; el intervalo real entre capturas puede variar.</span>
            @if (s.inventory.source_url) {<a [href]="s.inventory.source_url" target="_blank" rel="noopener">Ver carpeta de origen ↗</a>}
          </footer>
        } @else {<section class="empty"><h2>Aún no hay fotografías disponibles.</h2><p>La secuencia aparecerá cuando se configure e incorpore una colección real.</p>@if (s.obras_available && !obraSlug) {<p><a class="button-link primary" href="/#obras" (click)="openObras($event)">Analizar una carpeta de fotos</a></p>} @else if (obraSlug) {<p>Esta obra todavía no tiene fotos analizadas. <a [href]="'/#obras/' + obraSlug">Ver el avance</a></p>}<button (click)="reload()">Actualizar</button></section>}
      }
      }
      </main>
    </div>
  `,
})
export class App implements OnDestroy {
  readonly isMachinery = window.location.pathname.startsWith('/maquinaria/');
  /** Obra creada desde la página: /obras/<obra>/ usa su propia API con las mismas pantallas. */
  readonly obraSlug = window.location.pathname.match(/^\/obras\/([a-z0-9-]+)\//)?.[1] ?? null;
  readonly apiBase = this.isMachinery ? '/maquinaria/api' : this.obraSlug ? `/obras/${this.obraSlug}/api` : '/api';
  obrasPage = signal(!this.isMachinery && !this.obraSlug && window.location.hash.startsWith('#obras'));
  state = signal<TimelineState | null>(null);
  loading = signal(true); error = signal(''); day = signal(''); index = signal(0);
  playing = signal(false); interval = signal(1500); showDetections = signal(true); rotation = signal(0);
  showFiltered = signal(false);
  showVehicles = signal(false);
  review = signal(window.location.hash === '#revision');
  /** Sección visible dentro de una colección; vive en el hash para poder enlazarla. */
  active = signal<Section>(sectionFromHash(window.location.hash));
  menuOpen = signal(false);
  /** Ruta de la colección: con <base href="/">, un «#seccion» suelto llevaría a la raíz. */
  readonly here = window.location.pathname;
  collectionName = computed(() => this.isMachinery ? 'Maquinaria' : this.obraSlug ? (this.state()?.obra_name || 'Obra') : 'Obra principal');
  sectionTitle = computed(() => ({fotos: 'Fotos', analisis: 'Análisis', comparar: 'Comparar fechas', unidades: 'Unidades', exportar: 'Video e informe'})[this.active()]);
  private pendingCompare: string | null = null;
  imageLoaded = signal(false); imageFailed = signal(false);
  private timer: ReturnType<typeof setTimeout> | undefined;
  private orientationInitialized = false;
  entries = computed(() => [...(this.state()?.inventory.entries || [])].sort((a,b) => (a.captured_at || a.captured_date || '~').localeCompare(b.captured_at || b.captured_date || '~') || a.path.localeCompare(b.path) || a.id.localeCompare(b.id)));
  dates = computed(() => [...new Set(this.entries().map(e => e.captured_date || 'undated'))].sort());
  filtered = computed(() => this.entries().filter(e => !this.day() || (e.captured_date || 'undated') === this.day()));
  current = computed(() => this.filtered()[this.index()] || null);
  processed = computed(() => !!this.state()?.detection?.images[this.current()?.id || '']);
  allBoxes = computed(() => this.state()?.detection?.images[this.current()?.id || '']?.boxes || []);
  vehicleLayer = computed(() => !!this.state()?.detection?.filters?.passing_vehicles_layer);
  vehicles = computed(() => this.state()?.detection?.images[this.current()?.id || '']?.passing_vehicles || []);
  filtersOn = computed(() => !!this.state()?.detection?.filters?.configured);
  hidden = computed(() => this.allBoxes().filter(box => box.filter && box.filter.status !== 'kept'));
  boxes = computed(() => this.showFiltered() ? this.allBoxes() : this.allBoxes().filter(box => !box.filter || box.filter.status === 'kept'));
  zone = computed(() => {
    const detection = this.state()?.detection;
    const view = detection?.images[this.current()?.id || '']?.view_id;
    return detection?.filters?.views?.find(v => v.id === view)?.zone ?? null;
  });
  hiddenSummary = computed(() => {
    const counts: Record<string, number> = {};
    for (const box of this.hidden()) counts[box.filter!.status] = (counts[box.filter!.status] || 0) + 1;
    return Object.entries(counts).map(([status, n]) => `${FILTER_LABELS[status] || status}: ${n}`).join(', ');
  });
  dragas = computed(() => this.boxes().filter(box => box.class === 'draga'));
  targetClasses = computed(() => {
    const parameters = this.state()?.detection?.parameters;
    return parameters?.classes ?? (parameters?.class ? [parameters.class] : []);
  });
  targetLabel(separator = ' ni ') {
    return this.targetClasses().map(name => this.pluralClass(name)).join(separator) || 'objetos';
  }
  classCounts = computed(() => this.targetClasses().flatMap(name => {
    const count = this.boxes().filter(box => box.class === name).length;
    return count ? [count + ' ' + this.pluralClass(name, count)] : [];
  }).join(' · '));
  pluralClass(name: string, count = 2) {
    const labels: Record<string, [string, string]> = {
      car: ['carro', 'carros'], truck: ['camión', 'camiones'], bus: ['autobús', 'autobuses'],
      vagoneta: ['vagoneta', 'vagonetas'], draga: ['draga', 'dragas'],
    };
    return labels[name]?.[count === 1 ? 0 : 1] ?? name;
  }
  playbackStatus = computed(() => this.imageFailed() ? 'Reproducción detenida: no se pudo cargar esta fotografía.' : !this.imageLoaded() ? 'Cargando captura…' : this.playing() ? 'Reproduciendo. Cada captura se carga antes de avanzar.' : this.index()===this.filtered().length-1 && this.filtered().length>1 ? 'Fin de la secuencia. Puedes volver a reproducirla.' : 'Secuencia en pausa.');
  @ViewChild('compare') compare?: CompareViewPanel;
  @ViewChild('same') same?: DragaSearch;
  /** Botón del panel de la foto: busca la primera draga y lleva a la respuesta. */
  askSame() {
    const first = this.dragas()[0];
    if (!first || !this.same) return;
    this.pause();
    void this.same.search(first.id);
    document.getElementById('misma-maquina')?.scrollIntoView({behavior: 'smooth', block: 'start'});
  }
  constructor() {
    if (!this.obrasPage()) void this.reload(); else this.loading.set(false);
    // El panel de comparar existe solo en su sección: se abre con la foto pedida cuando aparece.
    effect(() => {
      if (this.active() !== 'comparar' || !this.pendingCompare || !this.state()) return;
      const id = this.pendingCompare;
      const tryOpen = (left: number) => {
        if (this.compare) {this.compare.openWith(id); this.pendingCompare = null;}
        else if (left > 0) setTimeout(() => tryOpen(left - 1), 30);
      };
      setTimeout(() => tryOpen(20));
    });
  }
  compareFrom(id: string) {
    this.pause();
    this.pendingCompare = id;
    this.go('comparar');
  }
  nav(event: MouseEvent, section: Section) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.button !== 0) return;
    event.preventDefault(); this.pause(); this.go(section);
  }
  /** Cambia de sección sin recargar; el hash queda para compartir el enlace. */
  go(section: Section) {
    if (this.active() !== section || window.location.hash !== '#' + section) history.pushState(null, '', this.here + '#' + section);
    this.active.set(section); this.review.set(false); this.menuOpen.set(false);
    window.scrollTo({top: 0});
  }
  value(event: Event) { return (event.target as HTMLInputElement).value; }
  checked(event: Event) { return (event.target as HTMLInputElement).checked; }
  formatDate(date: string | null) { if (!date || date==='undated') return 'Sin fecha'; const [year,month,day] = date.split('-'); return `${day}/${month}/${year}`; }
  async reload() {
    this.pause(); this.loading.set(true); this.error.set(''); this.state.set(null);
    try {
      const response = await fetch(this.apiBase+'/timeline', {cache:'no-store'});
      if (!response.ok) throw new Error('No se pudo consultar el archivo fotográfico.');
      const state: TimelineState = await response.json();
      this.resetImage(); this.index.set(0); this.day.set('');
      if (!this.orientationInitialized) {this.rotation.set(state.detection?.parameters.rotation===180 ? 180 : 0); this.orientationInitialized = true;}
      this.state.set(state);
    } catch {this.error.set('No se pudieron cargar las fotografías. Revisa la conexión e inténtalo de nuevo.');}
    finally {this.loading.set(false);}
  }
  private clearTimer() {if (this.timer!==undefined) clearTimeout(this.timer); this.timer = undefined;}
  private resetImage() {this.clearTimer(); this.imageLoaded.set(false); this.imageFailed.set(false);}
  pause() {this.clearTimer(); this.playing.set(false);}
  seek(index: number) {this.pause(); this.moveTo(index);}
  openCapture(id: string) {
    const index = this.entries().findIndex(entry => entry.id === id);
    if (index < 0) return;
    this.pause();
    this.resetImage();
    this.day.set('');
    this.index.set(index);
  }
  showDay(day: string) {this.changeDay(day); this.go('fotos');}
  showPhoto(id: string) {
    const entry = this.entries().find(e => e.id === id);
    if (!entry) return;
    this.changeDay(entry.captured_date || 'undated');
    const index = this.filtered().findIndex(e => e.id === id);
    if (index > 0) {this.resetImage(); this.index.set(index);}
    this.go('fotos');
  }
  private moveTo(index: number) {
    const next = Math.max(0, Math.min(this.filtered().length-1,index));
    if (next===this.index()) return;
    this.resetImage(); this.index.set(next);
  }
  step(delta: number) {this.seek(this.index()+delta);}
  changeDay(day: string) {
    const previous = this.current()?.id;
    this.pause(); this.day.set(day); this.index.set(0);
    if (this.current()?.id!==previous) this.resetImage();
  }
  changeInterval(value: number) {this.interval.set(value); this.schedule();}
  togglePlayback() {
    if (this.playing()) {this.pause(); return;}
    if (this.filtered().length<2 || this.imageFailed()) return;
    if (this.index()===this.filtered().length-1) this.moveTo(0);
    this.playing.set(true); this.schedule();
  }
  onImageReady(id: string, success: boolean | null) {
    if (id!==this.current()?.id) return;
    this.imageLoaded.set(success===true); this.imageFailed.set(success===false);
    if (success!==true) this.pause(); else this.schedule();
  }
  private schedule() {
    this.clearTimer();
    if (!this.playing() || !this.imageLoaded()) return;
    if (this.index()>=this.filtered().length-1) {this.pause(); return;}
    this.timer = setTimeout(() => {this.timer=undefined; this.moveTo(this.index()+1);}, this.interval());
  }
  @HostListener('window:hashchange') onHashChange() {
    this.pause(); this.review.set(window.location.hash === '#revision');
    this.active.set(sectionFromHash(window.location.hash)); this.menuOpen.set(false);
    const obras = !this.isMachinery && !this.obraSlug && window.location.hash.startsWith('#obras');
    if (obras !== this.obrasPage()) {this.obrasPage.set(obras); if (!obras) void this.reload();}
  }
  openObras(event: Event) {
    // En la página principal se abre sin recargar; desde otra colección, el enlace navega normal.
    if (this.isMachinery || this.obraSlug) return;
    event.preventDefault(); this.pause(); history.pushState(null, '', '/#obras'); this.obrasPage.set(true);
  }
  @HostListener('document:visibilitychange') onVisibilityChange() {if (document.hidden) this.pause();}
  ngOnDestroy() {this.pause();}
}

type Section = 'fotos' | 'analisis' | 'comparar' | 'unidades' | 'exportar';
function sectionFromHash(hash: string): Section {
  if (hash.startsWith('#analisis')) return 'analisis';
  if (hash.startsWith('#comparar')) return 'comparar';
  if (hash.startsWith('#exportar')) return 'exportar';
  if (hash.startsWith('#unidades')) return 'unidades';
  return 'fotos';
}

bootstrapApplication(App).catch(console.error);
