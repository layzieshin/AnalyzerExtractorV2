<script setup lang="ts">
import {ref,computed} from 'vue'
const props=defineProps<{data:any}>()
const emit=defineEmits<{save:[object]}>()
const name=(prefix:string)=>prefix+'-'+crypto.randomUUID().replaceAll('-','')
const rules=['1_2s','1_3s','2_2s','R_4s','4_1s','10x']
const version=ref(0),p=ref<any>()
const fields=computed<string[]>(()=>props.data.assays[p.value.assay_key]?.fields||[])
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
    add()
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
    <div class="bar"><h2>Prüfprofil</h2>
      <select aria-label="Prüfprofil wählen" v-model="version" @change="load">
        <option :value="0">Neues Prüfprofil</option>
        <option v-for="r in data.profiles" :key="r.version" :value="r.version">{{r.value.name}}</option>
      </select>
    </div>
    <div class="formGrid">
      <label>Name<input v-model="p.name"></label>
      <label>Gerät<select v-model="p.device_id"><option v-for="d in data.inventory.devices" :key="d.device_id"
        :disabled="!d.active||d.incomplete" :value="d.device_id">{{d.display_name||d.device_id}} · {{d.serial_number||d.lnr||d.eva}}</option></select></label>
      <label>Assay<select v-model="p.assay_key"><option v-for="(a,k) in data.assays" :key="k" :value="k">{{a.name}}</option></select></label>
      <label>Einheit<input v-model="p.unit"></label>
      <label>Messdatum<select v-model="p.measurement_date_field"><option v-for="f in fields" :key="f">{{f}}</option></select></label>
      <label>Datumsformat<input v-model="p.measurement_date_format"></label>
      <label>Messzeit (optional)<select v-model="p.measurement_time_field"><option value="">Ohne Uhrzeit</option><option v-for="f in fields" :key="f">{{f}}</option></select></label>
      <label>Zeitformat<input v-model="p.measurement_time_format" placeholder="%H:%M:%S"></label>
      <label>Schreibweise<select v-model="p.numeric_grammar"><option value="decimal_comma">Dezimalkomma</option><option value="decimal_dot">Dezimalpunkt</option></select></label>
      <label>Analysenlauf<select v-model="p.run_grouping_field"><option value="">Ohne Gruppierung</option><option v-for="f in fields" :key="f">{{f}}</option></select></label>
    </div>
    <div class="actions">
      <label><input type="checkbox" v-model="p.rili_applicable"> Richtlinie anwendbar</label>
      <label><input type="checkbox" v-model="p.relative_enabled"> Relative Grenze</label>
    </div>
    <div class="formGrid"><label>Richtlinienbezug<input v-model="p.guideline_reference"></label>
      <label>Relative Grenze (%)<input v-model="p.relative_limit_percent"></label></div>
    <h3>Westgard · Klassisch</h3>
    <div class="actions"><label v-for="rule in rules" :key="rule"><input type="checkbox" :value="rule" v-model="p.enabled_rules">{{rule}}</label></div>
    <section v-for="(c,i) in p.controls" :key="c.control_id" class="device">
      <h3>Kontrolle {{+i+1}}</h3>
      <div class="formGrid">
        <label>Name<input v-model="c.name"></label>
        <label>Kontrolleinheit<input v-model="c.unit" :placeholder="p.unit||'Profileinheit'"></label>
        <p v-if="c.sd_reference?.kind==='confirmed_baseline'">SD · Referenzserie {{c.sd_reference.confirmed?'(bestätigt)':'(offen)'}}</p>
        <template v-else>
          <label>Manuelle SD (optional)<input v-model="c.sd"></label>
          <label v-if="c.sd_reference">Herkunft der SD<input v-model="c.sd_reference.reference"></label>
        </template>
        <label v-for="key in ['IST','SOLL','MIN','MAX']" :key="key">{{key}}<select v-model="c.fields[key]"><option v-for="f in fields" :key="f">{{f}}</option></select></label>
        <label>Einheitenfeld<select v-model="c.unit_field"><option value="">Feste Einheit</option><option v-for="f in fields" :key="f">{{f}}</option></select></label>
      </div>
    </section>
    <div class="bar saveBar"><button @click="add">Weitere Kontrolle</button><button class="primary" @click="submit">Prüfprofil speichern</button></div>
  </article>
</template>
