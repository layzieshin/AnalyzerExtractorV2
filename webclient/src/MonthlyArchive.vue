<script setup lang="ts">
import {ref,onMounted} from 'vue'
import {useTask} from './useTask'
import type {Request} from './bridge'
import ConfirmAction from './ConfirmAction.vue'
const props=defineProps<{request:Request}>()
defineEmits<{back:[]}>()
const {run,busy,error,message}=useTask()
const context=ref<any>(),cutoff=ref(''),selected=ref<string[]>([]),pending=ref(''),source=ref<any>()
const acknowledged=ref<string[]>([])
let initial=true
async function start(){
  initial=true
  context.value=await props.request('archiveStart')
  cutoff.value ||= context.value.cutoff
  selected.value=[]
}
onMounted(()=>run(start))
function ask(action:string,file?:any){acknowledged.value=[];error.value='';pending.value=action;source.value=file}
function submit(action:string,file?:any){
  run(async()=>{
    const args={confirmedSkips:acknowledged.value,ticket:context.value.ticket,cutoff:cutoff.value,pdf:file?.id,confirm:pending.value===action,selected:selected.value}
    const result=await props.request(action,args)
    pending.value=''
    if(result==null)return
    if(typeof result==='number'){
      message.value=result+(action==='archiveCommit'?' Gruppe(n) archiviert.':' Vorgang/Vorgänge abgeglichen.')
      await start()
    }else{
      const kept=new Set(context.value.groups?.filter((g:any)=>selected.value.includes(g.id)).map((g:any)=>g.choice))
      selected.value=result.groups.filter((g:any)=>g.eligible&&(initial?!g.standalone:kept.has(g.choice))).map((g:any)=>g.id)
      if(!initial)message.value='Nur unveränderte Auswahlen wurden übernommen. Neue und geänderte Gruppen bitte auswählen.'
      initial=false
      context.value={...context.value,...result}
    }
  })
}
</script>
<template>
  <div class="bar"><button @click="$emit('back')" :disabled="busy">← Berichte</button><h2>Monatsarchiv</h2>
    <button @click="ask('archiveRecover')" :disabled="busy||!context">Wiederaufnahme</button></div>
  <p v-if="busy">Dateien und Nachweise werden geprüft …</p>
  <div class="notice problem" v-if="error&&!pending" role="alert">{{error}} <button @click="run(start)">Neu starten</button></div>
  <div class="notice" v-if="message">{{message}}</div>
  <article v-if="context" :inert="busy">
    <div class="bar"><h2>Läufe nach Messdatum</h2><div class="actions">
      <label>Bis einschließlich <input type="date" v-model="cutoff" @input="context.groups=undefined;selected=[]"></label>
      <button class="primary" :disabled="!context.folder||!cutoff" @click="submit('archivePreview')">Vorschau prüfen</button>
    </div></div>
    <p>{{context.folder||'Bitte in den Einstellungen einen Eingangsordner festlegen.'}}</p>
    <p v-if="!context.groups">Die Vorschau prüft PDF, RES und Validierung. Sie verschiebt keine Dateien.</p>
    <template v-else>
      <div class="bar"><strong>{{selected.length}} von {{context.groups.length}} Gruppen ausgewählt</strong>
        <button class="primary" :disabled="!selected.length" @click="ask('archiveCommit')">Auswahl archivieren …</button></div>
      <p v-if="!context.groups.length">Keine passenden Läufe im Eingang.</p>
      <section v-for="group in context.groups" :key="group.id" class="plate">
        <div class="bar"><label><input type="checkbox" v-model="selected" :value="group.id" :disabled="!group.eligible">
          <strong>{{group.plate||'Platte unbekannt'}}</strong> · {{group.date}}</label>
          <b :class="group.eligible?'okText':'attention'">{{group.eligible?'Bereit':'Gesperrt'}}</b></div>
        <p v-if="group.skipped?.length" class="attention">Vollständig übersprungen: {{group.skipped.join(', ')}} · Bestätigung erforderlich</p>
        <p>Ziel: {{group.target}} · RES im Unterordner res</p>
        <p class="attention" v-if="group.reasons.length">{{group.reasons.join(' · ')}}</p>
        <div class="bar plateFile" v-for="file in group.files" :key="file.file">
          <span>{{file.file}} {{file.stored?'· Bereits archiviert':file.exception?'· Ohne RES':file.assigned?'· RES zugeordnet':''}}</span>
          <div class="actions" v-if="file.kind==='pdf'">
            <button @click="submit('archiveAssign',file)">RES zuordnen</button>
            <button v-if="file.canOmit" @click="ask('archiveExcept',file)">Ohne RES …</button>
          </div>
        </div>
      </section>
    </template>
  </article>
  <ConfirmAction v-if="pending" :disabled="pending==='archiveCommit'&&context.groups.some((g:any)=>selected.includes(g.id)&&g.skipped?.length&&!acknowledged.includes(g.id))" :busy="busy" :error="error" @cancel="pending='';error=''" @confirm="submit(pending,source)"
    :title="pending==='archiveExcept'?'Ausnahme für eine PDF':pending==='archiveCommit'?'Archivierung bestätigen':'Wiederaufnahme bestätigen'"
    :action="pending==='archiveExcept'?'Ohne RES prüfen':pending==='archiveCommit'?'Jetzt archivieren':'Fortsetzen'">
    <p v-if="pending==='archiveExcept'">{{source.file}} ohne RES archivieren? Diese Ausnahme wird mit Kürzel und Zeitpunkt vermerkt. Anschließend wird die Vorschau neu geprüft.</p>
    <template v-else-if="pending==='archiveCommit'">
      <p>{{selected.length}} Gruppe(n) bis {{cutoff}}: Erst werden alle Dateien einer Gruppe kopiert und geprüft. Erst danach werden die Originale aus dem Eingang entfernt.</p>
      <div class="archiveCheck">
        <template v-for="group in context.groups" :key="group.id">
          <div class="plate" v-if="selected.includes(group.id)">
            <b>{{group.plate}} · {{group.date}}</b>
            <label v-if="group.skipped?.length" class="notice"><input type="checkbox" v-model="acknowledged" :value="group.id">
              Vollständig übersprungen: {{group.skipped.join(', ')}}. Ablage ohne Ergebnis ausdrücklich bestätigen.</label>
            <div v-for="f in group.files" :key="f.file">{{f.file}} <strong v-if="f.exception">· Ohne RES</strong>
            <small v-if="f.stored">· Bereits archiviert</small></div>
          </div>
        </template>
      </div>
    </template>
    <p v-else>Nur bereits bestätigte Archivvorgänge nach Prüfung der Quellen und Ziele fortsetzen?</p>
  </ConfirmAction>
</template>
