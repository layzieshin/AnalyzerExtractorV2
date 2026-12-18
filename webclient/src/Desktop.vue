<script setup lang="ts">
import {ref,onMounted,onUnmounted} from 'vue'
import {call,type Login,type Request} from './bridge'
import Icon from './Icon.vue'
import Workstation from './Workstation.vue'
import Settings from './Settings.vue'
import Results from './Results.vue'
import Changes from './Changes.vue'
import Rules from './Rules.vue'
import Statistics from './Statistics.vue'
import Diagnostics from './Diagnostics.vue'
import YearImport from './YearImport.vue'
import './desktop.css'
import './operations.css'

const props=defineProps<{session:Login;leaving:boolean}>()
defineEmits<{logout:[]}>()
const layers=ref({manufacturer:true,sd:true})
const nav=[
  ['home','Arbeitsübersicht','home'],['results','Ergebnisse','file'],['changes','Änderungen','changes'],
  ['review','Prüfplatz','target'],['statistics','Statistik','chart'],['rules','RuleSuite','list'],
  ['settings','Einstellungen','options'],['diagnostics','Diagnose','pulse']
]
const tab=ref(props.session.workspace?'home':'review'),busy=ref(false),error=ref('')
const state=ref<any>(),batch=ref<any[]>([]),target=ref(''),report=ref('')
const importing=ref(false)
const request:Request=(a,args={})=>call(a,props.session.token,args)
async function refresh(){state.value=await request('overview')}
async function run(fn:()=>Promise<void>){
  if(busy.value) return
  busy.value=true
  error.value=''
  try{await fn()}catch(e){error.value=(e as Error).message}
  finally{busy.value=false}
}
function go(next:string,id=''){
  if(busy.value || props.leaving) return
  target.value=next==='review'||next==='rules'||next==='statistics'?id:''
  report.value=next==='results'||next==='settings'?id:''
  tab.value=next
  error.value=''
  if(next==='home'||(next==='results'&&!id)) run(refresh)
}
async function ingest(method:string){
  const summary=await request(method)
  if(summary.length && (method==='import'||summary.some((x:any)=>x.status!=='skipped'))){
    batch.value=summary
    if(tab.value==='home') await refresh()
  }
}
let timer=0,stopped=false,scanning=false
async function watch(){
  if(stopped) return
  if(state.value?.watch && !busy.value && !importing.value && !props.leaving && !scanning){
    scanning=true
    try{await ingest('watch')}catch(e){error.value=(e as Error).message}
    finally{scanning=false}
  }
  if(!stopped) timer=window.setTimeout(watch,Math.max(1500,(state.value?.interval||4)*1000))
}
onMounted(async()=>{if(props.session.workspace){await run(refresh);watch()}})
onUnmounted(()=>{stopped=true;clearTimeout(timer)})
const badges:Record<string,string>={review:'open',changes:'changes'}
</script>

<template>
  <Workstation v-if="tab==='review'" :session="session" :target="target" :leaving="leaving"
    @home="go('home')" @logout="$emit('logout')"/>
  <div v-show="tab!=='review'" class="desk">
    <nav v-if="tab!=='review'">
      <strong class="brand"><img src="./analyzer.svg" alt="" width="34" height="34"> Analyzer</strong>
      <button v-for="[key,title,icon] in nav" :key="key" :aria-current="key===tab" :disabled="busy"
        @click="go(key)"><Icon :name="icon"/>{{title}}
        <small v-if="state?.[badges[key]]">{{state[badges[key]]}}</small>
      </button>
      <div class="nav-info" v-if="state">
        <span><i :class="{on:state.watch}"/>Ordnerimport · {{state.watch?'Ein':'Aus'}}</span>
        <span><i :class="{on:state.automatic}"/>Autovalidierung · {{state.automatic?'Ein':'Aus'}}</span>
      </div>
      <button class="switch" title="Benutzer wechseln" :disabled="busy || leaving" @click="$emit('logout')">
        <b>{{session.initials}}</b> Benutzer wechseln <Icon name="out"/>
      </button>
    </nav>
    <main>
      <header>
        <h1>{{nav.find(n=>n[0]===tab)?.[1]}}</h1>
        <small v-if="scanning || busy" role="status">{{scanning?'Ordnerprüfung …':'Lädt …'}}</small>
        <button v-if="tab==='home'||tab==='results'" :disabled="busy" @click="run(refresh)" title="Aktualisieren"><Icon name="refresh"/></button>
        <button v-if="tab==='home'" class="primary" :disabled="busy||importing" @click="run(()=>ingest('import'))"><Icon name="upload"/>PDF importieren</button>
      </header>
      <div class="problem notice" v-if="error" role="alert">{{error}}<button @click="run(refresh)">Aktualisieren</button></div>
      <div class="sheet" :inert="busy">
        <YearImport v-if="state" v-show="tab==='home'" :request="request" :root="state.yearPath||''" :initials="session.initials" :leaving="leaving" :open-count="state.open"
          @settings="go('settings','Import')" @running="importing=$event" @finished="run(refresh)"/>
        <div v-if="importing&&tab!=='home'" class="notice">Monatsimport läuft · <button @click="go('home')">Fortschritt anzeigen</button></div>
        <template v-if="tab==='home' && state">
          <div class="metrics">
            <button @click="go('review')"><Icon name="target"/><span>Am Prüfplatz offen</span><b>{{state.open}}</b><Icon name="right"/></button>
            <button @click="go('changes')"><Icon name="changes"/><span>Offene Änderungen</span><b>{{state.changes}}</b><Icon name="right"/></button>
            <button @click="go('settings','Geräte')"><Icon name="options"/><span>Gerät</span><strong>{{state.device || 'Einrichten'}}</strong><Icon name="right"/></button>
          </div>
          <div class="warn" v-if="state.automatic && !state.deviceReady">Automatik pausiert: Bitte ein vollständiges aktives Gerät wählen.</div>
          <article v-if="batch.length">
            <div class="bar"><h2>Importprotokoll</h2><button class="plain" @click="batch=[]">Ausblenden</button></div>
            <div v-for="(row,i) in batch" :key="i" class="importRow">
              <strong>{{row.file}}</strong>
              <span>{{({DONE:'Importiert',FAILED:'Fehler',skipped:'Übersprungen',error:'Fehler',PENDING:'Wartet'} as Record<string,string>)[row.status]||row.status}}</span>
              <span>{{row.automatic}} automatisch validiert</span><span>{{row.note}}</span>
            </div>
          </article>
          <article>
            <div class="bar"><h2>Letzte Importe</h2><button class="plain" @click="go('results')">Alle Ergebnisse <Icon name="right"/></button></div>
            <table><thead><tr><th>Bericht</th><th>Eingang</th><th>Herkunft</th><th>Status</th></tr></thead>
              <tbody><tr v-for="(row,i) in state.imports.slice(0,10)" :key="i">
                <td><button v-if="row.report" class="link" @click="go('results',row.report)">{{row.file}}</button><span v-else>{{row.file}}</span></td>
                <td>{{row.date}}</td><td>{{row.source==='watch_folder'?'Ordner':row.source==='manual'?'Manuell':'Auftrag'}}</td>
                <td><b>{{row.status==='Fertig'?'Importiert':row.status}}</b><small v-if="row.message && row.message!==row.status">{{row.message}}</small></td>
              </tr></tbody>
            </table>
            <p v-if="!state.imports.length">Noch keine Importe in der Eingangsliste. Gespeicherte Berichte findest du unter „Ergebnisse“.</p>
          </article>
          <article class="bar">
            <div><h2>Ordnerimport · {{state.watch?'Ein':'Aus'}}</h2><p>{{state.watchPath||'Kein Eingangsordner ausgewählt'}}</p></div>
            <button @click="go('settings','Import')">Konfigurieren</button>
          </article>
        </template>
        <Results v-if="tab==='results'&&state" :reports="state.reports" :selected="report" :request="request" @review="id=>go('review',id)" @update="run(refresh)"/>
        <Statistics :layers="layers" v-if="tab==='statistics'" :request="request" :profiles="target==='profiles'" @processing="go('rules','processing')" @review="id=>go('review',id)"/>
        <Diagnostics v-if="tab==='diagnostics'" :request="request" @go="go"/>
        <Changes v-if="tab==='changes'" :request="request" @update="run(refresh)" @edit="id=>go('rules',id)"/>
        <Rules v-if="tab==='rules'" :request="request" :identity="target==='processing'||target.startsWith('trial:')?'':target" :diagnosis="target.startsWith('trial:')?target.slice(6):''" :processing="target==='processing'" @profiles="go('statistics','profiles')" @back="go('changes')" @update="run(refresh)"/>
        <Settings v-if="tab==='settings'" :initial="report" :request="request" @update="run(refresh)" @year="go('home')"/>
      </div>
    </main>
  </div>
</template>
