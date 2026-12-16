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
    const items=await props.request(action,{id:row?.id,index,method:row?.method,name:row?.name})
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
      <select aria-label="Bisheriger Assay" v-model="row.index"><option :value="-1">Assay auswählen</option>
        <option v-for="(a,i) in row.candidates" :key="i" :value="+i">{{a.name}} · {{a.identifier}}</option></select>
      <select aria-label="Startpunkt" v-model="row.method"><option value="copy">Regel kopieren</option><option value="blank">Leer beginnen</option></select>
      <button class="primary" :disabled="row.index<0" @click="load('assign',row,row.index)">Zuordnen und Entwurf anlegen</button>
    </div>
  </article>
</template>
