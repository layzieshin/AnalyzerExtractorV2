<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import type {Request} from './bridge'
type Row={key:string;identity:string;month:number;file:string;res:boolean;path:string;state:string;note:string;selected:boolean;selectable:boolean}
const props=defineProps<{request:Request;root:string;initials:string;leaving:boolean;openCount:number}>()
const emit=defineEmits<{running:[boolean];finished:[];settings:[]}>()
const rows=ref<Row[]>([]),problems=ref<string[]>([]),show=ref(true),loading=ref(false)
const busy=ref(false),paused=ref(false),stop=ref(false),automatic=ref(false),allowed=ref(false)
const error=ref(''),rule=ref(''),ticket=ref(''),done=ref(0),total=ref(0),validated=ref(0),current=ref('')
const selected=computed(()=>rows.value.filter(r=>r.selected&&r.selectable))
const months=computed(()=>[...new Set(rows.value.map(r=>r.month))].map(month=>{
  const all=rows.value.filter(r=>r.month===month),regular=all.filter(r=>r.selectable&&!r.res)
  return {month,title:all[0].path.split(/[\\/]/)[0],all,regular,checked:regular.length>0&&regular.every(r=>r.selected),
    issues:all.filter(r=>r.state==='problem'||r.res&&r.selectable).length,
    known:all.filter(r=>r.state==='known').length}
}))
const restored=ref(0)
let sequence=0
async function scan(retain=false){
  const selection=retain && rows.value.length>0
    ? new Set(selected.value.map(r=>r.identity)) : null
  const seq=++sequence
  error.value='';rows.value=[];problems.value=[];automatic.value=paused.value=false
  done.value=total.value=validated.value=0
  if(!props.root){loading.value=false;return}
  loading.value=true
  try {
    let v=await props.request('yearStart',{verifyFiles:retain})
    while(v.pending && seq===sequence && !props.leaving){
      await new Promise(resolve=>setTimeout(resolve,300))
      if(seq!==sequence||props.leaving)return
      v=await props.request('yearPoll',{ticket:v.ticket})
    }
    if(seq!==sequence||props.leaving)return
    restored.value=v.restored||0;ticket.value=v.ticket;rows.value=v.rows;allowed.value=v.allowed;rule.value=v.rule;problems.value=v.problems
    if(selection)for(const row of rows.value)row.selected=row.selectable&&selection.has(row.identity)
    show.value=!!(selected.value.length||problems.value.length||rows.value.some(r=>r.res||r.state==='problem'))
  } catch(e){if(seq===sequence)error.value=(e as Error).message}
  finally{if(seq===sequence)loading.value=false}
}
watch(()=>props.root,()=>scan(),{immediate:true})
async function start(){
  if(!selected.value.length||busy.value)return
  if(!paused.value){total.value=selected.value.length;done.value=validated.value=0}
  restored.value=0;busy.value=true;stop.value=paused.value=false;emit('running',true);error.value=''
  try{
    for(const row of selected.value){
      if(stop.value||props.leaving)break
      current.value=row.path
      const result=await props.request('yearNext',{ticket:ticket.value,key:row.key,automatic:automatic.value,begin:done.value===0?selected.value.map(r=>r.key):undefined})
      validated.value+=result.automatic
      row.state=['DONE','skipped','Vollständig übersprungen'].includes(result.status)?'known':'problem'
      row.note=result.note||({DONE:'Importiert',skipped:'Bereits verarbeitet'} as Record<string,string>)[result.status]||result.status
      row.selected=row.selectable=false;done.value++
    }
    paused.value=!!selected.value.length
  }catch(e){error.value=(e as Error).message;ticket.value=''}
  finally{busy.value=false;emit('running',false);current.value='';if(!paused.value)automatic.value=false;emit('finished')}
}
</script>
<template>
  <article class="annual">
    <div class="bar"><h2>Monatsimport {{root.split(/[\\/]/).pop()}}</h2>
      <button v-if="!root" @click="emit('settings')">Jahresordner wählen</button>
      <template v-else-if="!busy">
        <button class="plain" :disabled="loading||paused" @click="scan(true)">Neu prüfen</button>
        <button @click="show=!show">{{show?'Später':'Auswahl zeigen'}}</button>
      </template>
    </div>
    <p v-if="!root">Abgelegte Berichte einlesen. Die Dateien bleiben im Jahresordner.</p>
    <p v-if="loading" role="status">Prüfe Monatsordner …</p>
    <p v-if="error" class="problem" role="alert">{{error}} Bitte neu prüfen.</p>
    <template v-if="root && !loading && show">
      <small>{{root}} · nur lesen · „Neu prüfen“ vergleicht auch die Dateiinhalte bereits erfasster PDFs.</small>
      <p v-if="restored" role="status">Unterbrochene Auswahl · ursprünglich {{restored}} PDFs. Nur unveränderte offene Dateien sind wieder markiert. Automatik neu wählen.</p>
      <p v-for="p in problems" :key="p" class="problem">{{p}}</p>
      <p v-if="!rows.length&&!error">Keine PDFs in Monatsordnern gefunden.</p>
      <template v-else-if="rows.length">
        <div v-if="total" role="status"><progress :value="done" :max="total"/>
          {{done}} von {{total}} bearbeitet · {{validated}} Messungen automatisch validiert
          <small v-if="busy">{{current}}</small>
          <small v-else>Am Prüfplatz insgesamt offen: {{openCount}}</small>
        </div>
        <div class="bar">
          <label><input v-model="automatic" type="checkbox" :disabled="!allowed||busy||paused">
            Für diesen Import automatisch validieren</label>
          <button v-if="busy" :disabled="stop" @click="stop=true">{{stop?'Pausiert nach dieser Datei …':'Nach dieser Datei pausieren'}}</button>
          <button v-else class="primary" :disabled="!selected.length||!ticket" @click="start">
            {{selected.length}} PDFs {{paused||restored?'weiterverarbeiten':'importieren'}}
          </button>
        </div>
        <small>{{allowed?initials+' · '+rule:'Automatik in Einstellungen ausgeschaltet'}} · Fortsetzungen bleiben manuell.</small>
        <div v-for="m in months" :key="m.month" class="month">
          <label><input type="checkbox" :disabled="busy||paused||!m.regular.length" :checked="m.checked"
             :indeterminate="!m.checked&&m.regular.some(r=>r.selected)"
             @change="m.regular.forEach(r=>r.selected=!m.checked)">{{m.title}}</label>
          <details>
            <summary>{{m.regular.length}} offen · {{m.known}} erfasst · {{m.issues}} zu prüfen</summary>
            <label v-for="r in m.all" :key="r.key" :class="{attention:r.res||r.state==='problem'}">
              <input v-if="r.selectable" v-model="r.selected" :disabled="busy||paused" type="checkbox">
              {{r.res?'RES · ':''}}{{r.file}} · {{r.note||(r.res?'Fundort prüfen':'Neu')}}
            </label>
          </details>
        </div>
      </template>
    </template>
  </article>
</template>
<style scoped>
.annual{overflow-wrap:anywhere}.annual .bar{flex-wrap:wrap;gap:8px}.annual small{display:block;color:#46607a;margin:5px 0}
.month{display:grid;grid-template-columns: minmax(115px,20%) 1fr;border-top:1px solid #dce6ee;padding:10px 0;gap:8px}
.month summary{cursor:pointer;color:#16686b}.month label{display:block;padding:3px 0}.month input{margin-right:7px}
progress{width:100%;accent-color:#147476}
@media(max-width:900px){.month{grid-template-columns:1fr}}
</style>
