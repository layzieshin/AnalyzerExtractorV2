<script setup lang="ts">
import {ref,onMounted} from 'vue'
import {useTask} from './useTask'
import type {Request} from './bridge'
import ConfirmAction from './ConfirmAction.vue'
const props=defineProps<{request:Request}>()
const emit=defineEmits<{go:[string,string?]}>()
const {run,busy,error,message}=useTask()
const jobs=ref<any[]>([]),row=ref<any>(),detail=ref<any>(),pending=ref(''),candidate=ref<any>()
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
    <article>
      <div class="bar"><h2>Fehlgeschlagene Verarbeitungen · {{jobs.length}}</h2>
        <div class="actions"><button @click="emit('go','results','duplicates')">Duplikate</button>
          <button @click="run(refresh)">Aktualisieren</button></div></div>
      <p v-if="busy">Diagnose wird geladen …</p>
      <p v-else-if="!jobs.length">Keine fehlgeschlagenen Aufträge.</p>
      <table v-if="jobs.length"><thead><tr><th>Datei</th><th>Fehlerart</th><th>Hinweis</th></tr></thead>
        <tbody><tr v-for="job in jobs" :key="job.id" :class="{chosen:row===job}">
          <td><button class="link" @click="select(job)">{{job.file}}</button></td><td>{{job.title}}</td><td>{{job.message}}</td>
        </tr></tbody></table>
    </article>
    <article v-if="detail">
      <div class="bar"><h2>{{row.file}}</h2>
        <button v-if="detail.identity" class="primary" @click="emit('go','changes')">In Änderungen klären</button>
        <button v-else-if="detail.retry" @click="error='';pending='diagnosisRetry'">Erneut versuchen …</button>
        <span v-else>Nur Anzeige</span>
      </div>
      <p>{{row.message}}</p>
      <details><summary>Technische Details</summary><p class="pre">{{detail.text}}</p><p class="pre">{{detail.context}}{{detail.truncated?' …':''}}</p></details>
      <section v-if="detail.candidates.length">
        <div class="bar"><h2>Assay-Kandidaten</h2><button @click="emit('go','rules')">RuleSuite öffnen</button></div>
        <div class="plate" v-for="c in detail.candidates" :key="c.id">
          <div class="bar"><strong>Hinweis: {{c.name}}</strong><span>{{c.known}} · Sicherheit: {{c.confidence}}</span>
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
