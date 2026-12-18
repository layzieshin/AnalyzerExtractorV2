<script setup lang="ts">
import {ref,onMounted,computed} from 'vue'
import {useTask} from './useTask'
import type {Request} from './bridge'
import Profile from './Profile.vue'
const props=defineProps<{request:Request;initial?:string}>()
const emit=defineEmits<{update:[];year:[]}>()
const {run,busy,error,message}=useTask()
const section=ref(props.initial||'Autovalidierung'),data=ref<any>()
const paths=[['year_path','Monatsimport · Jahresordner'],['watch_input_path','Eingangsordner'],['watch_backup_path','Backupordner'],['sqlite_path','Ergebnisdatenbank']]
const fields=computed(()=>[...new Set<string>((Object.values(data.value.assays) as any[]).flatMap(a=>a.fields))].sort())
const supported=computed(()=>(Object.values(data.value.assays) as any[]).filter(a=>a.fields.includes(data.value.rule.field)&&a.fields.includes('VALIDATION')))
const year=ref('')
function save(action:string,args:object={}){
  run(async()=>{
    const previous=year.value
    data.value=await props.request(action,{ticket:data.value?.ticket,...args})
    year.value=data.value.config.year_path||''
    if(action==='saveSettings' && year.value && previous!==year.value)emit('year')
    else if(action!=='settings'){message.value='Gespeichert.';emit('update')}
  })
}
function path(key:string){
  run(async()=>{
    const result=await props.request('choosePath',{ticket:data.value.ticket,key})
    if(result.path) data.value.config[key]=result.path
  })
}
function add(){
  data.value.inventory.devices.push({device_id:'device-'+crypto.randomUUID().replaceAll('-',''),display_name:'',
    serial_number:'',lnr:'',eva:'',active:true})
}
onMounted(()=>save('settings'))
</script>
<template>
  <div class="bar">
    <div class="tabs"><button v-for="name in ['Import','Autovalidierung','Geräte','Prüfprofile']" :key="name"
      :aria-pressed="section===name" @click="section=name;message=error=''">{{name}}</button></div>
    <button class="plain" :disabled="busy" @click="save('settings')">Neu laden</button>
  </div>
  <p v-if="busy">Lädt …</p>
  <div class="notice problem" v-if="error" role="alert">{{error}}</div>
  <div class="notice" v-if="message" role="status">{{message}}</div>
  <div v-if="data" class="stack" :inert="busy">
    <template v-if="section==='Autovalidierung'">
      <article class="auto">
        <div class="bar">
          <div><h2>Autovalidierung</h2><p>Für neue manuelle Importe und den Ordnerimport dieser Sitzung.</p></div>
          <button role="switch" :aria-checked="data.rule.enabled" aria-label="Autovalidierung"
            @click="data.rule.enabled=!data.rule.enabled"><i/>{{data.rule.enabled?'Ein':'Aus'}}</button>
        </div>
        <div class="formGrid">
          <label>Prüffeld<select v-model="data.rule.field">
            <option v-if="!fields.includes(data.rule.field)" :value="data.rule.field">{{data.rule.field}} · nicht verfügbar</option>
            <option v-for="field in fields" :key="field">{{field}}</option>
          </select></label>
          <label>Erwarteter Wert<input v-model="data.rule.expected" maxlength="500" spellcheck="false"></label>
        </div>
        <div class="approval"><b>Exakte Übereinstimmung erforderlich</b>
          <p>Groß- und Kleinschreibung sowie Leerzeichen zählen. Zusätzlich muss das Gerät „Validationskriterien erfüllt“ melden.</p>
        </div>
        <details><summary>{{supported.length}} von {{Object.keys(data.assays).length}} aktiven Regeln enthalten beide erforderlichen Felder</summary>
          <p>{{supported.map(a=>a.name).join(' · ') || 'Keine passende Regel'}}</p></details>
        <div class="bar saveBar">
          <span>Gilt für alle Assays · keine rückwirkende Freigabe</span>
          <button class="primary" :disabled="!data.rule.expected.trim()||data.rule.enabled&&!supported.length"
            @click="save('saveAuto',{rule:data.rule})">Einstellungen speichern</button>
        </div>
      </article>
      <article>
        <h2>Was wird automatisch freigegeben?</h2>
        <p>Nur vollständige Messungen ohne offene Konflikte nach erfolgreichem Gesamtimport. Alle anderen bleiben zur Prüfung offen. Kontrollgrenzen werden nicht zusätzlich berechnet.</p>
        <p>Die Freigabe zählt für Statistik, QMMA und Archiv. Sie sperrt die Neuanalyse und wird mit dem Sitzungskürzel und der angewandten Regel dokumentiert.</p>
      </article>
    </template>
    <article v-if="section==='Import'">
      <div class="bar"><h2>Ordnerimport</h2>
        <button role="switch" aria-label="Ordnerimport" :aria-checked="data.config.watch_enabled" @click="data.config.watch_enabled=!data.config.watch_enabled"><i/>{{data.config.watch_enabled?'Ein':'Aus'}}</button>
      </div>
      <div class="formGrid">
        <label>Gerät<select v-model="data.config.device_id"><option :value="null">Standardgerät</option>
          <option v-for="d in data.inventory.devices" :key="d.device_id" :value="d.device_id" :disabled="!d.active">{{d.display_name||d.device_id}} · {{d.serial_number||d.lnr||d.eva||'unvollständig'}}</option>
        </select></label>
        <label>Ablage<select v-model="data.config.archive_mode"><option value="immediate">Sofort ins Backup</option><option value="monthly">Später im Monatsarchiv</option></select></label>
      </div>
      <p>Monatsimport: Jahresordner (z. B. 2026) auswählen. Beim Start werden abgeschlossene Monate und Nachzügler vorgeschlagen. Kein Verschieben, unabhängig von der Ordnerüberwachung.</p>
      <label v-for="[key,name] in paths" :key="key" class="path">{{name}}
        <input readonly :value="data.config[key]" :title="data.config[key]" placeholder="Nicht ausgewählt">
        <button @click="path(key)">Auswählen</button>
        <button v-if="key!=='sqlite_path'" @click="data.config[key]=''">Leeren</button>
      </label>
      <label><input type="checkbox" v-model="data.config.watch_recursive"> Unterordner einbeziehen</label>
      <p>Prüfintervall {{data.timing.scan_interval_s}} s · Wartezeit für stabile Dateien {{data.timing.stable_window_s}} s</p>
      <div class="bar saveBar"><span>Änderungen gelten nach dem Speichern.</span>
        <button class="primary" @click="save('saveSettings',{config:data.config})">Einstellungen speichern</button></div>
    </article>
    <article v-if="section==='Geräte'">
      <div class="bar"><h2>Geräteverwaltung</h2>
        <button v-if="data.migration" @click="save('migrate')">Altgeräte übernehmen</button>
        <button @click="add">Gerät hinzufügen</button></div>
      <section v-for="d in data.inventory.devices" :key="d.device_id" class="device">
        <div class="formGrid"><label>Name<input v-model="d.display_name" :placeholder="d.device_id"></label>
          <label>Seriennummer<input v-model="d.serial_number"></label><label>LNR<input v-model="d.lnr"></label><label>EVA<input v-model="d.eva"></label></div>
        <div class="actions"><label><input type="checkbox" v-model="d.active"> Aktiv</label>
          <label><input type="radio" v-model="data.inventory.default_device_id" :value="d.device_id" :disabled="!d.active"> Standardgerät</label></div>
      </section>
      <p>Vollständige Geräte benötigen einen Namen und mindestens eine Kennung.</p>
      <button class="primary" @click="save('saveInventory',{inventory:data.inventory})">Geräte speichern</button>
    </article>
    <Profile v-if="section==='Prüfprofile'" :data="data" :key="data.ticket" @save="args=>save('saveProfile',args)"/>
  </div>
</template>
