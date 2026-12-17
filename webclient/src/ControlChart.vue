<script setup lang="ts">
import {computed,ref} from 'vue'
import {dateTime,number,reason,status} from './statistics'
const props=defineProps<{chart:any;compact?:boolean}>()
const chart=props.chart,points:any[]=chart.points
const sx=ref(chart.x_range.map(Number)),sy=ref(chart.y_range.map(Number))
const lineX=(v:any)=>65+700*(Number(v)-sx.value[0])/(sx.value[1]-sx.value[0])
const lineY=(v:any)=>229-211*(Number(v)-sy.value[0])/(sy.value[1]-sy.value[0])
const here=ref(points.length-1)
const point=computed(()=>points[here.value])
const lookup=new Map(points.map(p=>[p.point_key,p]))
const path=(keys:string[])=>keys.map(k=>[lineX(lookup.get(k).x),lineY(lookup.get(k).y)].join(',')).join(' ')
function date(x:number){
  const d=new Date((x-719163)*86400000)
  const format=(n:number)=>String(n).padStart(2,'0')
  return format(d.getUTCDate())+'.'+format(d.getUTCMonth()+1)+'.'+(sx.value[1]-sx.value[0]<2?' '+format(d.getUTCHours())+':'+format(d.getUTCMinutes()):d.getUTCFullYear())
}
function zoom(scale:number){
  const factor=scale*(sx.value[1]-sx.value[0])/(+chart.x_range[1]-chart.x_range[0])
  if(factor<.025||factor>4)return
  for(const a of [sx,sy]){
    const center=(a.value[0]+a.value[1])/2
    a.value=a.value.map((v:number)=>center+(v-center)*scale)
  }
}
let last:MouseEvent|undefined
function drag(e:PointerEvent){
  if(!last||!e.buttons)return
  const rect=(e.currentTarget as SVGSVGElement).getBoundingClientRect()
  sx.value=sx.value.map((v:number)=>v+(last!.clientX-e.clientX)/rect.width*820/700*(sx.value[1]-sx.value[0]))
  sy.value=sy.value.map((v:number)=>v+(e.clientY-last!.clientY)/rect.height*270/211*(sy.value[1]-sy.value[0]))
  last=e
}
</script>
<template>
  <div v-if="point" class="chart">
    <div v-if="!compact" class="bar"><h2>Levey-Jennings · {{chart.unit}}</h2>
      <div class="actions"><button aria-label="Verkleinern" @click="zoom(1.25)">−</button>
        <button aria-label="Vergrößern" @click="zoom(.8)">+</button>
        <button @click="sx=chart.x_range.map(Number);sy=chart.y_range.map(Number)">Zurücksetzen</button></div></div>
    <svg viewBox="0 0 820 270" role="img" aria-label="Kontrollwerte nach Messdatum"
      @wheel.prevent="zoom($event.deltaY>0?1.25:.8)"
      @pointerdown="last=$event" @pointermove="drag" @pointerleave="last=undefined" @pointerup="last=undefined">
      <defs><clipPath id="plot"><rect x="65" y="18" width="700" height="211"/></clipPath></defs>
      <rect x="65" y="18" width="700" height="211" fill="#f7fafc"/>
      <g v-for="i in [0,1,2,3,4]" :key="i">
        <line x1="65" x2="765" :y1="229-211*i/4" :y2="229-211*i/4" stroke="#dae5ed"/>
        <text x="58" :y="234-211*i/4" text-anchor="end">{{number(sy[0]+(sy[1]-sy[0])*i/4,4)}}</text>
        <text :x="65+175*i" y="254" text-anchor="middle">{{date(sx[0]+(sx[1]-sx[0])*i/4)}}</text>
      </g>
      <g v-for="b in chart.bands" :key="b.sd_multiple">
        <g v-if="lineY(b.value)>=18&&lineY(b.value)<=229">
          <line x1="65" x2="765" :y1="lineY(b.value)" :y2="lineY(b.value)" stroke-dasharray="6 4"
            :stroke="['#246575','#abc3cd','#d29429','#ca5c53'][Math.abs(b.sd_multiple)]"/>
          <text x="770" :y="lineY(b.value)+5">{{b.sd_multiple?b.sd_multiple+'σ':'Mitte'}}</text>
        </g>
      </g>
      <g clip-path="url(#plot)">
        <line v-if="chart.target!=null" x1="65" x2="765" :y1="lineY(chart.target)" :y2="lineY(chart.target)" stroke="#088378" stroke-width="2"/>
        <polyline v-for="(segment,i) in chart.segments" :key="i" :points="path(segment)" fill="none" stroke="#3074a2" stroke-width="2"/>
        <circle v-for="(p,i) in points" :key="p.point_key" :cx="lineX(p.x)" :cy="lineY(p.y)"
          :r="i===here?8:5" :stroke="i===here?'#102535':'white'" stroke-width="2" @click="here=i"
          :fill="p.run_status==='reject'?'#bf423c':p.run_status==='warning'?'#cd850d':'#276da3'">
          <title>{{p.measured_at}} · IST {{p.raw.IST}} · SOLL {{p.raw.SOLL}} · z {{number(p.z)}}</title>
        </circle>
      </g>
    </svg>
    <div v-if="!compact" class="pointInfo">
      <div class="bar"><strong>{{dateTime(point.measured_at)}} · IST {{point.raw.IST}} / SOLL {{point.raw.SOLL}} · z {{number(point.z)}}</strong>
        <div class="actions"><button aria-label="Voriger Wert" :disabled="here===0" @click="here--">←</button>
          {{here+1}} / {{points.length}}<button aria-label="Nächster Wert" :disabled="here===points.length-1" @click="here++">→</button></div>
      </div>
      <p>Messung {{point.run_id}} · Revision {{point.revision_id}} · Validierung {{point.validation_id}}
        <b class="attention" v-if="point.order_ambiguous"> · Reihenfolge unklar</b></p>
      <details><summary>Westgard · {{status[point.run_status]||'Regeln anzeigen'}}</summary>
        <div v-for="f in point.findings" :key="f.rule">{{f.rule}} · {{status[f.status]}} {{f.reason?'· '+reason(f.reason):''}}</div>
      </details>
    </div>
  </div>
  <p v-else>Keine geeigneten Messpunkte. Bitte die Quellen prüfen.</p>
</template>
