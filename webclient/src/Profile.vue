<script setup lang="ts">
import QcTip from './QcTip.vue'
import {ref,computed} from 'vue'
const props=defineProps<{data:any;seed?:any}>()
const emit=defineEmits<{save:[object]}>()
const name=(prefix:string)=>prefix+'-'+crypto.randomUUID().replaceAll('-','')
const rules=['1_2s','1_3s','2_2s','R_4s','4_1s','10x']
const hints:Record<string,string>={
  "1_2s": "Warnung: Ein Wert liegt mehr als 2 SD von der Mitte entfernt, z. B. +2,3 SD.",
  "1_3s": "Ablehnung: Ein Wert liegt jenseits von 3 SD, z. B. −3,1 SD.",
  "2_2s": "Ablehnung: Zwei aufeinanderfolgende Werte derselben Kontrolle oder zwei Kontrollen im selben Lauf liegen auf derselben Seite jenseits von 2 SD, z. B. +2,1 und +2,4.",
  "R_4s": "Ablehnung: Im selben Lauf liegt eine Kontrolle über +2 SD und eine unter −2 SD, z. B. +2,3 und −2,1. Nicht zwischen Läufen.",
  "4_1s": "Ablehnung: Vier Werte auf derselben Seite jenseits von 1 SD, z. B. +1,2 / +1,3 / +1,4 / +2,1.",
  "10x": "Ablehnung: Zehn Werte durchgehend auf derselben Seite der Mitte, z. B. neunmal +0,5 und zuletzt +2,1 SD.",
  "IST": "Gemessener Wert dieser Kontrolle, z. B. PCQ1_IST. Nicht das Sollfeld.",
  "SOLL": "Zielwert dieser Kontrolle, z. B. PCQ1_SOLL. Nicht den Mittelwert einsetzen.",
  "MIN": "Untere Herstellergrenze derselben Kontrolle, z. B. PCQ1_MIN.",
  "MAX": "Obere Herstellergrenze derselben Kontrolle, z. B. PCQ1_MAX."
}
const template=ref(props.seed?.template||0)
const version=ref(props.seed?.version||0),p=ref<any>()
const assays=computed<any[]>(()=>Object.values(props.data.assays))
const active=computed(()=>assays.value.find(a=>a.keys.includes(p.value.assay_key)))
const fields=computed<string[]>(()=>active.value?.fields||[])
function suggest(){
  const item=p.value,source=props.data.profiles.find((i:any)=>i.version===template.value)?.value
  if(!active.value||version.value)return
  const allowed=(key:string)=>fields.value.includes(key)?key:''
  item.name=active.value.name
  item.measurement_date_field=allowed(source?.measurement_date_field||'DATUM')
  item.measurement_date_format=source?.measurement_date_format||'%d.%m.%Y'
  item.measurement_time_field=allowed(source?source.measurement_time_field:'ZEIT')
  item.measurement_time_format=item.measurement_time_field?source?.measurement_time_format||'%H:%M:%S':''
  item.numeric_grammar=source?.numeric_grammar||'decimal_comma'
  item.run_grouping_field=allowed(source?.run_grouping_field)
  item.controls=(source?.controls||active.value.suggestions).map((c:any)=>({
    control_id:name('control'),name:c.name,sd:'',unit_field:allowed(c.unit_field),
    fields:Object.fromEntries(Object.entries(c.fields).map(([k,f])=>[k,allowed(String(f))]))
  }))
  if(!item.controls.length)add()
}
function add(){
  p.value.controls.push({control_id:name('control'),name:'',fields:{IST:'',SOLL:'',MIN:'',MAX:''},unit_field:'',sd:''})
}
function load(){
  const item=props.data.profiles.find((i:any)=>i.version===version.value)
  if(item){
    p.value=JSON.parse(JSON.stringify(item.value))
    for(const c of p.value.controls)c.sd=c.sd_reference?.value||''
  }else{
    p.value={profile_id:name('profile'),name:'',device_id:'',assay_key:'',measurement_date_field:'DATUM',
      measurement_date_format:'%d.%m.%Y',measurement_time_field:'',measurement_time_format:'',
      numeric_grammar:'decimal_comma',unit:'',rili_applicable:false,relative_enabled:false,relative_limit_percent:'',
      guideline_reference:'',qc_profile:'classic-six-v1',enabled_rules:[...rules],run_grouping_field:'',controls:[]}
    p.value.device_id=props.seed?.device||''
    p.value.assay_key=props.seed?.key||''
    if(active.value)suggest()
    else add()
  }
}
function submit(){
  const value=JSON.parse(JSON.stringify(p.value))
  for(const c of value.controls){
    c.unit ||= value.unit
    if(c.sd_reference?.kind!=='confirmed_baseline')
      c.sd_reference=c.sd?{kind:'manual',value:c.sd,reference:c.sd_reference?.reference||''}:null
    delete c.sd
  }
  if(!value.measurement_time_field&&!value.measurement_time_format){
    delete value.measurement_time_field
    delete value.measurement_time_format
  }
  emit('save',{version:version.value,profile:value})
}
load()
</script>
<template>
  <article>
    <div class="bar"><h2>Prüfprofil<QcTip topic="Prüfprofil wählen" text="Neues Profil anlegen oder eine Fassung zum Bearbeiten wählen. Alte Abschlüsse bleiben unverändert."/></h2>
      <select v-if="!seed" aria-label="Prüfprofil wählen" v-model="version" @change="load">
        <option :value="0">Neues Prüfprofil</option>
        <option v-for="r in data.profiles" :key="r.version" :value="r.version">{{r.value.name}}</option>
      </select>
    </div>
    <p>Ein Profil je Test und Gerät · alle bestätigten Kennungen · getrennte Messreihen.</p>
    <div v-if="!version" class="bar"><label><span>Vorlage<QcTip topic="Vorlage" text="Übernimmt passende Feldnamen, z. B. von MPO für PR3. Prüfe jede Zuordnung und lege Einheit und SD selbst fest."/></span><select aria-label="Vorlage" v-model="template" @change="suggest">
      <option :value="0">Felder aus aktiver Regel vorschlagen</option>
      <option v-for="r in data.profiles" :key="r.version" :value="r.version">{{r.value.name}} · {{r.value.device_id}}</option>
    </select></label><small>Feldzuordnung prüfen. Einheiten, Grenzen und SD bitte selbst festlegen.</small></div>
    <div class="formGrid">
      <label><span>Name<QcTip topic="Name" text="Gib dem Profil einen gut auffindbaren Namen, z. B. MPO am Analyzer I."/></span><input aria-label="Name" v-model="p.name"></label>
      <label><span>Gerät<QcTip topic="Gerät" text="Wähle das Gerät, das die Messwerte geliefert hat. Fehlende Geräte unter Einstellungen → Geräte ergänzen."/></span><select aria-label="Gerät" v-model="p.device_id" :disabled="!!version"><option v-for="d in data.inventory.devices" :key="d.device_id"
        :disabled="!d.active||d.incomplete" :value="d.device_id">{{d.display_name||d.device_id}} · {{d.serial_number||d.lnr||d.eva}}</option></select></label>
      <label><span>Assay<QcTip topic="Assay" text="Wähle den Test, z. B. Anti-MPO IgG. Kennungen teilen das Profil, aber nicht die Messreihen."/></span><select aria-label="Assay" v-model="p.assay_key" :disabled="!!version" @change="suggest"><option v-for="(a,k) in data.assays" :key="k" :value="version&&a===active?p.assay_key:k">{{a.name}}</option></select></label>
      <label><span>Einheit<QcTip topic="Einheit" text="Gemeinsame Einheit der Kontrollwerte, z. B. Ratio oder RU/ml. Abweichungen je Kontrolle angeben."/></span><input aria-label="Einheit" v-model="p.unit"></label>
      <label><span>Messdatum<QcTip topic="Messdatum" text="Datum der Messung aus der PDF, z. B. DATUM. Nicht das Importdatum."/></span><select aria-label="Messdatum" v-model="p.measurement_date_field"><option v-for="f in fields" :key="f">{{f}}</option></select></label>
      <label><span>Datumsformat<QcTip topic="Datumsformat" text="Schreibweise im Bericht: 21.10.2024 entspricht %d.%m.%Y."/></span><input aria-label="Datumsformat" v-model="p.measurement_date_format"></label>
      <label><span>Messzeit (optional)<QcTip topic="Messzeit (optional)" text="Zeitfeld wie ZEIT auswählen, um Läufe am selben Tag zu ordnen. Ohne eindeutige Reihenfolge können Verlaufsprüfungen fehlen."/></span><select aria-label="Messzeit (optional)" v-model="p.measurement_time_field"><option value="">Ohne Uhrzeit</option><option v-for="f in fields" :key="f">{{f}}</option></select></label>
      <label><span>Zeitformat<QcTip topic="Zeitformat" text="Für 09:15:30 nutze %H:%M:%S. Ohne Zeitfeld auch das Zeitformat leer lassen."/></span><input aria-label="Zeitformat" v-model="p.measurement_time_format" placeholder="%H:%M:%S"></label>
      <label><span>Schreibweise<QcTip topic="Schreibweise" text="So stehen Zahlen im Bericht: 0,25 mit Komma oder 0.25 mit Punkt."/></span><select aria-label="Schreibweise" v-model="p.numeric_grammar"><option value="decimal_comma">Dezimalkomma</option><option value="decimal_dot">Dezimalpunkt</option></select></label>
      <label><span>Analysenlauf<QcTip topic="Analysenlauf" text="Ein Feld, das zusammengehörige Kontrollen eines Laufs eindeutig verbindet, z. B. eine eindeutige Plattenkennung. Nicht die Charge."/></span><select aria-label="Analysenlauf" v-model="p.run_grouping_field"><option value="">Ohne Gruppierung</option><option v-for="f in fields" :key="f">{{f}}</option></select></label>
    </div>
    <div class="actions">
      <label><input type="checkbox" v-model="p.rili_applicable"> <span>Richtlinie anwendbar<QcTip topic="Richtlinie anwendbar" text="Nur nach eurer Vorgabe auswählen. Ohne Anwendbarkeit gibt es keine Bewertung gegen die relative Grenze."/></span></label>
      <label><input type="checkbox" v-model="p.relative_enabled"> <span>Relative Grenze<QcTip topic="Relative Grenze" text="Aktiviert den Vergleich der relativen QMMA mit dem hinterlegten Prozentwert, nicht mit den SD-Linien."/></span></label>
    </div>
    <div class="formGrid"><label><span>Richtlinienbezug<QcTip topic="Richtlinienbezug" text="Hier die Grundlage eurer Einstellung notieren, etwa Dokumentname und Fassung."/></span><input aria-label="Richtlinienbezug" v-model="p.guideline_reference"></label>
      <label><span>Relative Grenze (%)<QcTip topic="Relative Grenze (%)" text="Prozentzahl ohne %-Zeichen eintragen. 10 steht für 10 Prozent, nicht für 0,10."/></span><input aria-label="Relative Grenze (%)" v-model="p.relative_limit_percent"></label></div>
    <h3>Westgard · Klassisch</h3>
    <div class="actions"><label v-for="rule in rules" :key="rule"><input type="checkbox" :aria-label="rule" :value="rule" v-model="p.enabled_rules">{{rule}}<QcTip :topic="rule" :text="hints[rule]"/></label></div>
    <section v-for="(c,i) in p.controls" :key="c.control_id" class="device">
      <div class="bar"><h3>Kontrolle {{+i+1}}</h3><button v-if="p.controls.length>1" @click="p.controls.splice(+i,1)">Kontrolle entfernen</button></div>
      <div class="formGrid">
        <label><span>Name<QcTip topic="Kontrollname" text="Bezeichnung aus dem Bericht, z. B. NCQ1. Jede Kontrolle erhält eine eigene Auswertung."/></span><input aria-label="Name" v-model="c.name"></label>
        <label><span>Kontrolleinheit<QcTip topic="Kontrolleinheit" text="Einheit dieser Kontrolle, z. B. Ratio. Leer übernimmt die Profileinheit."/></span><input aria-label="Kontrolleinheit" v-model="c.unit" :placeholder="p.unit||'Profileinheit'"></label>
        <p v-if="c.sd_reference?.kind==='confirmed_baseline'">SD · Referenzserie {{c.sd_reference.confirmed?'(bestätigt)':'(offen)'}}</p>
        <template v-else>
          <label><span>Manuelle SD (optional)<QcTip topic="Manuelle SD (optional)" text="Positive Standardabweichung in der Einheit der Kontrolle. Mitte ist SOLL. Ohne Vorgabe später eine Referenzserie in der Charge bestätigen."/></span><input aria-label="Manuelle SD (optional)" v-model="c.sd"></label>
          <label v-if="c.sd_reference"><span>Herkunft der SD<QcTip topic="Herkunft der SD" text="Hinterlege den Ursprung der manuellen Referenz, z. B. Dokument und Stand."/></span><input aria-label="Herkunft der SD" v-model="c.sd_reference.reference"></label>
        </template>
        <label v-for="key in ['IST','SOLL','MIN','MAX']" :key="key"><span>{{key}}<QcTip :topic="key" :text="hints[key]"/></span><select :aria-label="key" v-model="c.fields[key]"><option v-for="f in fields" :key="f">{{f}}</option></select></label>
        <label><span>Einheitenfeld<QcTip topic="Einheitenfeld" text="Wenn der Bericht eine Einheit liefert, z. B. PCQ1_EINHEIT, hier zuordnen. Sonst die feste Einheit verwenden."/></span><select aria-label="Einheitenfeld" v-model="c.unit_field"><option value="">Feste Einheit</option><option v-for="f in fields" :key="f">{{f}}</option></select></label>
      </div>
    </section>
    <div class="bar saveBar"><button @click="add">Weitere Kontrolle</button><button class="primary" @click="submit">Prüfprofil speichern</button></div>
  </article>
</template>
