<script setup lang="ts">
import {computed,ref,watch,onMounted} from 'vue'
import type {Request} from './bridge'
import type {Inputs} from './builderSession'
import RuleDialog from './RuleDialog.vue'
const props=defineProps<{request:Request;ticket:string;selection:any;field:string;existing:any;initial?:Inputs;stale:boolean}>()
const emit=defineEmits<{close:[];cancel:[];pause:[Inputs];apply:[string,any,Inputs]}>()
const types={auto:'Automatisch',text:'Text',token:'Einzelwort',decimal:'Zahl',range:'Bereich',value_with_unit:'Wert mit Einheit',asy_filename:'Dateiname (.asy)',validation_status:'Validierungsstatus'}
const messages:Record<string,string>={no_context:'Kein Kontext gesetzt',search_anchor_missing:'Suchanker fehlt',
  value_length_range_invalid:'Länge prüfen',line_index_used_as_search_from_only:'Zeile nur als Suchbeginn',
  line_index_unstable_hint:'Feste Zeile prüfen',left_marker_occurrence_defaulted:'Erster linker Marker',right_marker_occurrence_defaulted:'Erster rechter Marker'}
const defaults={search_anchor_mode:'none',search_anchor:'',search_anchor_is_regex:false,line_index:'',
 line_contains:'',line_contains_is_regex:false,line_startswith:'',line_startswith_is_regex:false,
 left_marker:'',left_marker_occurrence:'',left_marker_is_regex:false,right_marker:'',right_marker_occurrence:'',
 right_marker_is_regex:false,value_type:'auto',match_index:'',value_min_len:'',value_max_len:'',expected_value:''}
const suggested=()=>({...defaults,...props.selection?.builder.spec})
const spec=ref<any>(props.initial ? {...props.initial.spec} : suggested())
const use=ref(props.initial?.useSearch??false),result=ref<any>(),error=ref(''),waiting=ref(false)
const available=ref(!!props.selection&&!!props.initial)
const input=():Inputs=>({spec:{...spec.value},useSearch:use.value})
function useSelection(){
  spec.value=suggested()
  use.value=false
  available.value=false
  preview()
}
const test=computed(()=>result.value?.test)
const matches=computed(()=>test.value?.matched&&(!spec.value.expected_value.trim()||test.value.value===spec.value.expected_value.trim()))
const warnings=computed(()=>result.value?.warnings.map((v:string)=>messages[v]||v).join(' · '))
const anchor=computed(()=>result.value?.proposed_search_from)
let generation=0
watch([spec,use],()=>{
  generation++;result.value=null;error.value=''
  emit('pause',input())
}, {deep:true,flush:'sync'})
async function preview(){
  const id=++generation
  waiting.value=true
  try{
    const reply=await props.request('ruleBuild',{ticket:props.ticket,spec:spec.value,useSearch:use.value,existing:props.existing})
    if(id===generation)result.value=reply
  }catch(e){if(id===generation)error.value=(e as Error).message}
  finally{waiting.value=false}
}
onMounted(()=>{
  if(!props.initial && props.selection)emit('pause',input())
  if(props.initial||props.selection)preview()
})
</script>
<template>
  <RuleDialog native-title class="builder" :title="'Regex-Baukasten · '+(field||'Neues Feld')" @close="$emit('close')">
    <section>
      <h3>01 &nbsp; Suchbeginn</h3>
      <div class="buildRow anchorRow">
        <label>Start<select v-model="spec.search_anchor_mode">
          <option value="none">Dokumentanfang</option><option value="after">Nach Marker</option><option value="line">Ab Zeile</option>
        </select></label>
        <label>Suchanker<input v-model="spec.search_anchor"></label>
        <label><input v-model="spec.search_anchor_is_regex" type="checkbox"> Regex</label>
        <label>Zeile ab 0<input v-model="spec.line_index" inputmode="numeric"></label>
        <label><input v-model="use" type="checkbox"> Start übernehmen</label>
      </div>
    </section>
    <div class="ruleSplit">
      <section>
        <h3>02 &nbsp; Zeilenkontext</h3>
        <div class="buildRow contextRow" v-for="(label,k) in {line_contains:'Zeile enthält',line_startswith:'Zeile beginnt mit'}" :key="k">
          <label>{{label}}<input v-model="spec[k]"></label>
          <label><input type="checkbox" v-model="spec[k+'_is_regex']"> Regex</label>
        </div>
      </section>
      <section>
        <h3>03 &nbsp; Begrenzungen</h3>
        <div class="buildRow markerRow" v-for="(label,k) in {left_marker:'Linker Marker',right_marker:'Rechter Marker'}" :key="k">
          <label>{{label}}<input v-model="spec[k]"></label>
          <label>Vorkommen<input inputmode="numeric" v-model="spec[k+'_occurrence']"></label>
          <label><input type="checkbox" v-model="spec[k+'_is_regex']"> Regex</label>
        </div>
      </section>
    </div>
    <section>
      <h3>04 &nbsp; Zielwert</h3>
      <div class="buildRow typeRow">
        <label>Werttyp<select v-model="spec.value_type"><option v-for="(label,k) in types" :key="k" :value="k">{{label}}</option></select></label>
        <label>Treffer Nr.<input v-model="spec.match_index" inputmode="numeric"></label>
        <label>Min. Länge<input v-model="spec.value_min_len" inputmode="numeric"></label>
        <label>Max. Länge<input v-model="spec.value_max_len" inputmode="numeric"></label>
        <label>Erwarteter Wert<input v-model="spec.expected_value"></label>
      </div>
    </section>
    <div class="buildOutput">
      <input aria-label="Erzeugter Regex" readonly :value="result?.regex" placeholder="Vorschau nach „Regex testen“">
      <div class="clip" :title="warnings"><b v-if="stale" class="bad">Regex im Feld abweichend · </b>{{result?'Fanggruppe: '+result.capture:''}} {{anchor?'· Suchvorschlag: '+JSON.stringify(anchor):''}} {{warnings}}</div>
      <strong class="clip" :class="{bad:error||test&&!matches}" :title="test?.context_snippet">
        {{error||(waiting?'Wird geprüft …':!result?'Nach Änderungen erneut testen':!test?'Keine Test-PDF':test.error||
         (test.matched?(matches?'Treffer: ':'Abweichung: ')+test.value:'Kein Treffer'))}}
      </strong>
    </div>
    <template #end>
      <button @click="$emit('cancel')">Abbrechen</button>
      <button v-if="available" :disabled="waiting" @click="useSelection">Auswahl verwenden</button>
      <button @click="preview" :disabled="waiting">Regex testen</button>
      <button class="primary" :disabled="!result||waiting||!!test?.error" @click="$emit('apply',result.regex,use?anchor:null,input())">Ins Feld übernehmen</button>
    </template>
  </RuleDialog>
</template>
