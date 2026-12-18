<script setup lang="ts">
import {computed,onMounted,ref} from 'vue'
import {useTask} from './useTask'
import type {Request} from './bridge'
import Icon from './Icon.vue'
import AssayProcessing from './AssayProcessing.vue'
import RuleDialog from './RuleDialog.vue'
import RuleEditor from './RuleEditor.vue'
import './rules.css'
const props=defineProps<{request:Request;identity:string;diagnosis?:string;processing?:boolean}>()
const emit=defineEmits<{back:[];update:[];profiles:[]}>()
const processingOpen=ref(props.processing)
const {run,busy,error,message}=useTask()
const rows=ref<any[]>([]),editing=ref<any>(),row=ref<any>(),modal=ref(''),guided=ref(false)
const statuses=['Aktiv','Entwurf','Inaktiv','Historie','Papierkorb']
const state:Record<string,string>={active:'Aktiv',draft:'Entwurf',inactive:'Inaktiv',history:'Historie',trash:'Papierkorb'}
const filter=ref(['Aktiv','Entwurf']),q=ref(''),sort=ref('name'),reverse=ref(false)
const name=ref(''),key=ref(''),include=ref(true),discovery=ref<any>(),confirmation=ref(''),integrity=ref<any>()
const merge=ref<any>()
function mergeRules(){
  run(async()=>{
    const result=await props.request('ruleMergeConfirm',{confirmation:merge.value.confirmation})
    modal.value=''
    await list()
    message.value=result.count?result.count+' Regelpaare zusammengeführt. Sicherung: '+result.backup:'Keine Änderungen.'
    emit('update')
  })
}
const titles:Record<string,string>={merge:'Regelpaare zusammenführen',create:'Neuer Assay',clone:'Regel duplizieren',details:'Regeldetails',actions:'Regel verwalten',
 integrity:'Integrität des Regelkatalogs',deactivate:'Regel deaktivieren',discard:'Entwurf verwerfen',delete:'Endgültig löschen',trash:'In Papierkorb verschieben'}
const explanations:Record<string,string>={deactivate:'Die Regel wird nicht mehr für neue Importe verwendet.',
 discard:'Nur der gespeicherte Entwurf und sein Prüfnachweis werden entfernt. Aktive Regel und Verlauf bleiben erhalten.',
 delete:'Nur bei noch nie aktivierten Regeln möglich. Diese Löschung lässt sich nicht rückgängig machen.',
 trash:'Dieser Eintrag wird in den Papierkorb verschoben.'}
const filtered=computed(()=>rows.value.filter(r=>(!filter.value.length||filter.value.includes(state[r.kind]))&&
  [r.name,r.key,r.file,...(r.keys||[])].join(' ').toLowerCase().includes(q.value.toLowerCase()))
  .sort((a,b)=>String(a[sort.value]).localeCompare(String(b[sort.value]),'de',{numeric:true})*(reverse.value?-1:1)))
function order(k:string){reverse.value=k===sort.value&&!reverse.value;sort.value=k}
function creation(clone=false,wizard=false){
  if(!clone)row.value=undefined
  name.value=key.value=error.value=''
  guided.value=wizard
  include.value=true
  discovery.value=null
  modal.value=clone?'clone':'create'
}
function manage(r:any){row.value=r;modal.value='actions';error.value=''}
async function list(){rows.value=await props.request('ruleList')}
function editor(r:any,guide=false){
  if(r.kind==='trash'){manage(r);return}
  run(async()=>{guided.value=guide;editing.value=await props.request('ruleOpen',{id:r.id});modal.value=''})
}
function create(){
  run(async()=>{
    editing.value=await props.request('ruleCreate',{id:row.value?.id,name:name.value,key:key.value,
      include:include.value,usePdf:!!discovery.value})
    modal.value=''
  })
}
function discover(){
  run(async()=>{
    const result=await props.request('ruleDiscover')
    if(!result)return
    discovery.value=result
    key.value=name.value=''
    if(result.candidates.length===1){key.value=result.candidates[0].key;name.value=result.candidates[0].name}
  })
}
function prepare(operation:string){
  run(async()=>{
    confirmation.value=(await props.request('rulePrepare',{id:row.value.id,operation})).confirmation
    modal.value=operation
  })
}
function confirm(){
  run(async()=>{
    rows.value=await props.request('ruleConfirm',{id:row.value.id,confirmation:confirmation.value})
    modal.value=''
    message.value='Regelkatalog aktualisiert.'
    emit('update')
  })
}
function close(activated:boolean){
  editing.value=null
  if(props.identity){emit('back');emit('update');return}
  run(async()=>{await list();if(activated){message.value='Regel aktiviert.';emit('update')}})
}
onMounted(()=>run(async()=>{
  await list()
  if(props.diagnosis)editing.value=await props.request('ruleDiagnosis',{id:props.diagnosis})
  else if(props.identity)editing.value=await props.request('ruleIdentity',{id:props.identity})
}))
</script>
<template>
  <AssayProcessing v-if="processingOpen" :request="request" @back="processingOpen=false" @profiles="$emit('profiles')"/>
  <div v-else class="ruleList">
    <div class="bar">
      <div><h2>Assay-Regeln</h2><p>{{filtered.length}} von {{rows.length}} Einträgen</p></div>
      <div class="actions">
        <button @click="processingOpen=true">Verarbeitung</button>
        <button title="Aktualisieren" :disabled="busy" @click="run(list)"><Icon name="refresh"/></button>
        <button @click="run(async()=>{integrity=await request('ruleIntegrity');modal='integrity'})">Integrität prüfen</button>
        <button @click="run(async()=>{merge=await request('ruleMergePreview');modal='merge'})">Regelpaare prüfen</button>
        <button @click="creation(false,true)">Geführter Modus</button>
        <button class="primary" @click="creation()"><Icon name="plus"/> Neuer Assay</button>
      </div>
    </div>
    <div class="notice problem" v-if="error&&!modal" role="alert">{{error}}</div>
    <div v-if="message" class="notice">{{message}}</div>
    <article :inert="busy">
      <div class="ruleFilters">
        <input v-model="q" aria-label="Regeln durchsuchen" type="search" placeholder="Assay suchen …">
        <button v-for="s in statuses" :key="s" :aria-pressed="filter.includes(s)"
          @click="filter=filter.includes(s)?filter.filter(i=>i!==s):[...filter,s]">{{s}}</button>
        <button class="plain" @click="filter=[];q=''">Filter löschen</button>
      </div>
      <table>
        <thead><tr><th v-for="(label,k) in {name:'Assay',type:'Status',fields:'Felder'}" :key="k">
          <button class="link" @click="order(String(k))">{{label}} {{sort===k?(reverse?'↓':'↑'):''}}</button></th><th>Aktionen</th></tr></thead>
        <tbody><tr v-for="r in filtered" :key="r.id" @contextmenu.prevent="manage(r)" @dblclick="editor(r)">
          <td><button class="link" @click="editor(r)">{{r.name||r.file}}</button>
            <small v-if="r.keys?.length>1">{{r.keys.join(' · ')}}</small>
            <small v-if="!r.valid">{{r.error||'Bitte prüfen'}}</small></td>
          <td><span :class="['chip',r.kind]">{{state[r.kind]}}</span></td><td>{{r.fields}}</td>
          <td><div class="actions"><button v-if="r.kind!=='trash'" @click="editor(r)">{{['draft','active'].includes(r.kind)?'Bearbeiten':'Als Entwurf'}}</button>
            <button :aria-label="'Aktionen für '+r.name" @click="manage(r)">•••</button></div></td>
        </tr></tbody>
      </table>
      <p v-if="!filtered.length">{{busy?'Regeln werden geladen …':'Keine passenden Regelwerke.'}}</p>
    </article>
  </div>
  <Teleport to="body">
    <RuleEditor v-if="editing" :initial="editing" :guided="guided" :request="request" :identity="!!identity" @close="close"/>
    <RuleDialog v-if="modal" :title="titles[modal]" @close="modal='';error=''" :busy="busy">
      <div v-if="error" class="bad" role="alert">{{error}}</div>
      <template v-if="modal==='actions'">
        <h3>{{row.name||row.file}} · {{state[row.kind]}}</h3>
        <div class="ruleOptions">
          <button v-if="row.kind!=='trash'" class="primary" @click="editor(row)">{{['draft','active'].includes(row.kind)?'Im Editor bearbeiten':'Als Entwurf wiederherstellen'}}</button>
          <button v-if="['active','draft'].includes(row.kind)" @click="editor(row,true)">Geführt bearbeiten</button>
          <button v-if="row.kind==='active'" @click="creation(true)">Regel duplizieren</button>
          <button @click="modal='details'">Details anzeigen</button>
          <button v-if="row.kind==='active'" @click="prepare('deactivate')">Deaktivieren</button>
          <button v-if="row.kind==='draft'" @click="prepare('discard')">Entwurf verwerfen</button>
          <button v-if="['draft','inactive'].includes(row.kind)" @click="prepare('trash')">In Papierkorb verschieben</button>
          <button v-if="row.kind==='draft'" class="danger" @click="prepare('delete')">Endgültig löschen · nur nie aktiv</button>
        </div>
      </template>
      <template v-else-if="modal==='details'">
        <h3>{{row.name}}</h3><p>{{row.file}} · Kennungen {{row.keys?.join(', ')||row.key}} · {{row.fields}} Felder</p>
        <p>{{row.modified}} {{row.error}}</p><code>{{row.sha}}</code>
      </template>
      <template v-else-if="modal==='merge'">
        <p v-if="!merge.pairs.length">Keine getrennten Standardpaare vorhanden.</p>
        <p v-for="pair in merge.pairs" :key="pair.primary"><b>{{pair.name}}</b> · {{pair.primary}} + {{pair.secondary}}
          <small>{{pair.reason?'Bleibt getrennt: '+pair.reason:'Identische Regel · wird zusammengeführt'}}</small></p>
        <template v-if="merge.pairs.some((p:any)=>!p.reason)">
          <p>Der aktuelle Regelbestand wird zuerst gesichert. Ergebnisse und Statistik bleiben je Kennung getrennt.</p>
          <div class="ruleLine"><button @click="modal=''">Abbrechen</button><button class="primary" @click="mergeRules">Sichern und zusammenführen</button></div>
        </template>
      </template>
      <template v-else-if="modal==='integrity'">
        <h3>{{Object.values(integrity).every(v=>!(v as any).length)?'Keine Auffälligkeiten':'Katalog prüfen'}}</h3>
        <pre>{{JSON.stringify(integrity,null,2)}}</pre>
      </template>
      <div v-else-if="['create','clone'].includes(modal)" class="ruleOptions">
        <p v-if="row">Vorlage: {{row.name}}</p>
        <button @click="discover">Test-PDF laden {{discovery?.file||''}}</button>
        <button v-for="c in discovery?.candidates" :key="c.key" @click="key=c.key;name=c.name">{{c.name}} · {{c.key}}</button>
        <label>Assayname<input v-model.trim="name"></label>
        <label>Herstellerkennung<input v-model.trim="key" placeholder="z. B. (1234)"></label>
        <label v-if="row"><input type="checkbox" v-model="include"> Alle Extraktionsfelder übernehmen</label>
        <label><input type="checkbox" v-model="guided"> Geführt Feld für Feld bearbeiten</label>
        <button class="primary" @click="create" :disabled="!key||!name">Entwurf anlegen</button>
      </div>
      <template v-else>
        <h3>{{row.name}} · {{row.file}}</h3><p>{{explanations[modal]}}</p>
        <p v-if="row.keys?.length>1">Gilt für alle Kennungen: {{row.keys.join(', ')}}</p>
        <div class="ruleLine"><button @click="modal=''">Abbrechen</button><button class="danger" @click="confirm">{{titles[modal]}}</button></div>
      </template>
    </RuleDialog>
  </Teleport>
</template>
