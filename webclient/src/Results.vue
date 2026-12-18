<script setup lang="ts">
import {computed,onMounted,ref,watch} from 'vue'
import {useTask} from './useTask'
import type {Request} from './bridge'
import Icon from './Icon.vue'
import MonthlyArchive from './MonthlyArchive.vue'
import {label} from './model'
const props=defineProps<{request:Request;reports:any[];selected:string}>()
defineEmits<{review:[string];update:[]}>()
const archive=ref(false),skips=ref<any[]>()
const {run,busy,error,message}=useTask()
const panel=ref<HTMLElement>()
const detail=ref<any>(),dupes=ref<any[]>(),duplicate=ref(''),fields=ref<any[]>([]),note=ref('')
const query=ref(''),assay=ref(''),status=ref(''),device=ref(''),lot=ref(''),from=ref(''),until=ref('')
const choices=(key:string)=>[...new Set(props.reports.flatMap(r=>r[key]).filter(Boolean))].sort()
const rows=computed(()=>props.reports.filter(r=>{
  const date=r.date.substring(0,10).split('.').reverse().join('-')
  return (!assay.value||r.assays.includes(assay.value)) && (!device.value||r.devices.includes(device.value)) &&
    (!status.value||r.validation===status.value) && (!lot.value||r.lots.includes(lot.value)) &&
    (!from.value||date>=from.value) && (!until.value||date<=until.value) &&
    [r.file,...r.assays,...r.lots,...r.devices].join(' ').toLowerCase().includes(query.value.toLowerCase())
}))
const index=ref(0), size=50
watch(rows,()=>{index.value=0})
watch([detail,dupes,index],()=>panel.value?.parentElement?.scrollTo(0,0),{flush:'post'})
function reset(){query.value=assay.value=device.value=status.value=lot.value=from.value=until.value=''}
function show(id:string,action='report'){run(async()=>{detail.value=await props.request(action,{id})})}
function duplicates(){run(async()=>{dupes.value=await props.request('duplicates');duplicate.value=''})}
function discard(){run(async()=>{
  dupes.value=await props.request('discard',{id:duplicate.value,note:note.value})
  duplicate.value=note.value=''
  message.value='Duplikat verworfen. Ursprüngliches Ergebnis unverändert.'
})}
onMounted(()=>{if(props.selected==='duplicates')duplicates();else if(props.selected)show(props.selected)})
watch(()=>props.reports,()=>{detail.value=undefined;dupes.value=undefined})
</script>
<template>
  <div class="notice problem" v-if="error" role="alert">{{error}}</div>
  <div class="notice" v-if="message">{{message}}</div>
  <p v-if="busy">Lädt …</p>
  <div ref="panel" class="stack" :inert="busy">
    <MonthlyArchive v-if="archive" :request="request" @back="archive=false;$emit('update')"/>
    <template v-else-if="detail">
      <div class="bar"><button @click="detail=undefined"><Icon name="left"/>Berichte</button><h2>{{detail.file}}</h2>
        <div class="actions"><button @click="show(detail.id,'findReport')">PDF wiederfinden</button>
          <button :disabled="!detail.available" @click="run(()=>request('openReport',{id:detail.id}))">PDF öffnen</button></div>
      </div>
      <article v-for="r in detail.runs" :key="r.target">
        <div class="bar"><div><h2>{{r.name}}</h2><small v-if="r.withoutStatistics && !r.failure">Ohne Statistik · gemäß Regel beim Import</small><p>{{r.device}} · Charge {{r.lot}} · {{r.revision?'Revision '+r.revision:'Original'}}</p></div>
          <strong v-if="r.conflict">Zuordnung prüfen</strong>
          <button v-else-if="!r.validation&&!r.failure" class="primary" @click="$emit('review',r.target)">{{r.pending?'Vergleich öffnen':'Zum Prüfplatz'}}</button>
        </div>
        <div class="approval" v-if="r.failure">
          <strong>Gesehen – Analysenlauf fehlgeschlagen · {{r.failure.initials}} · {{r.failure.seen_at}}</strong>
          <p>Analyse muss wiederholt werden · Von der Statistik ausgeschlossen</p>
          <p>{{r.failure.origin==='device'?'Analyzer':'Manuell'}}: {{r.failure.reason}}</p>
        </div>
        <div class="approval" v-if="r.validation">
          <strong>{{r.validation.rule?'Automatisch validiert':'Manuell validiert'}} · {{r.validation.by}} · {{r.validation.date}}</strong>
          <p v-if="r.validation.rule">{{r.validation.rule.field}} = {{r.validation.rule.expected}}<template v-if="r.validation.rule.field!=='VALIDATION'"> · Gerätestatus: {{r.validation.rule.status}}</template></p>
          <p v-else-if="r.validation.note">{{r.validation.note}}</p>
        </div>
        <details v-if="r.history.length"><summary>Validierungsverlauf</summary>
          <p v-for="(v,i) in r.history" :key="i">{{v.date}} · {{v.by}} · {{v.rule?'Automatisch':'Manuell'}} · {{v.rule?v.rule.field+' = '+v.rule.expected:v.note}}</p>
        </details>
        <div class="resultFields"><div v-for="f in r.fields" :key="f.key"><span>{{label(f.key)}}</span><b>{{f.value||'Fehlt'}}</b></div></div>
      </article>
    </template>
    <article v-else-if="dupes">
      <div class="bar"><h2>Offene Duplikate</h2><button @click="dupes=undefined">Zurück</button></div>
      <p v-if="!dupes.length">Keine offenen Duplikate.</p>
      <section v-for="d in dupes" :key="d.id">
        <button class="link" @click="run(async()=>{fields=await request('duplicate',{id:d.id});duplicate=d.id;note=''})">{{d.name}} · {{d.device}} · {{d.date}}</button>
        <template v-if="duplicate===d.id">
          <table><thead><tr><th>Feld</th><th>Bisher</th><th>Duplikat</th></tr></thead>
          <tbody><tr v-for="f in fields" :key="f.field_key" :class="{changed:f.changed}"><td>{{f.field_key}}</td><td>{{f.existing_value}}</td><td>{{f.candidate_value}}</td></tr></tbody></table>
          <div class="actions"><input placeholder="Begründung" v-model="note"><button @click="discard" :disabled="!note.trim()">Duplikat verwerfen</button></div>
        </template>
      </section>
    </article>
    <article v-else>
      <div class="bar"><h2>Berichte · {{rows.length}} von {{reports.length}}</h2>
        <div class="actions"><button @click="run(async()=>{skips=skips?undefined:await request('skippedImports')})">{{skips?'Protokoll schließen':'Übersprungene Tests'}}</button><button @click="archive=true">Monatsarchiv</button><button @click="duplicates">Duplikate</button><button @click="run(()=>request('output'))">Ausgabeordner</button></div></div>
      <section v-if="skips">
        <h3>Gemäß Regel nicht extrahiert</h3><p v-if="!skips.length">Keine übersprungenen Tests.</p>
        <div v-for="s in skips" class="plate"><b>{{s.file}} · {{s.status}}</b><p>{{s.assays.join(', ')}} · {{s.device}} · {{s.date}}</p></div>
      </section>
      <div class="filters">
        <input aria-label="Suche" type="search" v-model="query" placeholder="Bericht suchen">
        <select aria-label="Assay" v-model="assay"><option value="">Alle Assays</option><option v-for="a in choices('assays')" :key="a">{{a}}</option></select>
        <select aria-label="Gerät" v-model="device"><option value="">Alle Geräte</option><option v-for="d in choices('devices')" :key="d">{{d}}</option></select>
        <select aria-label="Status" v-model="status"><option value="">Alle Zustände</option><option v-for="s in choices('validation')" :key="s">{{s}}</option></select>
        <select aria-label="Charge" v-model="lot"><option value="">Alle Chargen</option><option v-for="l in choices('lots')" :key="l">{{l}}</option></select>
        <label>Von <input type="date" v-model="from"></label><label>Bis <input type="date" v-model="until"></label>
        <button class="plain" @click="reset">Filter löschen</button>
      </div>
      <table><thead><tr><th>Bericht</th><th>Assay / Gerät</th><th>Eingang</th><th>Validierung</th></tr></thead>
        <tbody><tr v-for="row in rows.slice(index,index+size)" :key="row.id">
          <td><button class="link" @click="show(row.id)">{{row.file}}</button></td>
          <td>{{row.assays.join(', ')}}<small>{{row.devices.join(' · ')}}</small></td>
          <td>{{row.date}}</td><td>{{row.validation}}<small>Import: {{row.status}}</small></td>
        </tr></tbody>
      </table>
      <p v-if="!rows.length">Keine passenden Berichte.</p>
      <div class="bar" v-if="rows.length>size">
        <button :disabled="!index" @click="index-=size">Zurück</button>
        <span>{{index+1}}–{{Math.min(index+size,rows.length)}} von {{rows.length}}</span>
        <button :disabled="index+size>=rows.length" @click="index+=size">Weiter</button>
      </div>
    </article>
  </div>
</template>
