<script setup lang="ts">
import {ref,onMounted} from 'vue'
import {useTask} from './useTask'
import type {Request} from './bridge'
import Profile from './Profile.vue'
const props=defineProps<{request:Request;initial?:any}>()
const emit=defineEmits<{saved:[];processing:[]}>()
const {run,busy,error,message}=useTask()
const data=ref<any>(),seed=ref<any>()
const owner=(key:string)=>Object.keys(data.value.assays).find(k=>data.value.assays[k].keys.includes(key))
const dev=(id:string)=>data.value.inventory.devices.find((d:any)=>d.device_id===id)?.display_name||id
function save(args:object){
  run(async()=>{
    data.value=await props.request('saveProfile',{ticket:data.value.ticket,...args})
    seed.value=null
    message.value='Prüfprofil gespeichert. Bestehende Abschlüsse bleiben unverändert.'
    emit('saved')
  })
}
onMounted(()=>run(async()=>{
  data.value=await props.request('settings')
  if(props.initial)seed.value={key:owner(props.initial.identifier),device:props.initial.deviceId}
}))
</script>
<template>
  <div class="stack" :inert="busy">
    <p v-if="error" role="alert" class="notice problem">{{error}}</p>
    <p v-if="message" class="notice">{{message}}</p>
    <template v-if="seed">
      <div><button @click="seed=null;error=''">← Alle Prüfprofile</button></div>
      <Profile :data="data" :seed="seed" @save="save"/>
    </template>
    <article v-else-if="data">
      <div class="bar"><h2>Prüfprofile · {{data.profiles.length}}</h2>
        <button class="primary" @click="seed={}">Neues Prüfprofil</button></div>
      <p>Ein Profil für alle bestätigten Kennungen eines Tests am selben Gerät. Die Messreihen bleiben getrennt.</p>
      <table v-if="data.profiles.length"><thead><tr><th>Test / Profil</th><th>Gerät</th><th>Kontrollen</th><th></th></tr></thead>
        <tbody><tr v-for="r in data.profiles" :key="r.version">
          <td><b>{{data.assays[owner(r.value.assay_key)||'']?.name||r.value.name}}</b><small>{{r.value.name}} · Fassung {{r.version}}</small></td>
          <td>{{dev(r.value.device_id)}}</td><td>{{r.value.controls.map((c:any)=>c.name).join(' · ')}}</td>
          <td><div class="actions"><button @click="seed={version:r.version}">Bearbeiten</button>
            <button @click="seed={template:r.version,device:r.value.device_id}">Als Vorlage</button></div></td>
        </tr></tbody></table>
      <p v-else>Noch kein Profil. Ein aktives Gerät kannst du unter Einstellungen → Geräte anlegen.</p>
      <button class="plain" @click="$emit('processing')">Verarbeitung in der RuleSuite →</button>
    </article>
    <p v-else-if="busy">Prüfprofile werden geladen …</p>
  </div>
</template>
