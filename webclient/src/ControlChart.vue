<script setup lang="ts">
import {computed,ref,watch,onMounted,onUnmounted} from 'vue'
import {dateTime,number,reason,status} from './statistics'
const props=defineProps<{chart:any;compact?:boolean;layers:{manufacturer:boolean;sd:boolean};canSetup:boolean}>()
defineEmits<{setup:[]}>()
const chart=props.chart,points:any[]=chart.points
const scale=computed(()=>chart.scales[Number(props.layers.manufacturer).toString()+Number(props.layers.sd)])
const sx=ref(chart.x_range.map(Number)),sy=ref(scale.value.range.map(Number))
watch(scale,()=>{sy.value=scale.value.range.map(Number)})
const limits=chart.limits
const colors:Record<string,string>={target:'#04754c',limit:'#bb2136',sd0:'#355878',sd1:'#536679',sd2:'#b05004',sd3:'#af1430'}
const dashes:Record<string,string>={target:'none',limit:'10 5',sd0:'9 3 2 3',sd1:'4 4',sd2:'6 3',sd3:'2 3'}
const labels=computed(()=>{
  const visible=scale.value.lines.filter((l:any)=>lineY(l.value)>=18&&lineY(l.value)<=229)
  // Centre each stack of close labels around the true line positions.
  // At most ten distinct levels fit between 18 and 229.
  const gap=23
  let next=229+gap,previous=18-gap
  const bottomUp=visible.slice().reverse().map((l:any,i:number)=>{
    next=Math.max(18+gap*(visible.length-1-i),Math.min(next-gap,lineY(l.value)))
    return next
  }).reverse()
  return visible.map((l:any,i:number)=>{
    const y=lineY(l.value)
    previous=Math.min(229-gap*(visible.length-1-i),Math.max(y,previous+gap))
    const row=(previous+bottomUp[i])/2
    return {...l,y,row,text:l.labels.join(' / ')+'  '+number(l.value)}
  })
})
const outside=points.filter(p=>p.outside)
const plot=ref<SVGSVGElement>(),width=ref(700)
const right=computed(()=>65+width.value)
const size=new ResizeObserver(([entry])=>{
  width.value=Math.min(700,Math.max(300,Math.round(entry.contentRect.width/.84)-260))
})
onMounted(()=>{if(plot.value)size.observe(plot.value)})
onUnmounted(()=>size.disconnect())
const lineX=(v:any)=>65+width.value*(Number(v)-sx.value[0])/(sx.value[1]-sx.value[0])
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
  sx.value=sx.value.map((v:number)=>v+(last!.clientX-e.clientX)/rect.width*(width.value+260)/width.value*(sx.value[1]-sx.value[0]))
  sy.value=sy.value.map((v:number)=>v+(e.clientY-last!.clientY)/rect.height*270/211*(sy.value[1]-sy.value[0]))
  last=e
}
</script>
<template>
  <div v-if="point" class="chart">
    <div v-if="!compact" class="bar"><h2>Levey-Jennings · {{chart.unit}}</h2>
      <div class="actions"><button aria-label="Verkleinern" @click="zoom(1.25)">−</button>
        <button aria-label="Vergrößern" @click="zoom(.8)">+</button>
        <button @click="sx=chart.x_range.map(Number);sy=scale.range.map(Number)">Zurücksetzen</button></div></div>
    <svg ref="plot" :viewBox="'0 0 '+(width+260)+' 270'" role="img" aria-label="Kontrollwerte nach Messdatum"
      @wheel.prevent="zoom($event.deltaY>0?1.25:.8)"
      @pointerdown="last=$event" @pointermove="drag" @pointerleave="last=undefined" @pointerup="last=undefined">
      <defs><clipPath id="plot"><rect x="65" y="18" :width="width" height="211"/></clipPath></defs>
      <rect x="65" y="18" :width="width" height="211" fill="#f7fafc"/>
      <g v-if="layers.manufacturer&&limits.state==='uniform'" clip-path="url(#plot)">
        <rect x="65" :y="lineY(limits.max)" :width="width" :height="lineY(limits.min)-lineY(limits.max)" fill="#e2f5e9"/>
      </g>
      <g v-for="i in [0,1,2,3,4]" :key="i">
        <line x1="65" :x2="right" :y1="229-211*i/4" :y2="229-211*i/4" stroke="#dae5ed"/>
        <text x="58" :y="234-211*i/4" text-anchor="end">{{number(sy[0]+(sy[1]-sy[0])*i/4,4)}}</text>
        <text v-if="width>=500||i%2===0" :x="65+width*i/4" y="254" text-anchor="middle">{{date(sx[0]+(sx[1]-sx[0])*i/4)}}</text>
      </g>
      <g v-for="l in labels" :key="l.value" class="qcLine" :style="{color:colors[l.kind]}">
        <line x1="65" :x2="right" :y1="l.y" :y2="l.y" :stroke-dasharray="dashes[l.kind]"
          stroke="currentColor" :stroke-width="l.kind==='target'?2.4:1.6"/>
        <line :x1="right" :x2="right+13" :y1="l.y" :y2="l.row" stroke="currentColor"/>
        <text :x="right+17" :y="l.row+5" fill="currentColor" :textLength="l.text.length>18?160:undefined"
          lengthAdjust="spacingAndGlyphs">{{l.text}}<title>{{l.labels.join(' / ')}} {{l.value}}</title></text>
      </g>
      <g clip-path="url(#plot)">
        <polyline v-for="(segment,i) in chart.segments" :key="i" :points="path(segment)" fill="none" stroke="#3074a2" stroke-width="2"/>
        <g v-if="layers.manufacturer" pointer-events="none">
          <path v-for="p in outside" :key="p.point_key" :transform="'translate('+lineX(p.x)+' '+lineY(p.y)+')'"
            d="M0 -12L12 0L0 12L-12 0Z" fill="none" stroke="#b51028" stroke-width="2.5"/>
        </g>
        <circle v-for="(p,i) in points" :key="p.point_key" :cx="lineX(p.x)" :cy="lineY(p.y)"
          :r="i===here?8:5" :stroke="i===here?'#102535':'white'" stroke-width="2" @click="here=i"
          :fill="p.run_status==='reject'?'#bf423c':p.run_status==='warning'?'#cd850d':'#276da3'">
          <title>{{p.measured_at}} · IST {{p.raw.IST}} · SOLL {{p.raw.SOLL}} · z {{number(p.z)}}</title>
        </circle>
      </g>
    </svg>
    <div v-if="limits.state==='conflict'" class="notice problem">
      <strong>Konflikt: unterschiedliche Herstellergrenzen</strong> · Kein gemeinsames Grenzband.
      <details v-if="!compact" open><summary>{{points.length}} Messungen mit Einzelgrenzen</summary>
        <table><thead><tr><th>Messzeit</th><th>IST</th><th>MIN</th><th>MAX</th><th>Bereich</th></tr></thead>
          <tbody><tr v-for="p in points" :key="p.point_key">
            <td>{{dateTime(p.measured_at)}}</td><td>{{p.raw.IST}}</td><td>{{p.raw.MIN}}</td><td>{{p.raw.MAX}}</td>
            <td :class="{attention:p.outside}">{{p.outside==null?'Nicht prüfbar':p.outside?'Außerhalb':'Innerhalb'}}</td>
          </tr></tbody></table>
      </details>
    </div>
    <p v-else-if="layers.manufacturer&&limits.state!=='uniform'" class="attention">Herstellergrenzen fehlen oder sind ungültig.</p>
    <div class="qcKey">
      <span v-if="layers.manufacturer&&outside.length" class="attention">◇ {{outside.length}} außerhalb der Herstellergrenzen</span>
      <span v-if="layers.sd&&!chart.bands.length">SD-Referenz fehlt
        <button v-if="canSetup" class="plain" @click="$emit('setup')">SD-Referenz einrichten …</button>
      </span>
      <span v-if="!compact">Westgard: <b class="qcWarn">●</b> Warnung · <b class="qcReject">●</b> Ablehnung</span>
    </div>
    <div v-if="!compact" class="pointInfo">
      <span v-if="layers.manufacturer">MIN {{point.raw.MIN}} · MAX {{point.raw.MAX}}
        <b class="attention" v-if="point.outside"> · Außerhalb der Herstellergrenzen</b></span>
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
