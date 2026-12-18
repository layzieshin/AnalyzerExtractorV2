<script setup lang="ts">
import {ref,onMounted,nextTick} from 'vue'
import {useTask} from './useTask'
import type {Request} from './bridge'
import ConfirmAction from './ConfirmAction.vue'
const props=defineProps<{request:Request}>()
const emit=defineEmits<{go:[string,string?]}>()
const {run,busy,error,message}=useTask()
const jobs=ref<any[]>([]),row=ref<any>(),detail=ref<any>(),pending=ref(''),candidate=ref<any>()
const testing=ref(false),template=ref(''),trial=ref<any>(),picker=ref<HTMLSelectElement>()
function choose(c:any){
  error.value='';message.value='';trial.value=null;template.value=''
  candidate.value=c;testing.value=true
  nextTick(()=>picker.value?.focus())
}
function test(copy=false){
  run(async()=>{
    const args={id:row.value.id,candidate:candidate.value.id,template:template.value}
    if(copy){
      const result=await props.request('diagnosisCopy',{...args,confirm:true,ticket:trial.value.ticket})
      emit('go','rules','trial:'+result.editor)
    }else{
      trial.value=null
      trial.value=await props.request('diagnosisTest',args)
    }
  })
}
async function refresh(){
  row.value=detail.value=null
  jobs.value=await props.request('diagnoses')
}
onMounted(()=>run(refresh))
function select(job:any){
  run(async()=>{detail.value=await props.request('diagnosis',{id:job.id});row.value=job})
}
function confirm(){
  run(async()=>{
    const result=await props.request(pending.value,{id:row.value.id,candidate:candidate.value?.id,confirm:true})
    pending.value=''
    if(typeof result==='string'){
      message.value=result==='created'?'Entwurf angelegt.':'Entwurf bereits vorhanden.'
    }else{
      message.value=result.status==='DONE'?'Erneut verarbeitet.':result.message||'Verarbeitung prüfen.'
      await refresh()
    }
  })
}
</script>
<template>
  <div class="notice problem" v-if="error&&!pending" role="alert">{{error}}</div>
  <div class="notice" v-if="message">{{message}}</div>
  <div class="stack" :inert="busy">
    <article v-if="testing" class="trial">
      <div class="bar"><h2>Regel testen · {{candidate.name}}</h2>
        <button @click="testing=false;trial=null;error=''">Abbrechen</button></div>
      <p>{{row.file}} · Nur dieser Abschnitt wird geprüft.</p>
      <div class="bar">
        <label>Aktive Vorlage
          <select ref="picker" v-model="template" @change="trial=null;error=''">
            <option value="">Bitte wählen</option>
            <option v-for="t in detail.templates" :key="t.id" :value="t.id">{{t.name}}</option>
          </select>
        </label>
        <button class="primary" :disabled="!template" @click="test()">Regel testen</button>
      </div>
      <p v-if="busy" role="status">Prüfung läuft …</p>
      <template v-if="trial">
        <div class="judgement" role="status" :class="trial.grade">
          <strong>{{trial.grade==='green'?'✓ Kompatibel':trial.grade==='yellow'?'△ Anpassung erforderlich':'× Nicht kompatibel'}}</strong>
          <p>{{trial.reason}}</p>
        </div>
        <div class="bar">
          <button @click="choose(candidate)">Andere Regel testen</button>
          <button class="primary" @click="test(true)">{{trial.grade==='green'?'Als Entwurf übernehmen':'Regel anpassen'}}</button>
        </div>
        <small>Erstellt eine Kopie für {{trial.name}}. Die Vorlage bleibt aktiv und unverändert.</small>
        <details v-for="head in [false,true]" :key="String(head)" :open="!head||trial.fields.some((f:any)=>f.header&&f.status!=='ok')">
          <summary>{{head?'Kopfdaten':'Assayspezifische Felder'}} · {{trial.fields.filter((f:any)=>f.header===head).length}}</summary>
          <div class="hit" v-for="f in trial.fields.filter((f:any)=>f.header===head)" :key="f.key">
            <b>{{f.key}}</b><span>{{f.value||'–'}}</span>
            <strong>{{f.status==='multiple'?'Mehrdeutig':f.status==='ok'?'Eindeutig':'Fehlt'}}</strong>
          </div>
        </details>
      </template>
    </article>
    <article v-if="!testing">
      <div class="bar"><h2>Diagnose · {{jobs.length}}</h2>
        <div class="actions"><button @click="emit('go','results','duplicates')">Duplikate</button>
          <button @click="run(refresh)">Aktualisieren</button></div></div>
      <p v-if="busy">Diagnose wird geladen …</p>
      <p v-else-if="!jobs.length">Keine fehlgeschlagenen Aufträge.</p>
      <table v-if="jobs.length"><thead><tr><th>Datei</th><th>Fehlerart</th><th>Hinweis</th></tr></thead>
        <tbody><tr v-for="job in jobs" :key="job.id" :class="{chosen:row===job}">
          <td><button class="link" @click="select(job)">{{job.file}}</button></td><td>{{job.title}}</td><td>{{job.message}}</td>
        </tr></tbody></table>
    </article>
    <article v-if="detail&&!testing">
      <div class="bar"><h2>{{row.file}}</h2>
        <button v-if="detail.identity" class="primary" @click="emit('go','changes')">In Änderungen klären</button>
        <button v-else-if="detail.retry" @click="error='';pending='diagnosisRetry'">Erneut versuchen …</button>
        <span v-else-if="detail.partial">Nur fehlende Abschnitte</span>
        <span v-else>Nur Anzeige</span>
      </div>
      <p>{{row.message}}</p>
      <details><summary>Technische Details</summary><p class="pre">{{detail.text}}</p><p class="pre">{{detail.context}}{{detail.truncated?' …':''}}</p></details>
      <section v-if="detail.candidates.length">
        <div class="bar"><h2>Assay-Kandidaten</h2><button @click="emit('go','rules')">RuleSuite öffnen</button></div>
        <div class="plate" v-for="c in detail.candidates" :key="c.id">
          <div class="bar"><strong>Hinweis: {{c.name}}</strong><span>{{c.known}} · Sicherheit: {{c.confidence}}</span>
            <button v-if="!detail.identity&&c.canCreate" class="primary" @click="choose(c)">Regel testen</button>
            <button v-if="detail.retry&&c.canCreate" @click="error='';candidate=c;pending='diagnosisDraft'">Entwurf anlegen …</button></div>
          <p>{{c.source}}</p>
        </div>
      </section>
    </article>
  </div>
  <ConfirmAction v-if="pending" :busy="busy" :error="error" @cancel="pending='';error=''" @confirm="confirm"
    :title="pending==='diagnosisRetry'?'Verarbeitung wiederholen':'Entwurf aus Kandidat'"
    :action="pending==='diagnosisRetry'?'Erneut versuchen':'Entwurf anlegen'">
    <p v-if="pending==='diagnosisRetry'">Nur {{row.file}} erneut verarbeiten? Keine automatische Validierung.</p>
    <p v-else>Für {{candidate.name}} einen Entwurf in der RuleSuite anlegen? Eine bestehende Regel wird nicht überschrieben.</p>
  </ConfirmAction>
</template>
<style scoped>
.trial{overflow-wrap:anywhere}.trial .bar{flex-wrap:wrap;gap:8px}.trial select,.trial label{max-width:100%}
.judgement{border-left:4px solid;padding:10px 14px;margin:12px 0}.judgement p{margin:4px 0}
.green{color:#075b50;background:#e4f6ef}.yellow{color:#794600;background:#fff2d6}.red{color:#932339;background:#ffedef}
.trial summary{cursor:pointer;padding:12px 0;font-weight:600}.hit{display:grid;grid-template-columns:1fr 1fr 100px;gap:8px;padding:8px 0;border-top:1px solid #dfe7ed}
</style>
