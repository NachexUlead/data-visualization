import { Component, computed, effect, HostListener, OnDestroy, signal, ViewChild, ElementRef } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { ImagePanel, Entry, Detection, FILTER_LABELS } from './image-panel.component';
import { DragaSearch } from './draga-search.component';
import { CompareViewPanel } from './compare-view.component';
import { UnitsView } from './units.component';

interface DetectionResult { processed_at: string | null; boxes: Detection[]; view_id?: string | null; }
interface FilterView { id: string; description: string; zone: number[][] | null; }
interface Filters { configured: boolean; error?: string; views?: FilterView[]; summary?: Record<string, Record<string, number>>; }
interface TimelineState {
  machinery_available?: boolean;
  obra_name?: string | null;
  inventory: {
    status: string; entries: Entry[]; scope?: string; source_name?: string;
    source_url?: string; capture_timezone_assumed?: string;
  };
  detection: {
    parameters: { weights_name?: string; class?: string; classes?: string[]; confidence?: number; rotation?: number; };
    processed_at: string | null; images: Record<string, DetectionResult>; filters?: Filters | null;
  } | null;
  capture_views?: Record<string, string>;
  sample_error: string | null;
}

@Component({
  selector: 'app-root', standalone: true, imports: [ImagePanel, DragaSearch, CompareViewPanel, UnitsView],
  template: `
    <div class="shell" [class.nav-open]="menuOpen()">
      <aside class="side" aria-label="Navegación">
        <div class="side-top">
          <a class="brand" href="/" aria-label="Obra en el Tiempo, inicio"><span class="brand-mark" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M3 19h10m-9-3h8l2 3H2zM7 16v-5h5l2 5M12 11l4-7 5 7-2 5m0 0h4v3h-5z"/></svg></span><span>Obra en el Tiempo</span></a>
          <button class="menu-toggle" (click)="menuOpen.set(!menuOpen())" [attr.aria-expanded]="menuOpen()" aria-controls="side-nav">{{menuOpen() ? 'Cerrar' : 'Menú'}}</button>
        </div>
        <div class="side-body" id="side-nav">
          <nav class="sections" aria-label="Secciones">
            <a href="/#fotos" (click)="nav($event, 'fotos')" [attr.aria-current]="active()==='fotos' ? 'page' : null">Detección de maquinaria</a>
            <a [href]="here + '#comparar'" (click)="nav($event, 'comparar')" [attr.aria-current]="active()==='comparar' ? 'page' : null">Visualización temporal</a>
          </nav>
          @if (hasMachinery() ? state()?.detection : null; as d) {<p class="side-model">Modelo: {{d.parameters.weights_name || 'configurado'}}<br>Umbral {{d.parameters.confidence ?? '—'}}</p>}
        </div>
      </aside>
      <main>
      @if (active()==='fotos' && entries().length && !loading()) {
        <section class="hero-observatory">
          <img class="hero-photo" src="assets/hero-construction.webp" alt="Escena ilustrativa generada con IA: draga cargando una vagoneta">
          <div class="hero-dust" aria-hidden="true"><i></i><i></i><i></i></div>
          <div class="hero-copy"><p class="hero-kicker">OBSERVATORIO VISUAL / 01</p><h1>La maquinaria<br>en el <em>tiempo.</em></h1><p>Detección e identificación de dragas y vagonetas a partir de fotografías de obra.</p><div class="hero-actions"><button class="primary" (click)="scrollToExplorer()">Explorar maquinaria ↓</button><button (click)="go('comparar')">Visualización temporal ↗</button></div></div>
        </section>
        <section #metricsPanel class="observatory-metrics" [class.metrics-visible]="metricsVisible()" aria-label="Resumen de la colección">
<div class="metric-tile"><svg class="metric-ring" viewBox="0 0 100 100" aria-hidden="true"><circle class="metric-track" cx="50" cy="50" r="43"/><circle class="metric-progress" cx="50" cy="50" r="43" pathLength="100" [style.--ring-fill]="(entries().length ? 100 : 0)"/><text x="50" y="54">{{(entries().length ? 100 : 0)}}%</text></svg><section class="metric-copy"><strong>{{entries().length}}</strong><span>Fotografías</span><small>Total de la colección</small></section></div>
<div class="metric-tile"><svg class="metric-ring" viewBox="0 0 100 100" aria-hidden="true"><circle class="metric-track" cx="50" cy="50" r="43"/><circle class="metric-progress" cx="50" cy="50" r="43" pathLength="100" [style.--ring-fill]="metricPercent(totalClass('draga'), totalClass('draga') + totalClass('vagoneta'))"/><text x="50" y="54">{{metricPercent(totalClass('draga'), totalClass('draga') + totalClass('vagoneta'))}}%</text></svg><section class="metric-copy"><strong>{{totalClass('draga')}}</strong><span>Detecciones de dragas</span><small>De las detecciones</small></section></div>
<div class="metric-tile"><svg class="metric-ring" viewBox="0 0 100 100" aria-hidden="true"><circle class="metric-track" cx="50" cy="50" r="43"/><circle class="metric-progress" cx="50" cy="50" r="43" pathLength="100" [style.--ring-fill]="metricPercent(totalClass('vagoneta'), totalClass('draga') + totalClass('vagoneta'))"/><text x="50" y="54">{{metricPercent(totalClass('vagoneta'), totalClass('draga') + totalClass('vagoneta'))}}%</text></svg><section class="metric-copy"><strong>{{totalClass('vagoneta')}}</strong><span>Detecciones de vagonetas</span><small>De las detecciones</small></section></div>
<div class="metric-tile"><svg class="metric-ring" viewBox="0 0 100 100" aria-hidden="true"><circle class="metric-track" cx="50" cy="50" r="43"/><circle class="metric-progress" cx="50" cy="50" r="43" pathLength="100" [style.--ring-fill]="metricPercent(photosWithMachinery(), entries().length)"/><text x="50" y="54">{{metricPercent(photosWithMachinery(), entries().length)}}%</text></svg><section class="metric-copy"><strong>{{photosWithMachinery()}}</strong><span>Fotos con maquinaria</span><small>De las fotografías</small></section></div>
</section>
      }
      @if (state() || active()==='comparar') {
        @let collection = state();
        @let inventory = collection?.inventory;
        <header class="page-head" id="explorador">
          <div>
            <p class="crumb">{{sectionTitle()}}</p>
            <h1>{{active()==='fotos' ? 'Explorador de maquinaria' : (collection?.obra_name || inventory?.source_name || 'Fotografías de la obra')}}</h1>
            @if (entries().length) {<p class="facts"><span>{{entries().length}} capturas</span><span>{{dates().includes('undated') ? dates().length-1 : dates().length}} fechas</span>@if (inventory?.scope==='partial_selection') {<span>Selección parcial</span>}@if (active()==='fotos' && hasMachinery()) {<span class="ok">Detección de maquinaria lista</span>}</p>}
          </div>
          @if (active()==='comparar') {
            <label class="collection-picker">Cambiar de obra
              <select (change)="changeCollection(value($event))">
                @for (option of collections(); track option.url) {
                  <option [value]="option.url" [selected]="here===option.url">{{option.label}}</option>
                }
              </select>
            </label>
          } @else if (dates().length > 1) {
            <div class="view-buttons" role="group" aria-label="Filtrar capturas por fecha">
              <button (click)="changeDay('')" [attr.aria-pressed]="!day()">Todas las fechas</button>
              @for (date of dates(); track date) {
                <button (click)="changeDay(date)" [attr.aria-pressed]="day()===date">{{formatDate(date)}}</button>
              }
            </div>
          }
        </header>
      }
      @if (error()) {<div class="error" role="alert">{{error()}} <button (click)="reload()" [disabled]="loading()">Reintentar</button></div>}
      @if (loading()) {<div class="empty" role="status">Cargando fotografías…</div>}
      @if (!loading() && state(); as s) {
        @if (entries().length) {
          @if (active()==='fotos') {
          <section class="visual-archive" aria-label="Archivo visual">
            <aside class="archive-filters"><p class="crumb">Filtrar colección</p><label>Tipo de maquinaria<select [value]="galleryClass()" (change)="galleryClass.set(value($event))"><option value="">Todas</option><option value="draga">Dragas</option><option value="vagoneta">Vagonetas</option></select></label><label>Confianza mínima · {{galleryConfidence()}}%<input type="range" min="0" max="100" step="5" [value]="galleryConfidence()" (input)="galleryConfidence.set(+value($event))"></label><button (click)="galleryClass.set(''); galleryConfidence.set(0)">Restablecer filtros</button></aside>
            <div class="archive-content"><div class="archive-toolbar"><span>{{galleryEntries().length}} fotografías</span><div class="view-buttons"><button [attr.aria-pressed]="!galleryOverlay()" (click)="galleryOverlay.set(false)">Originales</button><button [attr.aria-pressed]="galleryOverlay()" (click)="galleryOverlay.set(true)">Detecciones</button></div></div>
            <div class="archive-grid">@for (item of galleryEntries().slice(0,galleryLimit()); track item.id) {
              <button class="archive-card" [class.selected]="current()?.id===item.id" (click)="inspectGallery(item.id)"><div class="archive-image"><img loading="lazy" [src]="apiBase+'/images/'+item.id+'/preview'" [alt]="item.path"/>@if(galleryOverlay()){<svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true">@for (d of galleryBoxes(item); track d.id){<rect [attr.x]="d.box[0]*1000" [attr.y]="d.box[1]*1000" [attr.width]="(d.box[2]-d.box[0])*1000" [attr.height]="(d.box[3]-d.box[1])*1000" [class.truck]="d.class==='vagoneta'"/>}</svg>}</div><div class="archive-meta"><strong>{{item.path.split('/').pop()}}</strong><div class="archive-tags">@for(d of galleryBoxes(item); track d.id){<span [class.truck]="d.class==='vagoneta'">{{pluralClass(d.class,1)}} {{(d.score*100).toFixed(0)}}%</span>} @empty {<span>Sin detecciones coincidentes</span>}</div></div></button>
            } @empty {<p>No hay fotografías que coincidan con los filtros.</p>}</div>@if(galleryEntries().length>galleryLimit()){<button class="archive-more" (click)="galleryLimit.update(n=>n+12)">Ver más fotografías ↓</button>}</div>
          </section>
          <div id="inspector" class="inspector-heading"><p class="crumb">03 / INSPECCIÓN VISUAL</p><h2>Una mirada en detalle</h2></div>
          @if (current(); as e) {
            <section class="viewer" aria-label="Evolución de la obra">
              <div class="viewer-stage">
                @for (capture of [e]; track capture.id) {
                  <image-panel [entry]="capture" [apiBase]="apiBase" [detections]="boxes()" [showDetections]="showDetections()" [rotation]="rotation()" [zone]="showFiltered() ? zone() : null" (imageReady)="onImageReady(capture.id,$event)"/>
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
                <div class="viewer-heading"><span class="crumb">Captura {{index()+1}} de {{filtered().length}}</span><h2>{{e.captured_date ? formatDate(e.captured_date) : e.path.split('/').pop()}}</h2><span class="capture-time">{{e.captured_at?.slice(11,19) || 'Sin hora'}}<small>{{s.capture_views?.[e.id] || 'Cámara sin identificar'}}</small></span></div>
                @if (dragas().length) {
                  <button type="button" class="primary same-button" (click)="askSame()">¿Es la misma máquina?</button>
                }
                <div class="detect-summary" [class.has]="boxes().length">
                  @if (!hasMachinery() || !processed()) {<strong>Sin detección</strong><span>Esta captura aún no tiene detección procesada.</span>}
                  @else if (!boxes().length) {<strong>Nada detectado</strong><span>El modelo no detectó {{targetLabel()}} con el umbral configurado.</span>}
                  @else {<strong>{{boxes().length}} {{boxes().length===1 ? 'detección' : 'detecciones'}} en esta captura</strong><span>{{classCounts()}}</span>}
                </div>
                <p class="detection-status" role="status">
                  @if (hidden().length) {
                    <span class="filter-note">{{hidden().length===1 ? 'Una detección filtrada' : hidden().length + ' detecciones filtradas'}} ({{hiddenSummary()}}).@if (!showFiltered()) { Activa «Ver también lo filtrado» para verlas.}</span>
                    @if (showFiltered()) {<ul class="filter-reasons">@for (d of hidden(); track d.id) {<li><strong>{{pluralClass(d.class, 1)}} {{(d.score*100).toFixed(0)}}%:</strong> {{d.filter?.reason}}</li>}</ul>}
                  }
                  @if (hasMachinery() && processed()) {<span>La puntuación expresa confianza del modelo; puede haber errores u omisiones.</span>}
                </p>
                <div class="view-checks">
                  <label class="check"><input type="checkbox" [checked]="showDetections()" (change)="showDetections.set(checked($event))"> Mostrar detecciones</label>
                  @if (filtersOn()) {<label class="check"><input type="checkbox" [checked]="showFiltered()" (change)="showFiltered.set(checked($event))"> Ver también lo filtrado</label>}
                </div>
                <div class="view-buttons">
                  @if (entries().length>1) {<button class="subtle" (click)="compareFrom(e.id)">Comparar con otra fecha</button>}
                  <button class="subtle" [attr.aria-pressed]="rotation()===180" (click)="rotation.set(rotation()===180 ? 0 : 180)">Girar vista 180°</button>
                </div>
                <div class="view-buttons" role="group" aria-label="Ritmo de reproducción">
                  @for (option of playbackSpeeds; track option.ms) {
                    <button class="subtle" [attr.aria-pressed]="interval()===option.ms" (click)="changeInterval(option.ms)">{{option.name}}</button>
                  }
                </div>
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
          @if (active()==='fotos' && hasMachinery()) {
            <units-view [apiBase]="apiBase" (openPhoto)="openCapture($event)"/>
          }
          @if (active()==='comparar') {
            @if (entries().length>1) {<compare-view #compare [apiBase]="apiBase" [entries]="entries()" [images]="s.detection?.images ?? null" [views]="s.detection?.filters?.views ?? []" [captureViews]="s.capture_views ?? {}" [defaultRotation]="rotation()" (openPhoto)="showPhoto($event)"/>}
            @else {<section class="empty"><h2>Hace falta más de una foto para comparar.</h2></section>}
          }
          @if (s.detection?.filters?.error) {<p class="notice" role="alert">El filtro de detecciones no se aplicó: {{s.detection?.filters?.error}}</p>}
          @if (s.sample_error) {<p class="notice">Las detecciones necesitan actualizarse porque cambió la selección de fotografías.</p>}
          <footer>
            @if (hasMachinery() ? s.detection : null; as d) {<span>Detección: {{d.parameters.weights_name || 'modelo configurado'}} · {{targetLabel(' y ')}} · umbral {{d.parameters.confidence ?? 'no registrado'}}.</span>}
            <span>La reproducción recorre las fotografías disponibles; el intervalo real entre capturas puede variar.</span>
            @if (s.inventory.source_url) {<a [href]="s.inventory.source_url" target="_blank" rel="noopener">Ver carpeta de origen ↗</a>}
          </footer>
        } @else {<section class="empty"><h2>Aún no hay fotografías disponibles.</h2><button (click)="reload()">Actualizar</button></section>}
      }
      </main>
    </div>
  `,
})
export class App implements OnDestroy {
  /** Obra registrada: /obras/<obra>/ usa su propia API con las mismas pantallas. */
  readonly obraSlug = window.location.pathname.match(/^\/obras\/([a-z0-9-]+)\//)?.[1] ?? null;
  get usesMachineryCollection() {return new URLSearchParams(window.location.search).get('coleccion') === 'maquinaria';}
  get temporalApiBase() {return this.usesMachineryCollection ? '/api/deteccion' : this.obraSlug ? `/obras/${this.obraSlug}/api` : '/api';}
  temporalPhoto = false;
  get apiBase() {return this.active()==='comparar' || this.temporalPhoto ? this.temporalApiBase : '/api/deteccion';}

  state = signal<TimelineState | null>(null);
  loading = signal(true); error = signal(''); day = signal(''); index = signal(0);
  playing = signal(false); interval = signal(1500); showDetections = signal(true); rotation = signal(0);
  showFiltered = signal(false);
  /** Sección visible dentro de una colección; vive en el hash para poder enlazarla. */
  active = signal<Section>(sectionFromHash(window.location.hash));
  menuOpen = signal(false);
  /** Ruta de la colección: con <base href="/">, un «#seccion» suelto llevaría a la raíz. */
  get here() {return window.location.pathname + window.location.search;}
  sectionTitle = computed(() => this.active() === 'fotos' ? 'Detección de maquinaria' : 'Visualización temporal');
  private pendingCompare: string | null = null;
  imageLoaded = signal(false); imageFailed = signal(false);
  private timer: ReturnType<typeof setTimeout> | undefined;
  private loadedSource: string | null = null;
  private requestedSource: string | null = null;
  private request?: AbortController;
  readonly playbackSpeeds = [{ms:800, name:'Rápido'}, {ms:1500, name:'Normal'}, {ms:3000, name:'Pausado'}];
  entries = computed(() => [...(this.state()?.inventory.entries || [])].sort((a,b) => (a.captured_at || a.captured_date || '~').localeCompare(b.captured_at || b.captured_date || '~') || a.path.localeCompare(b.path) || a.id.localeCompare(b.id)));
  dates = computed(() => [...new Set(this.entries().map(e => e.captured_date || 'undated'))].sort());
  filtered = computed(() => this.entries().filter(e => !this.day() || (e.captured_date || 'undated') === this.day()));
  current = computed(() => this.filtered()[this.index()] || null);
  metricsVisible = signal(false);
  private metricsObserver?: IntersectionObserver;
  @ViewChild('metricsPanel') set metricsPanel(ref: ElementRef<HTMLElement> | undefined) {
    this.metricsObserver?.disconnect();
    this.metricsVisible.set(false);
    if (!ref) return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches || !('IntersectionObserver' in window)) {
      this.metricsVisible.set(true); return;
    }
    this.metricsObserver = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting && entry.intersectionRatio >= 0.6)) {
        this.metricsVisible.set(true);
        this.metricsObserver?.disconnect();
      }
    }, {threshold: 0.6});
    this.metricsObserver.observe(ref.nativeElement);
  }
  metricPercent(value: number, total: number) {return total > 0 ? Math.round(100 * value / total) : 0;}
  totalClass(name: string) {return this.entries().reduce((n,e) => n + (this.state()?.detection?.images[e.id]?.boxes || []).filter(b => b.class===name && (!b.filter || b.filter.status==='kept')).length,0);}
  scrollToExplorer() {document.getElementById('explorador')?.scrollIntoView({behavior:'smooth'});}
  galleryClass = signal(''); galleryConfidence = signal(0); galleryOverlay = signal(true); galleryLimit = signal(12);
  targetBoxes(entry: Entry) {return (this.state()?.detection?.images[entry.id]?.boxes || []).filter(b=>['draga','vagoneta'].includes(b.class) && (!b.filter || b.filter.status==='kept'));}
  photosWithMachinery = computed(()=>this.entries().filter(e=>this.targetBoxes(e).length>0).length);
  galleryBoxes(entry: Entry) {return this.targetBoxes(entry).filter(b=>(!this.galleryClass() || b.class===this.galleryClass()) && b.score*100>=this.galleryConfidence());}
  galleryEntries = computed(()=>this.filtered().filter(e=>(!this.galleryClass() && !this.galleryConfidence()) || this.galleryBoxes(e).length>0));
  inspectGallery(id: string) {const i=this.filtered().findIndex(e=>e.id===id); if(i>=0){this.seek(i);document.getElementById('inspector')?.scrollIntoView({behavior:'smooth'});}}
  processed = computed(() => !!this.state()?.detection?.images[this.current()?.id || '']);
  allBoxes = computed(() => this.state()?.detection?.images[this.current()?.id || '']?.boxes || []);
  filtersOn = computed(() => !!this.state()?.detection?.filters?.configured);
  hidden = computed(() => this.allBoxes().filter(box => box.filter && box.filter.status !== 'kept'));
  boxes = computed(() => this.allBoxes().filter(box => ['draga', 'vagoneta'].includes(box.class) && (this.showFiltered() || !box.filter || box.filter.status === 'kept')));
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
  dragas = computed(() => this.boxes().filter(box => box.class === 'draga' || box.class === 'vagoneta'));
  hasMachinery = computed(() => this.targetClasses().some(name => name === 'draga' || name === 'vagoneta'));
  targetClasses = computed(() => {
    const parameters = this.state()?.detection?.parameters;
    return (parameters?.classes ?? (parameters?.class ? [parameters.class] : [])).filter(name => name === 'draga' || name === 'vagoneta');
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
    // Conserva el giro por vista guardado antes de unificar las colecciones.
    try {
      const previous = localStorage.getItem('obra-comparar-giro:/maquinaria/api');
      if (previous && !localStorage.getItem('obra-comparar-giro:/api/deteccion')) {
        localStorage.setItem('obra-comparar-giro:/api/deteccion', previous);
      }
    } catch { /* El giro sigue funcionando durante la sesión. */ }
    void this.reload();
    void this.loadCollections();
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
    const collection = this.apiBase === this.temporalApiBase ? this.here : `${window.location.pathname}?coleccion=maquinaria`;
    this.go('comparar', collection);
  }
  nav(event: MouseEvent, section: Section) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.button !== 0) return;
    event.preventDefault(); this.pause();
    if (section==='fotos') this.temporalPhoto = false;
    this.go(section);
  }
  /** Cambia de sección sin recargar; el hash queda para compartir el enlace. */
  go(section: Section, collection = this.here) {
    if (collection !== this.here || window.location.hash !== '#' + section) history.pushState(null, '', collection + '#' + section);
    this.active.set(section); this.menuOpen.set(false);
    if (this.requestedSource!==this.apiBase) void this.reload();
    window.scrollTo({top: 0});
  }
  value(event: Event) { return (event.target as HTMLInputElement).value; }
  checked(event: Event) { return (event.target as HTMLInputElement).checked; }
  formatDate(date: string | null) { if (!date || date==='undated') return 'Sin fecha'; const [year,month,day] = date.split('-'); return `${day}/${month}/${year}`; }
  async reload() {
    this.request?.abort();
    const request = this.request = new AbortController();
    const source = this.requestedSource = this.apiBase;
    this.pause(); this.loading.set(true); this.error.set(''); this.state.set(null);
    try {
      const response = await fetch(source+'/timeline', {cache:'no-store', signal:request.signal});
      if (!response.ok) throw new Error('No se pudo consultar el archivo fotográfico.');
      const state: TimelineState = await response.json();
      if (request.signal.aborted) return;
      this.resetImage(); this.index.set(0); this.day.set('');
      if (this.loadedSource!==source) this.rotation.set(state.detection?.parameters.rotation===180 ? 180 : 0);
      this.loadedSource = source;
      this.state.set(state);
    } catch {if (!request.signal.aborted) this.error.set('No se pudieron cargar las fotografías. Revisa la conexión e inténtalo de nuevo.');}
    finally {if (!request.signal.aborted) this.loading.set(false);}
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
  showPhoto(id: string) {
    const entry = this.entries().find(e => e.id === id);
    if (!entry) return;
    this.changeDay(entry.captured_date || 'undated');
    const index = this.filtered().findIndex(e => e.id === id);
    if (index > 0) {this.resetImage(); this.index.set(index);}
    this.temporalPhoto = true;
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
    this.pause();
    this.temporalPhoto = false;
    this.active.set(sectionFromHash(window.location.hash));
    this.menuOpen.set(false);
    if (this.requestedSource!==this.apiBase) void this.reload();
  }
  readonly registered = signal<{url: string; label: string}[]>([]);
  collections = computed(() => {
    const options = [{url: '/', label: 'Obra principal'}, ...this.registered()];
    if (this.usesMachineryCollection || this.state()?.machinery_available || this.obraSlug) {
      options.push({url: '/?coleccion=maquinaria', label: 'Colección de maquinaria'});
    }
    if (!options.some(option => option.url === this.here)) {
      options.push({url: this.here, label: this.state()?.obra_name || 'Obra actual'});
    }
    return options;
  });
  async loadCollections() {
    try {
      const response = await fetch('/api/obras');
      if (!response.ok) return;
      const value: {obras: {url: string; nombre?: string; slug: string}[]} = await response.json();
      this.registered.set(value.obras.map(obra => ({url: obra.url, label: obra.nombre || obra.slug})));
    } catch { /* las colecciones principales siguen en el selector */ }
  }
  changeCollection(url: string) {
    if (this.collections().some(option => option.url === url)) window.location.assign(url + '#' + this.active());
  }
  @HostListener('document:visibilitychange') onVisibilityChange() {if (document.hidden) this.pause();}
  ngOnDestroy() {this.metricsObserver?.disconnect(); this.pause(); this.request?.abort();}
}

type Section = 'fotos' | 'comparar';
function sectionFromHash(hash: string): Section {
  if (hash.startsWith('#comparar')) return 'comparar';
  return 'fotos';
}

bootstrapApplication(App).catch(console.error);
