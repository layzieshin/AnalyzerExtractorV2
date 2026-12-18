<script setup lang="ts">
import QcTip from './QcTip.vue'
import {ref,computed,onMounted} from 'vue'
import {useTask} from './useTask'
import type {Request} from './bridge'
import {dateTime,number,reason} from './statistics'
import guide from './Statistik-SD-Westgard.txt?raw'
import QcPrint from './QcPrint.vue'
import ProfileList from './ProfileList.vue'
import Icon from './Icon.vue'
import ChartLayers from './ChartLayers.vue'
import ControlChart from './ControlChart.vue'
import ConfirmAction from './ConfirmAction.vue'
const props=defineProps<{request:Request;profiles?:boolean;layers:{manufacturer:boolean;sd:boolean}}>()
defineEmits<{processing:[];review:[id:string]}>()
const {run,busy,error,message}=useTask()
const rows=ref<any[]>([]),row=ref<any>(),view=ref<any>(),version=ref(0),profile=ref(0),control=ref(0)
const filter=ref(''),device=ref(''),state=ref(''),tab=ref('Auswertung')
const labels:Record<string,string>={unconfigured:'Nicht eingerichtet',open:'Offen',closed:'Abgeschlossen'}
const limits:Record<string,string>={within_limit:'Innerhalb der Grenze',exceeded:'Grenze überschritten',not_configured:'Kein Grenzwert',not_applicable:'Nicht anwendbar',unavailable:'Nicht verfügbar'}
const section=ref(props.profiles?'Prüfprofile':'Übersicht'),seed=ref<any>()
const preview=ref<any>(),mini=ref(0)
const peek=computed(()=>preview.value?.series[mini.value])
const opened=computed(()=>rows.value.filter(r=>r.state!=='closed'))
const archive=computed(()=>rows.value.filter(r=>r.lastClosed))
const needs=(r:any)=>r.state!=='closed'&&(!r.profile||r.pending>0)
const late=(r:any)=>r.state==='closed'&&r.additions>0
const todo=computed(()=>rows.value.filter(r=>needs(r)||late(r)))
const tiles=computed(()=>[
  {label:'Offene Chargen',value:opened.value.length,icon:'list',page:'Chargen'},
  {label:'Klärung nötig',value:opened.value.filter(needs).length,icon:'target',page:'Chargen',mode:'needs'},
  {label:'Nachträge',value:archive.value.filter(late).length,icon:'changes',page:'Archiv',mode:'late'},
  {label:'Abgeschlossen',value:archive.value.length,icon:'check',page:'Archiv'}
])
const filtered=computed(()=>(section.value==='Archiv'?archive.value:opened.value).filter(r=>
  (!device.value||r.deviceId===device.value)&&(!state.value||(state.value==='needs'?needs(r):state.value==='late'?late(r):r.state===state.value))
  && [r.name,r.identifier,r.lot].join(' ').toLowerCase().includes(filter.value.toLowerCase())))
async function overview(){
  preview.value=null
  mini.value=0
  const item=opened.value.find(r=>r.profile&&r.count>r.pending)
  if(item)preview.value={...await props.request('qcShow',{id:item.id}),item}
}
function page(name:string,mode='',item?:any){
  clear()
  seed.value=item
  section.value=name
  state.value=mode
  filter.value=device.value=''
  if(name==='Übersicht')run(overview)
}
async function inspect(item:any){
  if(!item.profiles.length){page('Prüfprofile','',item);return}
  await select(item)
  if(late(item))tab.value='Abschluss & PDF'
  else if(item.pending)tab.value='Quellen'
}
const printing=ref(false)
const pending=ref(''),note=ref(''),explain=ref(false),choices=ref<any>({})
const series=computed(()=>view.value?.series[control.value])
const metrics=computed(()=>view.value?.metrics?.[series.value?.control_id])
const actions:Record<string,string>={qcSave:'Charge speichern',qcReopen:'Wieder öffnen',qcClose:'Charge abschließen'}
function clear(){row.value=view.value=null;pending.value='';error.value=message.value=''}
function refresh(){run(async()=>{clear();rows.value=await props.request('qcList');if(section.value==='Übersicht')await overview()})}
async function load(){
  view.value=null
  control.value=0
  tab.value='Auswertung'
  explain.value=false
  if(!profile.value)return
  view.value=await props.request('qcShow',{id:row.value.id,profile:profile.value,version:version.value})
}
async function select(item:any){row.value=item;profile.value=item.profile;version.value=section.value==='Archiv'&&item.state!=='closed'?item.lastClosed:0;await load()}
function ask(action:string){
  note.value=error.value=''
  choices.value=Object.fromEntries(view.value.series.map((s:any)=>{
    const key=s.control_id,value=view.value.defaults[key]??''
    return [key,{mode:view.value.refs[key]?'keep':value?'manual':'none',value}]
  }))
  pending.value=action
}
function commit(){
  run(async()=>{
    const action=pending.value
    rows.value=await props.request(action,{ticket:view.value.ticket,confirm:true,
      reason:note.value,choices:choices.value})
    clear()
    message.value=action==='qcClose'?'Abgeschlossen. Der PDF-Nachweis ist gespeichert.':'Charge gespeichert.'
    const item=rows.value.find(r=>r.selected)
    if(item)await select(item)
  })
}
function setupPreview(){
  run(async()=>{
    const index=mini.value
    await select(preview.value.item)
    control.value=index
    ask('qcSave')
  })
}
function download(printCopy:boolean){
  run(async()=>{
    const file=await props.request('qcExport',{ticket:view.value.ticket,printCopy,
      explain:printCopy&&explain.value,...props.layers})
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
    <details class="qcGuide"><summary>Anleitung · SD und Westgard</summary><div>{{guide}}</div></details>
    <template v-if="!row">
      <div class="bar"><div class="tabs">
        <button v-for="name in ['Übersicht','Chargen','Archiv','Prüfprofile']" :key="name"
          :class="{active:section===name}" :aria-pressed="section===name" @click="page(name)">{{name}}</button>
        </div><button v-if="section!=='Prüfprofile'" @click="refresh"><Icon name="refresh"/> Aktualisieren</button>
      </div>
      <ProfileList v-if="section==='Prüfprofile'" :request="request" :initial="seed" @saved="refresh" @processing="$emit('processing')"/>
      <template v-if="section==='Übersicht'">
        <div class="lotTiles">
          <button v-for="t in tiles" :key="t.label" @click="page(t.page,t.mode)">
            <i><Icon :name="t.icon"/></i><b>{{t.value}}</b><span>{{t.label}}</span><Icon name="right"/>
          </button>
        </div>
        <div class="lotHero">
          <article>
            <div class="bar"><h2>Was steht an?</h2><b :class="todo.length?'attention':'okText'">{{todo.length}} Aufgaben</b></div>
            <div v-if="todo.length" class="lotTasks">
              <div v-for="r in todo" :key="r.id" class="lotTask">
                <i><Icon :name="late(r)?'changes':r.profile?'target':'options'"/></i>
                <div><b>{{r.name}}</b><small>{{late(r)?r.additions+' Nachtrag / Änderung':!r.profiles.length?'Prüfprofil fehlt':!r.profile?'Profil wählen':r.pending+' zu klären'}} · {{r.device}}</small>
                  <small>Charge {{r.lot}} · {{r.identifier}}</small></div>
                <button :class="{primary:!r.profiles.length}" @click="run(()=>inspect(r))">{{late(r)?'Nachtrag prüfen':!r.profiles.length?'Profil einrichten':!r.profile?'Profil wählen':'Messung prüfen'}}</button>
              </div>
            </div>
            <p v-else-if="!busy">Keine offenen Aufgaben.</p>
            <button class="plain" @click="$emit('processing')"><Icon name="options"/> Verarbeitung in der RuleSuite</button>
          </article>
          <article v-if="peek">
            <div class="bar"><h2>{{preview.name}}</h2><div class="actions">
              <button v-for="(s,i) in preview.series" :key="s.control_id" :class="{chosen:mini===i}" @click="mini=Number(i)">{{s.control_name}}</button>
            </div></div>
            <p>{{preview.item.lot}} · {{preview.item.device}} · {{preview.item.identifier}}</p>
            <ChartLayers :layers="layers"/>
            <ControlChart :layers="layers" :canSetup="!preview.evidence" @setup="setupPreview" :key="preview.ticket+mini" :chart="peek.chart" compact/>
            <div class="bar"><small>{{peek.included_count}} Werte · {{peek.unit}}</small><button class="plain" @click="run(()=>select(preview.item))">Zur Charge →</button></div>
          </article>
          <article v-else><h2>Kontrollverlauf</h2><p>Die Grafik erscheint mit dem ersten passenden Prüfprofil und validierten Kontrollwerten.</p>
            <button @click="page('Prüfprofile')">Zu den Prüfprofilen →</button></article>
        </div>
      </template>
      <article v-if="section!=='Prüfprofile'">
        <div class="bar"><h2>{{section==='Archiv'?'Abgeschlossene Chargen':'Offene Chargen'}} · {{filtered.length}}</h2>
          <button v-if="section==='Übersicht'" class="plain" @click="page('Chargen')">Alle anzeigen →</button></div>
        <div class="filters" v-if="section!=='Übersicht'">
          <QcTip topic="Suche" text="Tippe einen Teil des Assaynamens oder der Charge ein, z. B. MPO."/><input type="search" aria-label="Suche" v-model="filter" placeholder="Assay oder Charge">
          <QcTip topic="Gerät" text="Zeigt nur die Chargen eines Geräts. Alle Geräte hebt den Filter auf."/><select v-model="device" aria-label="Gerät"><option value="">Alle Geräte</option>
            <option v-for="[id,d] in new Map(rows.map(r=>[r.deviceId,r.device]))" :key="id" :value="id">{{d}}</option></select>
          <QcTip topic="Status" text="Klärung nötig zeigt offene Aufgaben. Im Archiv findest du auch Nachträge zu Abschlüssen."/><select v-model="state" aria-label="Status"><option value="">Alle Zustände</option>
            <option v-if="section==='Archiv'" value="late">Nachträge</option>
            <template v-else><option value="needs">Klärung nötig</option><option value="open">Eingerichtet</option>
              <option value="unconfigured">Nicht eingerichtet</option></template></select>
        </div>
        <p v-if="!filtered.length&&!busy">Keine passenden Chargen.</p>
        <table v-else><thead><tr><th>Assay</th><th>Charge</th><th>Gerät</th><th>{{section==='Archiv'?'Abschluss':'Messungen'}}</th><th>Status</th></tr></thead>
          <tbody><tr v-for="r in filtered.slice(0,section==='Übersicht'?5:undefined)" :key="r.id">
            <td><button class="link" @click="run(()=>select(r))">{{r.name}}</button><small>{{r.identifier}}</small></td>
            <td>{{r.lot}}</td><td>{{r.device}}</td>
            <td v-if="section==='Archiv'">{{dateTime(r.closedAt.slice(0,10))}}<small>{{r.closedBy}}</small></td>
            <td v-else>{{r.count}}<small v-if="r.start">ab {{dateTime(r.start)}}</small></td>
            <td>{{section==='Archiv'&&r.state!=='closed'?'Wieder geöffnet':labels[r.state]}}
              <small class="attention" v-if="late(r)">Nachtrag</small>
              <small class="attention" v-else-if="needs(r)">{{r.profile?r.pending+' zu klären':'Profil prüfen'}}</small></td>
          </tr></tbody></table>
      </article>
    </template>
    <template v-else>
      <div class="bar"><div class="actions">
        <button @click="page(section)">← {{section}}</button><h2>{{view?.name||row.name}} · {{row.identifier}}</h2>
        <span>{{row.lot}} · {{row.device}}</span></div>
        <b class="okText">{{version?'Archiv · '+version:labels[row.state]}}</b></div>
      <div class="bar">
        <div class="tabs" v-if="view"><button v-for="name in ['Auswertung','Quellen','Abschluss & PDF']"
          :key="name" :class="{active:tab===name}" :aria-pressed="tab===name" @click="tab=name">{{name}}</button></div>
        <button v-if="!row.profiles.length" class="primary" @click="page('Prüfprofile','',row)">Prüfprofil einrichten</button>
        <span v-else-if="view?.evidence">Prüfprofil · Fassung {{view.profile}}</span>
        <select v-else aria-label="Prüfprofil" v-model="profile" :disabled="row.state==='closed'||!!version" @change="run(load)">
          <option disabled :value="0">Prüfprofil wählen</option>
          <option v-for="[id,name] in row.profiles" :key="id" :value="id">{{name}} · Fassung {{id}}</option>
        </select>
        <QcTip v-if="row.profiles.length&&!view?.evidence" topic="Prüfprofil" text="Wähle die passende Fassung für Test und Gerät. Die Zuordnung bestätigst du über Charge einrichten."/>
      </div>
      <p v-if="!profile">Bitte zuerst ein Prüfprofil für dieses Gerät und diesen Assay auswählen.</p>
      <template v-if="view">
        <div class="notice" v-if="late(row)&&!version">{{row.additions}} nachträgliche oder geänderte Messungen. Der Nachweis bleibt unverändert.
          <button v-if="view.canReopen" @click="ask('qcReopen')">Wieder öffnen …</button></div>
        <div class="notice" v-if="!view.evidence&&view.excluded.length">Abschluss gesperrt: {{view.excluded.length}} Kontrollwerte klären.
          <button @click="tab='Quellen'">Offene Messungen anzeigen</button></div>
        <div class="notice" v-if="view.note">{{view.note}}</div>
        <div v-if="view.versions.length" class="bar">
          <label><span>Berichtsstand<QcTip topic="Berichtsstand" text="Rufe z. B. den ersten Abschluss auf. Alte Nachweise bleiben unverändert."/></span><select v-model="version" @change="run(load)">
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
            <button v-if="view.evidence||(row.state==='open'&&profile===row.profile&&view.included.length)" @click="printing=true">Druckvorschau</button>
            <button v-if="view.evidence" class="primary" @click="tab='Abschluss & PDF'">Bericht ansehen</button>
            <button v-else-if="row.state==='open'&&profile===row.profile" class="primary" :disabled="!!view.excluded.length||!view.included.length" @click="ask('qcClose')">Charge abschließen …</button>
            <button v-else class="primary" :disabled="!view.included.length" @click="ask('qcSave')">Charge einrichten …</button>
          </div>
          <div class="qcMetrics">
            <div>QMMA<strong>{{series.qmma.available?number(series.qmma.value)+' '+series.unit:reason(series.qmma.reason)}}</strong>
              SOLL {{number(series.qmma.target)}}</div>
            <div>QMMA relativ<strong>{{series.qmma.relative_percent!=null?number(series.qmma.relative_percent)+' %':reason(series.qmma.relative_reason)}}</strong>
              {{limits[series.qmma.limit_status]}}</div>
            <div>SD-Referenz<QcTip topic="Referenz" text="Fester Vergleichswert für die SD-Linien. Die Mitte ist SOLL oder der Mittelwert der bestätigten Serie."/><strong>{{series.sd.available?number(series.sd.sd):reason(series.sd.reason)}}</strong>
              Referenzmitte {{number(series.sd.center)}}</div>
            <template v-if="metrics">
              <div>Mittelwert<strong>{{number(metrics.mean)}}</strong></div>
              <div>SD (Messreihe)<QcTip topic="Streuung" text="Streuung der gerade ausgewerteten Messungen. Dieser Wert wird nicht automatisch zur Referenz."/><strong>{{number(metrics.sample)}}</strong></div>
              <div>VK<strong>{{metrics.cv!=null?number(metrics.cv)+' %':'–'}}</strong></div>
            </template>
          </div>
          <ChartLayers :layers="layers"/>
          <ControlChart :layers="layers" :canSetup="!view.evidence" @setup="ask('qcSave')" :key="view.ticket+control" :chart="series.chart"/>
        </article>
        <article v-if="tab==='Quellen'">
          <h2>{{view.included.length}} geeignete Werte · {{view.excluded.length}} ausgeschlossen</h2>
          <table><thead><tr><th>Messzeit</th><th>Kontrolle</th><th>IST / SOLL<br>MIN / MAX</th><th>Anwender / Validiert durch</th><th>Prüfung</th></tr></thead>
          <tbody><tr v-for="(p,i) in [...view.excluded,...view.included]" :key="i">
            <td>{{dateTime(p.measured_at)}}</td><td>{{p.control_name}}</td><td>{{p.raw.IST}} / {{p.raw.SOLL}}<br>{{p.raw.MIN}} / {{p.raw.MAX}}</td>
            <td>{{view.people[p.run_id]?.user||'–'}} / {{view.people[p.run_id]?.validated||'–'}}</td>
            <td :class="{attention:p.reasons.length}">{{p.reasons.map(reason).join(' · ')||'Validiert'}}
              <button v-if="view.people[p.run_id]?.review" @click="$emit('review',view.people[p.run_id].review)">Zum Prüfplatz</button></td>
          </tr></tbody></table>
        </article>
        <article v-if="tab==='Abschluss & PDF'||!series">
          <template v-if="view.evidence">
            <h2>PDF-Nachweis · Abschluss {{view.evidence}}</h2>
            <div class="bar"><span>Gespeicherter Abschluss · unverändert</span>
              <button @click="printing=true">Druckvorschau</button>
              <button class="primary" @click="download(false)">Original-PDF exportieren</button></div>
            <section v-if="series">
              <h2>Druckkopie</h2>
              <p>Die Auswahl gilt für das Diagramm und die Kopie aller Kontrollen.</p>
              <ChartLayers :layers="layers"/>
              <div class="bar"><label><input type="checkbox" v-model="explain"> Mit Erläuterungen<QcTip topic="Erläuterungen" text="Die Druckkopie erhält zusätzlich Lesehinweise. Das Original bleibt unverändert."/></label>
                <button @click="download(true)">Druckkopie speichern</button></div>
            </section>
            <section v-if="view.canReopen"><button @click="ask('qcReopen')">Charge wieder öffnen …</button></section>
          </template>
          <template v-else>
            <div class="bar"><h2>Charge und SD-Referenzen</h2>
              <button :disabled="!view.included.length" @click="ask('qcSave')">{{row.state==='open'?'Konfigurieren':'Einrichten'}} …</button>
            </div>
            <p v-if="!view.included.length">Noch keine geeigneten Kontrollwerte. Bitte Quellen prüfen.</p>
            <p v-else-if="row.state!=='open'||profile!==row.profile">Speichere das gewählte Prüfprofil für diese Charge. SD-Referenzen sind optional.</p>
            <div v-else class="actions">
              <button @click="printing=true">Druckvorschau</button>
              <button :disabled="!!view.excluded.length" class="primary" @click="ask('qcClose')">Charge abschließen …</button>
            </div>
          </template>
        </article>
      </template>
    </template>
  </div>
  <QcPrint v-if="printing&&view" :ticket="view.ticket" :layers="layers" :explain="explain" :request="request"
    :blocked="!view.evidence&&!!view.excluded.length" :archived="!!view.evidence" :copyAvailable="!!series" @close="printing=false"/>
  <ConfirmAction v-if="pending" :title="actions[pending]" :action="actions[pending]" :busy="busy" :error="error"
    :disabled="pending==='qcClose'?!!view.excluded.length:pending==='qcReopen'?!note.trim():false" @confirm="commit" @cancel="pending='';error=''">
    <p>{{row.name}} · {{row.identifier}} · {{row.lot}} · {{row.device}}</p>
    <template v-if="pending==='qcClose'">
      <p>Das Original-PDF enthält immer alle verfügbaren Grenzen. Der Abschluss ist dauerhaft. {{row.count}} Messungen · {{view.included.length}} Kontrollwerte.</p>
    </template>
    <label v-else-if="pending==='qcReopen'"><span>Begründung<QcTip topic="Wieder öffnen" text="Warum muss die Charge noch einmal bearbeitet werden? Beispiel: Nachtrag für eine Messung."/></span><input v-model="note" required></label>
    <template v-else>
      <p>SD-Referenz je Kontrolle · Prüfprofil {{profile}}</p>
      <div v-for="s in view.series" :key="s.control_id" class="plate">
        <label><span>{{s.control_name}}<QcTip topic="SD-Referenz" text="Manuell nutzt SOLL als Mitte. Eine bestätigte Reihe nutzt ihren Mittelwert und ihre Streuung. Prüfe zuerst die Quellen. Ohne Referenz fehlen SD-Linien."/></span><select v-model="choices[s.control_id].mode">
          <option v-if="view.refs[s.control_id]" value="keep">Bisherige Referenz behalten</option>
          <option value="manual">SD manuell</option><option value="baseline">Aktuelle Messreihe als Referenz bestätigen</option>
          <option value="none">{{view.refs[s.control_id]?'Referenz entfernen':'Keine Referenz'}}</option>
        </select></label>
        <label v-if="choices[s.control_id].mode==='manual'"><span>SD<QcTip topic="SD" text="Belegte positive Streuung dieser Kontrolle, z. B. 1.5. Nicht SOLL oder die obere Grenze eingeben."/></span><input v-model="choices[s.control_id].value" placeholder="z. B. 1.5"></label>
      </div>
    </template>
  </ConfirmAction>
</template>
