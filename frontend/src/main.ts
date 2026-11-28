import { Component, computed, HostListener, OnDestroy, signal, ViewChild } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { ImagePanel, Entry, Detection, PassingVehicle, FILTER_LABELS } from './image-panel.component';
import { DragaSearch } from './draga-search.component';
import { ActivityTimeline } from './activity-timeline.component';
import { HeatmapView } from './heatmap.component';
import { TimelapseExport } from './timelapse.component';
import { CompareViewPanel } from './compare-view.component';
import { ReviewQueue } from './review-queue.component';
import { ObrasPage } from './obras.component';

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
  selector: 'app-root', standalone: true, imports: [ImagePanel, DragaSearch, ActivityTimeline, HeatmapView, TimelapseExport, CompareViewPanel, ReviewQueue, ObrasPage],
  template: `
    <header class="topbar">
      <a class="brand" href="/" aria-label="Obra en el Tiempo, inicio"><span class="brand-symbol" aria-hidden="true">◴</span><span>Obra <em>en el</em> Tiempo</span></a>
      @if (isMachinery || state()?.pilot_available || state()?.obras_available || obraSlug || obrasPage()) {
        <div class="collections" role="group" aria-label="Colecciones">
          <a href="/" [attr.aria-current]="isMachinery || obraSlug || obrasPage() ? null : 'page'">Obra</a>
          @if (isMachinery || state()?.pilot_available) {<a href="/maquinaria/" [attr.aria-current]="isMachinery && !review() ? 'page' : null">Maquinaria</a>}
          @if (isMachinery) {<a href="/maquinaria/#revision" [attr.aria-current]="review() ? 'page' : null">Revisión</a>}
          @if (obraSlug) {<a [href]="'/#obras/' + obraSlug" aria-current="page">{{state()?.obra_name || 'Obra nueva'}}</a>}
          <a href="/#obras" (click)="openObras($event)" [attr.aria-current]="obrasPage() ? 'page' : null">Obras</a>
        </div>
      } @else {
        <span class="platform-label">Una obra, a través del tiempo</span>
      }
    </header>
    <main>
      @if (obrasPage()) {<obras-page/>} @else if (review()) {<review-queue [apiBase]="apiBase"/>} @else {
      <div class="page-heading"><span class="eyebrow">REGISTRO FOTOGRÁFICO</span><h1>Mira cómo cambia la obra.</h1><p>Reproduce las capturas o recórrelas a tu ritmo.</p></div>
      @if (error()) {<div class="error" role="alert">{{error()}} <button (click)="reload()" [disabled]="loading()">Reintentar</button></div>}
      @if (loading()) {<div class="empty" role="status">Cargando fotografías…</div>}
      @if (!loading() && state(); as s) {
        @if (entries().length) {
          <section class="collection-bar" aria-label="Selección de fotografías">
            <div><strong>{{s.obra_name || s.inventory.source_name || 'Fotografías de la obra'}}</strong><span>{{entries().length}} capturas · {{dates().length}} fechas @if (s.inventory.scope==='partial_selection') { · Selección parcial }</span></div>
            <label>Fecha<select aria-label="Fecha" [value]="day()" (change)="changeDay(value($event))"><option value="">Todas las fechas</option>@for (date of dates(); track date) {<option [value]="date">{{date==='undated' ? 'Sin fecha' : formatDate(date)}}</option>}</select></label>
          </section>
          @if (current(); as e) {
            <section class="viewer" aria-label="Evolución de la obra">
              <div class="viewer-heading"><div><span class="eyebrow">CAPTURA {{index()+1}} DE {{filtered().length}}</span><h2>{{formatDate(e.captured_date)}}</h2></div><span class="capture-time">{{e.captured_at?.slice(11,19) || 'Sin hora'}}<small>Fecha y hora inferidas del nombre</small></span></div>
              <div class="view-options">
                <span class="view-checks">
                  <label class="check"><input type="checkbox" [checked]="showDetections()" (change)="showDetections.set(checked($event))"> Mostrar detecciones</label>
                  @if (filtersOn()) {<label class="check"><input type="checkbox" [checked]="showFiltered()" (change)="showFiltered.set(checked($event))"> Ver también lo filtrado</label>}
                  @if (vehicleLayer()) {<label class="check"><input type="checkbox" [checked]="showVehicles()" (change)="showVehicles.set(checked($event))"> Vehículos de paso</label>}
                </span>
                <span class="view-buttons">
                  @if (entries().length>1) {<button class="subtle" (click)="compareFrom(e.id)">Comparar con otra fecha</button>}
                  <button class="subtle" [attr.aria-pressed]="rotation()===180" (click)="rotation.set(rotation()===180 ? 0 : 180)">Girar vista 180°</button>
                </span>
              </div>
              @for (capture of [e]; track capture.id) {
                <image-panel [entry]="capture" [apiBase]="apiBase" [detections]="boxes()" [showDetections]="showDetections()" [rotation]="rotation()" [zone]="showFiltered() ? zone() : null" [vehicles]="showVehicles() ? vehicles() : []" (imageReady)="onImageReady(capture.id,$event)"/>
              }
              <p class="detection-status" role="status">
                @if (!processed()) {Esta captura aún no tiene detección procesada.}
                @else if (!boxes().length) {El modelo no detectó {{targetLabel()}} con el umbral configurado.}
                @else {{{boxes().length}} {{boxes().length===1 ? 'detección' : 'detecciones'}} en esta captura{{classCounts() ? ' · ' + classCounts() : ''}}.}
                @if (hidden().length) {
                  <span class="filter-note">{{hidden().length===1 ? 'Una detección filtrada' : hidden().length + ' detecciones filtradas'}} ({{hiddenSummary()}}).@if (!showFiltered()) { Activa «Ver también lo filtrado» para verlas.}</span>
                  @if (showFiltered()) {<ul class="filter-reasons">@for (d of hidden(); track d.id) {<li><strong>{{pluralClass(d.class, 1)}} {{(d.score*100).toFixed(0)}}%:</strong> {{d.filter?.reason}}</li>}</ul>}
                }
                @if (processed()) {<span>La puntuación expresa confianza del modelo; puede haber errores u omisiones.</span>}
              </p>
              @if (isMachinery && dragas().length) {
                @for (capture of [e]; track capture.id) {
                  <draga-search [apiBase]="apiBase" [imageId]="capture.id" [dragas]="dragas()"
                    (searching)="pause()" (openPhoto)="openCapture($event)"/>
                }
              }
              <div class="playback" aria-label="Controles de reproducción">
                <button class="primary play" (click)="togglePlayback()" [disabled]="filtered().length<2 || imageFailed()" [attr.aria-label]="playing() ? 'Pausar secuencia' : 'Reproducir secuencia'">{{playing() ? 'Ⅱ Pausar' : '▶ Reproducir'}}</button>
                <button (click)="step(-1)" [disabled]="index()===0" aria-label="Captura anterior">←</button>
                <button (click)="step(1)" [disabled]="index()>=filtered().length-1" aria-label="Captura siguiente">→</button>
                <label class="speed">Ritmo<select aria-label="Ritmo" [value]="interval()" (change)="changeInterval(+value($event))"><option value="800">Rápido · 0,8 s</option><option value="1500">Normal · 1,5 s</option><option value="3000">Pausado · 3 s</option></select></label>
              </div>
              <label class="timeline-label">Línea de tiempo<span>{{index()+1}} / {{filtered().length}}</span><input type="range" aria-label="Recorrer capturas" min="0" [max]="filtered().length-1" [value]="index()" (input)="seek(+value($event))" [disabled]="filtered().length<2"></label>
              <div class="timeline-ends"><span>{{formatDate(filtered()[0].captured_date)}}</span><span>{{formatDate(filtered()[filtered().length-1].captured_date)}}</span></div>
              <p class="playback-status" aria-live="polite">{{playbackStatus()}}</p>
            </section>
            <section class="filmstrip" aria-label="Capturas de la secuencia">@for (item of filtered(); track item.id; let i=$index) {
              <button [class.selected]="i===index()" [attr.aria-pressed]="i===index()" (click)="seek(i)" [attr.aria-label]="'Ver captura '+(i+1)+': '+item.path"><img loading="lazy" [class.rotated]="rotation()===180" [src]="apiBase+'/images/'+item.id+'/preview'" alt=""><span>{{formatDate(item.captured_date)}}</span><small>{{item.captured_at?.slice(11,19) || 'Sin hora'}}</small></button>
            }</section>
          }
          @if (entries().length>1) {<compare-view #compare [apiBase]="apiBase" [entries]="entries()" [images]="s.detection?.images ?? null" [views]="s.detection?.filters?.views ?? []" [defaultRotation]="rotation()" (openPhoto)="showPhoto($event)"/>}
          @if (s.detection) {<activity-timeline [apiBase]="apiBase" (openDay)="showDay($event)" (openPhoto)="showPhoto($event)"/>}
          @if (s.detection) {<heatmap-view [apiBase]="apiBase" (openPhoto)="showPhoto($event)"/>}
          @if (entries().length>1) {<timelapse-export [apiBase]="apiBase"/>}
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
  constructor() { if (!this.obrasPage()) void this.reload(); else this.loading.set(false); }
  compareFrom(id: string) {
    this.pause();
    if (this.compare?.openWith(id)) document.getElementById('comparar')?.scrollIntoView({behavior: 'smooth', block: 'start'});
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
  showDay(day: string) {this.changeDay(day); this.scrollToViewer();}
  showPhoto(id: string) {
    const entry = this.entries().find(e => e.id === id);
    if (!entry) return;
    this.changeDay(entry.captured_date || 'undated');
    const index = this.filtered().findIndex(e => e.id === id);
    if (index > 0) {this.resetImage(); this.index.set(index);}
    this.scrollToViewer();
  }
  private scrollToViewer() {document.querySelector('.viewer')?.scrollIntoView({behavior: 'smooth', block: 'start'});}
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

bootstrapApplication(App).catch(console.error);
