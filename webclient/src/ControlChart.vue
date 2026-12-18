<script setup lang="ts">
import {computed,ref,onMounted,onUnmounted} from 'vue'
import {dateTime,number,reason,status} from './statistics'
const props=defineProps<{chart:any;compact?:boolean;layers:{manufacturer:boolean;sd:boolean};canSetup:boolean}>()
defineEmits<{setup:[]}>()
const chart=props.chart,points:any[]=chart.points
const scale=computed(()=>chart.scales[Number(props.layers.manufacturer).toString()+Number(props.layers.sd)])
const sy=computed(()=>scale.value.range.map(Number))
const limits=chart.limits
const colors:Record<string,string>={target:'#04754c',limit:'#bb2136',sd0:'#355878',sd1:'#536679',sd2:'#b05004',sd3:'#af1430'}
const dashes:Record<string,string>={target:'none',limit:'10 5',sd0:'9 3 2 3',sd1:'4 4',sd2:'6 3',sd3:'2 3'}
const visible=computed(()=>scale.value.lines.filter((l:any)=>!l.edge))
const bandY=(v:string)=>Math.min(229, Math.max(18, lineY(v)))
const outside=points.filter(p=>p.outside)
const plot=ref<SVGSVGElement>(),width=ref(700)
const right=computed(()=>65+width.value)
const size=new ResizeObserver(([entry])=>{
  width.value=Math.max(180,Math.round(entry.contentRect.width)-125)
})
onMounted(()=>{if(plot.value)size.observe(plot.value)})
onUnmounted(()=>size.disconnect())
const lineX=(slot:number)=>75+(width.value-20)*(points.length===1 ? 0.5 :slot/(points.length-1))
const ticks=computed(()=>{
  const count=Math.min(points.length,Math.max(2,Math.floor(width.value/110)+1))
  return Array.from({length:count},(_,i)=>points[Math.round(i*(points.length-1)/Math.max(count-1,1))])
})
const lineY=(v:any)=>229-211*(Number(v)-sy.value[0])/(sy.value[1]-sy.value[0])
const detail=ref<HTMLElement>()
const here=ref(points.length-1)
const point=computed(()=>points[here.value])
const lookup=new Map(points.map(p=>[p.point_key,p]))
const path=(keys:string[])=>keys.map(k=>[lineX(lookup.get(k).slot),lineY(lookup.get(k).y)].join(',')).join(' ')
function date(x:number){
  const d=new Date(Math.round((x-719163)*86400)*1000)
  const format=(n:number)=>String(n).padStart(2,'0')
  return format(d.getUTCDate())+'.'+format(d.getUTCMonth()+1)+'.'+(chart.x_range[1]-chart.x_range[0]<2?' '+format(d.getUTCHours())+':'+format(d.getUTCMinutes()):d.getUTCFullYear())
}

</script>
<template>
  <div v-if="point" class="chart">
    <div v-if="!compact" class="bar"><h2>Levey-Jennings · {{chart.unit}}</h2>
      <small>Messfolge · gleicher Abstand je Messung</small>
    </div>
    <div class="qcPlot">
    <svg ref="plot" :viewBox="'0 0 '+(width+125)+' 270'" role="img" aria-label="Kontrollwerte nach Messdatum">
      <defs><clipPath id="plot"><rect x="65" y="18" :width="width" height="211"/></clipPath></defs>
      <rect x="65" y="18" :width="width" height="211" fill="#f7fafc"/>
      <g v-if="layers.manufacturer&&limits.state==='uniform'" clip-path="url(#plot)">
        <rect x="65" :y="bandY(limits.max)" :width="width" :height="bandY(limits.min)-bandY(limits.max)" fill="#e2f5e9"/>
      </g>
      <g v-for="i in [0,1,2,3,4]" :key="i">
        <line x1="65" :x2="right" :y1="229-211*i/4" :y2="229-211*i/4" stroke="#dae5ed"/>
        <text x="58" :y="234-211*i/4" text-anchor="end">{{number(sy[0]+(sy[1]-sy[0])*i/4,4)}}</text>
      </g>
      <text v-for="p in ticks" :key="p.point_key" :x="lineX(p.slot)" y="254" text-anchor="middle">{{date(+p.x)}}</text>
      <line v-for="l in visible" :key="l.value" x1="65" :x2="right" :y1="lineY(l.value)" :y2="lineY(l.value)"
        :stroke-dasharray="dashes[l.kind]" :stroke="colors[l.kind]" :stroke-width="l.kind==='target'?2:1.3"/>
      <g v-for="(l,i) in scale.lines.filter((item:any)=>item.edge)" :key="l.value"
        :transform="'translate('+(right+10+i*12)+' '+(l.edge==='above'?18:229)+') scale(1 '+(l.edge==='above'?1:-1)+')'">
        <path d="M-5 7L0 0L5 7 M0 0V16" stroke="#bb2136" stroke-width="2" fill="none"/>
      </g>
      <g clip-path="url(#plot)">
        <polyline v-for="(segment,i) in chart.segments" :key="i" :points="path(segment)" fill="none" stroke="#3074a2" stroke-width="2"/>
        <g v-if="layers.manufacturer" pointer-events="none">
          <path v-for="p in outside" :key="p.point_key" :transform="'translate('+lineX(p.slot)+' '+lineY(p.y)+')'"
            d="M0 -12L12 0L0 12L-12 0Z" fill="none" stroke="#b51028" stroke-width="2.5"/>
        </g>
        <circle v-for="(p,i) in points" :key="p.point_key" :cx="lineX(p.slot)" :cy="lineY(p.y)"
          :r="i===here?8:5" :stroke="i===here?'#102535':'white'" stroke-width="2" @click="here=i;detail?.scrollIntoView({block:'nearest'})"
          :fill="p.run_status==='reject'?'#bf423c':p.run_status==='warning'?'#cd850d':'#276da3'">
          <title>{{p.measured_at}} · IST {{p.raw.IST}} · SOLL {{p.raw.SOLL}} · z {{number(p.z)}}</title>
        </circle>
      </g>
    </svg>
    <div class="qcLegend" aria-label="Grenzen und Referenzwerte">
      <div v-for="l in scale.lines" :key="l.value" class="qcLine" :style="{color:colors[l.kind]}" :title="l.value.replace('.',',')">
        <b v-if="l.edge" :aria-label="l.edge==='above'?'Über der Skala':'Unter der Skala'">{{l.edge==='above'?'↑':'↓'}}</b>
        <svg v-else width="26" height="10" aria-hidden="true"><line x1="0" x2="26" y1="5" y2="5" stroke="currentColor" :stroke-dasharray="dashes[l.kind]" stroke-width="2"/></svg>
        <span>{{l.labels.join(' / ')}}</span>
        <strong>{{l.kind==='limit'?l.value.replace('.',','):number(l.value)}}</strong>
      </div>
    </div>
    </div>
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
    <div v-if="!compact" class="pointInfo" ref="detail">
      <span v-if="layers.manufacturer">MIN {{point.raw.MIN}} · MAX {{point.raw.MAX}}
        <b class="attention" v-if="point.outside"> · Außerhalb der Herstellergrenzen</b></span>
      <div class="bar"><strong>{{dateTime(point.measured_at)}} · IST {{point.raw.IST}} / SOLL {{point.raw.SOLL}} · z {{number(point.z)}}</strong>
        <div class="actions"><button aria-label="Voriger Wert" :disabled="here===0" @click="here--">←</button>
          {{here+1}} / {{points.length}}<button aria-label="Nächster Wert" :disabled="here===points.length-1" @click="here++">→</button></div>
      </div>
      <p>Messung {{point.run_id}} · Revision {{point.revision_id}} · Validierung {{point.validation_id}}
        <b class="attention" v-if="point.order_ambiguous"> · Reihenfolge unklar</b></p>
      <details><summary>Westgard · {{status[point.run_status]||'Regeln anzeigen'}}</summary>
        <div v-for="f in point.findings" :key="f.rule">{{f.rule}} · {{status[f.status]}} <span v-if="f.reason==='sd_or_group_incomplete'">· Für mindestens eine Kontrolle dieses Laufs fehlt ein Wert oder eine SD-Referenz. Andere Kontrollen und Quellen prüfen.</span><span v-else-if="f.reason"> · {{reason(f.reason)}}</span></div>
      </details>
    </div>
  </div>
  <p v-else>Keine geeigneten Messpunkte. Bitte die Quellen prüfen.</p>
</template>
