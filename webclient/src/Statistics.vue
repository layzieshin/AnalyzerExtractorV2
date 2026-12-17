<script setup lang="ts">
import {ref,computed,onMounted} from 'vue'
import {useTask} from './useTask'
import type {Request} from './bridge'
import {dateTime,number,reason} from './statistics'
import ControlChart from './ControlChart.vue'
import ConfirmAction from './ConfirmAction.vue'
const props=defineProps<{request:Request}>()
defineEmits<{profiles:[]}>()
const {run,busy,error,message}=useTask()
const rows=ref<any[]>([]),row=ref<any>(),view=ref<any>(),version=ref(0),profile=ref(0),control=ref(0)
const filter=ref(''),device=ref(''),state=ref(''),tab=ref('Auswertung')
const labels:Record<string,string>={unconfigured:'Nicht eingerichtet',open:'Offen',closed:'Abgeschlossen'}
const limits:Record<string,string>={within_limit:'Innerhalb der Grenze',exceeded:'Grenze überschritten',not_configured:'Kein Grenzwert',not_applicable:'Nicht anwendbar',unavailable:'Nicht verfügbar'}
const filtered=computed(()=>rows.value.filter(r=>(!device.value||r.device===device.value)&&(!state.value||r.state===state.value)
  && [r.name,r.identifier,r.lot].join(' ').toLowerCase().includes(filter.value.toLowerCase())))
const pending=ref(''),witness=ref(''),note=ref(''),explain=ref(false),choices=ref<any>({})
const series=computed(()=>view.value?.series[control.value])
const actions:Record<string,string>={qcSave:'Charge speichern',qcReopen:'Wieder öffnen',qcClose:'Charge abschließen'}
function clear(){row.value=view.value=null;pending.value='';error.value=message.value=''}
function refresh(){run(async()=>{clear();rows.value=await props.request('qcList')})}
async function load(){
  view.value=null
  control.value=0
  tab.value='Auswertung'
  explain.value=false
  if(!profile.value)return
  view.value=await props.request('qcShow',{id:row.value.id,profile:profile.value,version:version.value})
}
async function select(item:any){row.value=item;profile.value=item.profile;version.value=0;await load()}
function ask(action:string){
  witness.value=note.value=error.value=''
  choices.value=Object.fromEntries(view.value.series.map((s:any)=>{
    const key=s.control_id,value=view.value.defaults[key]??''
    return [key,{mode:view.value.refs[key]?'keep':value?'manual':'none',value}]
  }))
  pending.value=action
}
function commit(){
  run(async()=>{
    const action=pending.value
    rows.value=await props.request(action,{ticket:view.value.ticket,confirm:true,witness:witness.value,
      reason:note.value,choices:choices.value})
    clear()
    message.value=action==='qcClose'?'Abgeschlossen. Der PDF-Nachweis ist gespeichert.':'Charge gespeichert.'
    const item=rows.value.find(r=>r.selected)
    if(item)await select(item)
  })
}
function download(){
  run(async()=>{
    const file=await props.request('qcExport',{ticket:view.value.ticket,explain:explain.value})
    if(file)message.value='Exportiert: '+file
  })
}
onMounted(refresh)
</script>
<template>
  <div class="notice problem" v-if="error&&!pending" role="alert">{{error}}</div>
  <div class="notice" v-if="message">{{message}}</div>
  <p v-if="busy">Statistik wird geladen …</p>
  <div class="stack stats" :inert="busy&&!pending">
    <article v-if="!row">
      <div class="bar"><h2>Kit-Chargen · {{filtered.length}}</h2><div class="actions">
        <button @click="$emit('profiles')">Prüfprofile</button><button @click="refresh">Aktualisieren</button>
      </div></div>
      <div class="filters">
        <input type="search" aria-label="Suche" v-model="filter" placeholder="Assay oder Charge">
        <select v-model="device" aria-label="Gerät"><option value="">Alle Geräte</option>
          <option v-for="d in new Set(rows.map(r=>r.device))" :key="d">{{d}}</option></select>
        <select v-model="state" aria-label="Status"><option value="">Alle Zustände</option>
          <option v-for="(label,k) in labels" :key="k" :value="k">{{label}}</option></select>
      </div>
      <p v-if="!filtered.length&&!busy">Keine passenden Chargen. Bitte Filter, Prüfprofil und importierte Messungen prüfen.</p>
      <table v-else><thead><tr><th>Assay</th><th>Charge</th><th>Gerät</th><th>Beginn</th><th>Status</th></tr></thead>
        <tbody><tr v-for="r in filtered" :key="r.id">
          <td><button class="link" @click="run(()=>select(r))">{{r.name}}</button><small>{{r.identifier}}</small></td>
          <td>{{r.lot}}</td><td>{{r.device}}</td><td>{{dateTime(r.start)}}</td><td>{{labels[r.state]}}</td>
        </tr></tbody></table>
    </article>
    <template v-else>
      <div class="bar"><div class="actions">
        <button @click="clear">← Chargen</button><h2>{{view?.name||row.name}} · {{row.identifier}}</h2>
        <span>{{row.lot}} · {{row.device}}</span></div>
        <b class="okText">{{version?'Archiv · '+version:labels[row.state]}}</b></div>
      <div class="bar">
        <div class="tabs" v-if="view"><button v-for="name in ['Auswertung','Quellen','Abschluss & PDF']"
          :key="name" :class="{active:tab===name}" :aria-pressed="tab===name" @click="tab=name">{{name}}</button></div>
        <button v-if="!row.profiles.length" class="primary" @click="$emit('profiles')">Prüfprofil einrichten</button>
        <span v-else-if="view?.evidence">Prüfprofil · Fassung {{view.profile}}</span>
        <select v-else aria-label="Prüfprofil" v-model="profile" :disabled="row.state==='closed'||!!version" @change="run(load)">
          <option disabled :value="0">Prüfprofil wählen</option>
          <option v-for="[id,name] in row.profiles" :key="id" :value="id">{{name}} · Fassung {{id}}</option>
        </select>
      </div>
      <p v-if="!profile">Bitte zuerst ein Prüfprofil für dieses Gerät und diesen Assay auswählen.</p>
      <template v-if="view">
        <div class="notice" v-if="view.note">{{view.note}}</div>
        <div v-if="view.versions.length" class="bar">
          <label>Berichtsstand <select v-model="version" @change="run(load)">
            <option :value="0">{{row.state==='closed'?'Letzter Abschluss':'Aktuelle Messungen'}}</option>
            <option v-for="v in view.versions" :key="v.id" :value="v.id">{{dateTime(v.date.slice(0,10))}} · Abschluss {{v.id}}</option>
          </select></label>
          <span v-if="view.evidence">Gespeicherter Nachweis · schreibgeschützt</span>
        </div>
        <article v-if="tab==='Auswertung'&&series">
          <div class="bar">
            <div class="actions">
              <button v-for="(s,i) in view.series" :key="s.control_id" :class="{primary:i===control}" @click="control=Number(i)">{{s.control_name}}</button>
            </div>
            <span>{{series.included_count}} Werte · {{series.excluded_count}} ausgeschlossen</span>
          </div>
          <div class="qcMetrics">
            <div>QMMA<strong>{{series.qmma.available?number(series.qmma.value)+' '+series.unit:reason(series.qmma.reason)}}</strong>
              SOLL {{number(series.qmma.target)}}</div>
            <div>QMMA relativ<strong>{{series.qmma.relative_percent!=null?number(series.qmma.relative_percent)+' %':reason(series.qmma.relative_reason)}}</strong>
              {{limits[series.qmma.limit_status]}}</div>
            <div>Standardabweichung<strong>{{series.sd.available?number(series.sd.sd):reason(series.sd.reason)}}</strong>
              Referenzmitte {{number(series.sd.center)}}</div>
          </div>
          <ControlChart :key="view.ticket+control" :chart="series.chart"/>
        </article>
        <article v-if="tab==='Quellen'">
          <h2>{{view.included.length}} geeignete Werte · {{view.excluded.length}} ausgeschlossen</h2>
          <table><thead><tr><th>Messzeit</th><th>Kontrolle</th><th>IST / SOLL</th><th>Prüfung</th></tr></thead>
          <tbody><tr v-for="(p,i) in [...view.excluded,...view.included]" :key="i">
            <td>{{dateTime(p.measured_at)}}</td><td>{{p.control_name}}</td><td>{{p.raw.IST}} / {{p.raw.SOLL}}</td>
            <td :class="{attention:p.reasons.length}">{{p.reasons.map(reason).join(' · ')||'Validiert'}}</td>
          </tr></tbody></table>
        </article>
        <article v-if="tab==='Abschluss & PDF'||!series">
          <template v-if="view.evidence">
            <h2>PDF-Nachweis · Abschluss {{view.evidence}}</h2>
            <p>Der originale Bericht bleibt unverändert. Erklärungen sind nur in der optionalen Ausgabe enthalten.</p>
            <div class="bar"><label><input type="checkbox" v-model="explain"> Mit Erläuterungen</label>
              <button class="primary" @click="download">PDF exportieren</button></div>
            <section v-if="view.canReopen"><button @click="ask('qcReopen')">Charge wieder öffnen …</button></section>
          </template>
          <template v-else>
            <div class="bar"><h2>Charge und SD-Referenzen</h2>
              <button :disabled="!view.included.length" @click="ask('qcSave')">{{row.state==='open'?'Konfigurieren':'Einrichten'}} …</button>
            </div>
            <p v-if="!view.included.length">Noch keine geeigneten Kontrollwerte. Bitte Quellen prüfen.</p>
            <p v-else-if="row.state!=='open'||profile!==row.profile">Speichere das gewählte Prüfprofil für diese Charge. SD-Referenzen sind optional.</p>
            <p v-else-if="!view.witnesses.length">Zum Abschluss wird eine neuere Folgecharge mit validierten Werten benötigt.</p>
            <button v-else class="primary" @click="ask('qcClose')">Charge abschließen …</button>
          </template>
        </article>
      </template>
    </template>
  </div>
  <ConfirmAction v-if="pending" :title="actions[pending]" :action="actions[pending]" :busy="busy" :error="error"
    :disabled="pending==='qcClose'?!witness:pending==='qcReopen'?!note.trim():false" @confirm="commit" @cancel="pending='';error=''">
    <p>{{row.name}} · {{row.identifier}} · {{row.lot}} · {{row.device}}</p>
    <template v-if="pending==='qcClose'">
      <p>Der Abschluss speichert die aktuelle Auswertung samt PDF dauerhaft. Bitte die Folgecharge bestätigen.</p>
      <select aria-label="Folgecharge" v-model="witness"><option value="">Folgecharge wählen</option>
        <option v-for="w in view.witnesses" :key="w.id" :value="w.id">{{w.lot}} · {{dateTime(w.date)}}</option>
      </select>
    </template>
    <label v-else-if="pending==='qcReopen'">Begründung <input v-model="note" required></label>
    <template v-else>
      <p>SD-Referenz je Kontrolle · Prüfprofil {{profile}}</p>
      <div v-for="s in view.series" :key="s.control_id" class="plate">
        <label>{{s.control_name}} <select v-model="choices[s.control_id].mode">
          <option v-if="view.refs[s.control_id]" value="keep">Bisherige Referenz behalten</option>
          <option value="manual">SD manuell</option><option value="baseline">Aktuelle Messreihe als Referenz bestätigen</option>
          <option value="none">{{view.refs[s.control_id]?'Referenz entfernen':'Keine Referenz'}}</option>
        </select></label>
        <label v-if="choices[s.control_id].mode==='manual'">SD <input v-model="choices[s.control_id].value" placeholder="z. B. 1.5"></label>
      </div>
    </template>
  </ConfirmAction>
</template>
