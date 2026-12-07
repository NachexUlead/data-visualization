import { Component, Input, Output, EventEmitter, OnChanges, SimpleChanges } from '@angular/core';

export interface Entry {id:string; path:string; captured_at:string|null; captured_date:string|null; sha256:string|null; source_key?:string; size_bytes:number; folder_hint:string;}
export interface DetectionFilter {status:'kept'|'outside_zone'|'passing_vehicle'|'backhoe_doubt'|'low_confidence'|'duplicate'|'static'|'isolated'; reason:string|null;}
/** Capa auxiliar «vehículo de paso» (YOLO11n COCO), aparte de la maquinaria. */
export interface PassingVehicle {id:string; coco_class:string; score:number; box:number[];}
export interface Detection {id:string; class:string; score:number; box:number[]; filter?:DetectionFilter;}
export const FILTER_LABELS: Record<string,string> = {outside_zone:'fuera de zona', passing_vehicle:'vehículo de paso', backhoe_doubt:'dudosa: retroexcavadora', low_confidence:'confianza baja', duplicate:'caja repetida', static:'objeto fijo', isolated:'foto aislada'};

@Component({
  selector: 'image-panel', standalone: true,
  template: `
    @if (entry) {
      <div class="image-surface" [attr.aria-busy]="!ready && !failed">
        <img [class.rotated]="rotation===180" [class.pending-image]="!ready" [src]="apiBase+'/images/'+entry.id+'/preview?attempt='+attempt" [alt]="'Fotografía de la obra: '+entry.path" (load)="loaded($event)" (error)="failure()">
        @if (!ready && !failed) {<span class="image-placeholder" role="status">Cargando fotografía…</span>}
        @if (ready && showDetections) {
          <svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true">
            @if (zone) {<polygon class="zone-outline" [attr.points]="zonePoints()"/>}
            @for (v of vehicles; track v.id) {<rect [attr.x]="displayBox(v.box)[0]*1000" [attr.y]="displayBox(v.box)[1]*1000" [attr.width]="(v.box[2]-v.box[0])*1000" [attr.height]="(v.box[3]-v.box[1])*1000" class="vehicle-box"/>}
            @for (d of detections; track d.id) {
            <rect [attr.x]="displayBox(d.box)[0]*1000" [attr.y]="displayBox(d.box)[1]*1000" [attr.width]="(d.box[2]-d.box[0])*1000" [attr.height]="(d.box[3]-d.box[1])*1000" class="detection-box" [class.filtered]="isFiltered(d)"/>
          }</svg>
          @for (v of vehicles; track v.id) {<span class="box-label vehicle-label" [style.left.%]="displayBox(v.box)[0]*100" [style.top.%]="displayBox(v.box)[1]*100">De paso · {{vehicleName(v)}}</span>}
          @for (d of detections; track d.id) {<span class="box-label" [class.filtered]="isFiltered(d)" [style.left.%]="displayBox(d.box)[0]*100" [style.top.%]="displayBox(d.box)[1]*100">{{detectionLabel(d)}} · {{(d.score*100).toFixed(0)}}%@if (isFiltered(d)) { · {{filterLabel(d)}}}</span>}
        }
        @if (failed) {<div class="image-placeholder image-failure" role="alert"><span>No se pudo cargar esta fotografía.</span><button (click)="retry()">Reintentar fotografía</button></div>}
      </div>
      <div class="image-caption"><span>{{entry.path}}</span><a [href]="apiBase+'/images/'+entry.id+'/original'" target="_blank" rel="noopener">Abrir original ↗</a></div>
    }
  `,
})
export class ImagePanel implements OnChanges {
  @Input() apiBase = '/api';
  @Input() entry: Entry | null = null;
  @Input() detections: Detection[] = [];
  @Input() showDetections = true;
  @Input() rotation = 0;
  /** Zone of interest of this photo's view, in original photo coordinates. */
  @Input() zone: number[][] | null = null;
  /** Vehículos de paso de esta foto; se dibujan finos y punteados, sin mezclarlos con la maquinaria. */
  @Input() vehicles: PassingVehicle[] = [];
  @Output() imageReady = new EventEmitter<boolean | null>();
  ready = false; failed = false; attempt = 0;
  ngOnChanges(changes: SimpleChanges) {if (changes['entry']) {this.ready=false; this.failed=false; this.attempt=0;}}
  loaded(event: Event) {if ((event.target as HTMLImageElement).naturalWidth>0) {this.ready=true; this.failed=false; this.imageReady.emit(true);}}
  failure() {this.ready=false; this.failed=true; this.imageReady.emit(false);}
  retry() {this.ready=false; this.failed=false; this.attempt++; this.imageReady.emit(null);}
  isFiltered(d: Detection) {return !!d.filter && d.filter.status !== 'kept';}
  filterLabel(d: Detection) {return FILTER_LABELS[d.filter?.status || ''] || 'filtrada';}
  zonePoints() {return (this.zone || []).map(([x,y]) => this.rotation===180 ? [1-x,1-y] : [x,y]).map(([x,y]) => `${x*1000},${y*1000}`).join(' ');}
  displayBox(box: number[]) {return this.rotation===180 ? [1-box[2],1-box[3],1-box[0],1-box[1]] : box;}
  vehicleName(v: PassingVehicle) {return ({car:'carro',truck:'camión',bus:'bus',motorcycle:'moto'} as Record<string,string>)[v.coco_class] || v.coco_class;}
  detectionLabel(detection: Detection) {
    if (detection.class === 'draga') {
      const dragas = this.detections.filter(item => item.class === 'draga');
      return dragas.length > 1 ? 'Draga ' + (dragas.indexOf(detection) + 1) : 'Draga';
    }
    return ({car:'Carro',truck:'Camión',bus:'Autobús',vagoneta:'Vagoneta'}[detection.class] || detection.class);
  }
}
