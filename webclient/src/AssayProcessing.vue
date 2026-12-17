<script setup lang="ts">
import {ref,computed,onMounted} from 'vue'
import {useTask} from './useTask'
import type {Request} from './bridge'
import ConfirmAction from './ConfirmAction.vue'
const props=defineProps<{request:Request}>()
defineEmits<{back:[];profiles:[]}>()
const {run,busy,error,message}=useTask()
const data=ref<any>(),draft=ref<any>(),q=ref(''),device=ref(''),filter=ref('')
const modes:Record<string,string>={statistics:'Mit Statistik',extract:'Ohne Statistik',skip:'Nicht extrahieren'}
const devices=computed(()=>data.value.inventory.devices)
const display=(id:string)=>devices.value.find((d:any)=>d.device_id===id)?.display_name||id
const rows=computed(()=>Object.keys(data.value.assays).map(test=>{
  const a=data.value.assays[test],p=data.value.policies[test]
  const override=p.exceptions[device.value]
  return {...a,test,p,mode:override||p.mode,origin:device.value?(override?'Geräteausnahme':'Standard'):
    Object.keys(p.exceptions).map(k=>display(k)+': '+modes[p.exceptions[k]]).join(' · ')||'Keine'}
}).filter(a=>(!filter.value||a.mode===filter.value)&&[a.name,...a.keys].join(' ').toLowerCase().includes(q.value.toLowerCase())))
function save(){
  run(async()=>{
    const {test,mode,exceptions,version}=draft.value
    data.value=await props.request('saveProcessing',{test,mode,version,ticket:data.value.ticket,
      exceptions:Object.fromEntries(Object.entries(exceptions).filter(([,v])=>v))})
    draft.value=null
    message.value='Verarbeitung für künftige Importe gespeichert.'
  })
}
onMounted(()=>run(async()=>{data.value=await props.request('settings')}))
</script>
<template>
  <div class="stack">
    <div class="bar"><button @click="$emit('back')">← Assay-Regeln</button><button @click="$emit('profiles')">Zu den Prüfprofilen →</button></div>
    <p v-if="error&&!draft" class="notice problem" role="alert">{{error}}</p><p v-if="message" class="notice">{{message}}</p>
    <article v-if="data">
      <h2>Assayverwaltung</h2><p>Verarbeitung pro Test · alle bestätigten Kennungen · ab dem nächsten Import</p>
      <div class="filters">
        <input type="search" aria-label="Suche" v-model="q" placeholder="Assay suchen">
        <select v-model="device" aria-label="Ansicht"><option value="">Alle Geräte</option>
          <option v-for="d in devices" :key="d.device_id" :value="d.device_id">{{display(d.device_id)}}</option></select>
        <select v-model="filter" aria-label="Verarbeitung"><option value="">Alle Modi</option>
          <option v-for="(label,k) in modes" :key="k" :value="k">{{label}}</option></select>
        <button @click="q=device=filter=''">Filter löschen</button>
      </div>
      <table><thead><tr><th>Aktiver Test</th><th>{{device?'Wirksamer Modus':'Standard'}}</th>
        <th>{{device?'Herkunft':'Geräteausnahmen'}}</th><th></th></tr></thead>
        <tbody><tr v-for="a in rows" :key="a.test"><td><b>{{a.name}}</b><small>{{a.keys.join(' · ')}}</small></td>
          <td :class="a.mode==='statistics'?'okText':'attention'">{{modes[a.mode]}}</td><td>{{a.origin}}</td>
          <td><button @click="draft=JSON.parse(JSON.stringify(a.p));error=''">Verarbeitung</button></td></tr></tbody>
      </table>
      <p v-if="!rows.length">Keine passenden aktiven Tests.</p>
    </article>
    <ConfirmAction v-if="draft" :title="data.assays[draft.test].name" action="Verarbeitung speichern" :busy="busy" :error="error"
      @confirm="save" @cancel="draft=null;error=''">
      <p>Für {{data.assays[draft.test].keys.join(' · ')}} · nur neue Importe. Bisherige Ergebnisse und Chargen bleiben erhalten.</p>
      <label>Standard für alle Geräte <select v-model="draft.mode">
        <option v-for="(label,k) in modes" :key="k" :value="k">{{label}}</option></select></label>
      <h3>Geräteausnahmen</h3>
      <label v-for="id in new Set<string>([...devices.map((d:any)=>d.device_id),...Object.keys(draft.exceptions)])" :key="id">
        {{display(id)}} <select v-model="draft.exceptions[id]">
          <option :value="undefined">Standard · {{modes[draft.mode]}}</option>
          <option v-for="(label,k) in modes" :key="k" :value="k">{{label}}</option></select>
      </label>
      <p>Ohne Statistik: Extraktion, Validierung und Export bleiben erhalten.</p>
      <p class="attention">Nicht extrahieren: Nur den Abschnitt protokollieren. Vollständig übersprungene PDFs bei der Monatsablage gesondert bestätigen.</p>
      <small v-if="draft.actor">Zuletzt geändert durch {{draft.actor}} · Version {{draft.version}}</small>
    </ConfirmAction>
  </div>
</template>
