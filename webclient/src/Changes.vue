<script setup lang="ts">
import {ref,onMounted} from 'vue'
import type {Request} from './bridge'
import {useTask} from './useTask'
const props=defineProps<{request:Request}>()
const emit=defineEmits<{update:[];edit:[string]}>()
const {busy,run,error,message}=useTask()
const cases=ref<any[]>([]),all=ref(false)
function load(action='changes',row?:any,index=0){
  run(async()=>{
    const items=await props.request(action,{id:row?.id,index,method:row?.method,name:row?.name,token:row?.test?.token})
    if(action==='testShared'){row.test=items;return}
    if(action==='linkShared')message.value='Kennung zugeordnet. Jetzt diesen Fall erneut verarbeiten.'
    cases.value=items.map((c:any)=>({...c,method:'copy',index:c.candidates.length===1?0:-1}))
    if(action==='assign')message.value='Entwurf angelegt. Die Regel ist noch nicht aktiv.'
    if(action!=='changes') emit('update')
  })
}
onMounted(()=>load())
</script>
<template>
  <div class="bar"><h2>Neue Herstellerkennungen</h2><div class="actions">
    <label><input type="checkbox" v-model="all"> Erledigte zeigen</label>
    <button @click="load()" :disabled="busy">Aktualisieren</button>
  </div></div>
  <p v-if="error" role="alert" class="warn">{{error}}</p><div v-if="message" class="notice">{{message}}</div>
  <article v-if="busy">Lädt …</article>
  <article v-else-if="!cases.some(c=>all||!c.done)">Keine offenen Änderungen.</article>
  <article v-for="row in cases.filter(c=>all||!c.done)" :key="row.id" :inert="busy">
    <div class="bar"><h2>{{row.name}}</h2><span class="badge">{{row.status}}</span></div>
    <p>Neue Kennung: {{row.identifier}}</p>
    <div class="bar" v-for="(source,i) in row.sources" :key="i">
      <div>{{source.file}} · {{source.status}}<small>{{source.message}}</small></div>
      <button v-if="source.available" @click="load('openSource',row,+i)">PDF öffnen</button>
      <button v-else @click="load('findSource',row,+i)">PDF wiederfinden</button>
    </div>
    <button v-if="row.retry" @click="load('retry',row)">Diesen Fall erneut verarbeiten</button>
    <button v-else-if="row.draft && !row.done" class="primary" @click="$emit('edit',row.id)">In RuleSuite prüfen</button>
    <div v-else-if="!row.done" class="actions">
      <select aria-label="Bisheriger Assay" v-model="row.index" @change="row.test=null"><option :value="-1">Assay auswählen</option>
        <option v-for="(a,i) in row.candidates" :key="i" :value="+i">{{a.name}} · {{a.identifier}}</option></select>
      <button class="primary" :disabled="row.index<0" @click="load('testShared',row,row.index)">Bestehende Regel prüfen</button>
    </div>
    <template v-if="row.test">
      <section v-for="(report,i) in row.test.reports" :key="i">
        <h3>{{report.file}} · {{report.ok?'Vollständig':'Zuordnung nicht möglich'}}</h3>
        <table><tbody><tr v-for="(value,field) in report.fields" :key="field">
          <th>{{field}}</th><td>{{value==null||value===''?'Nicht gefunden':value}}</td>
        </tr></tbody></table>
      </section>
      <p v-if="row.test.ok">Eine Regel für beide Kennungen. Die Statistik bleibt getrennt.</p>
      <p v-else>Bitte die PDF prüfen oder eine eigene Regelvariante erstellen.</p>
      <button class="primary" v-if="row.test.ok" @click="load('linkShared',row,row.index)">Kennung {{row.identifier}} verbindlich zuordnen</button>
    </template>
    <div v-if="!row.done&&!row.draft&&!row.retry" class="actions">
      <select aria-label="Startpunkt" v-model="row.method"><option value="copy">Regel kopieren</option><option value="blank">Leer beginnen</option></select>
      <button :disabled="row.index<0" @click="load('assign',row,row.index)">Eigene Regelvariante erstellen</button>
    </div>
  </article>
</template>
