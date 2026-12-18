<script setup lang="ts">
import {computed,ref,onMounted,nextTick} from 'vue'
import type {Request} from './bridge'
const props=defineProps<{request:Request;ticket:string;layers:{manufacturer:boolean;sd:boolean};
  explain:boolean;archived:boolean;blocked:boolean;copyAvailable:boolean}>()
defineEmits<{close:[]}>()
const dialog=ref<HTMLDialogElement>(),paper=ref<HTMLElement>(),page=ref<any>()
const busy=ref(false),failure=ref(''),copy=ref(false),fit=ref(false)
const alternative=computed(()=>props.copyAvailable&&(!props.layers.manufacturer||!props.layers.sd||props.explain))
async function load(index:number,variant=copy.value){
  if(busy.value||index<0||(variant===copy.value&&page.value&&index>=page.value.count))return
  busy.value=true
  failure.value=''
  try{
    page.value=await props.request('qcPreview',{ticket:props.ticket,page:index,printCopy:variant,
      ...props.layers,explain:variant&&props.explain})
    copy.value=variant
    await nextTick()
    paper.value?.scrollTo(0,0)
  }catch(e){
    page.value=null
    failure.value=e instanceof Error?e.message:'Vorschau nicht verfügbar. Bitte Charge erneut öffnen.'
  }finally{busy.value=false}
}
onMounted(()=>{dialog.value!.showModal();load(0)})
</script>
<template>
  <dialog ref="dialog" class="qcPrint" aria-label="Druckvorschau" @close="$emit('close')"
    @keydown.page-up.prevent="page&&load(page.number-1)" @keydown.page-down.prevent="page&&load(page.number+1)">
    <div class="bar"><b>Druckvorschau</b>
      <button autofocus @click="dialog?.close()">Vorschau schließen</button></div>
    <div class="bar">
      <div class="actions">
        <button :disabled="busy" :aria-pressed="!copy" :class="{primary:!copy}" @click="load(0,false)">
          {{archived?'Gespeichertes Original':'Original'}} · alle Grenzen</button>
        <button v-if="alternative" :disabled="busy" :aria-pressed="copy" :class="{primary:copy}" @click="load(0,true)">
          Druckkopie · aktuelle Auswahl</button>
      </div>
      <small v-if="blocked" class="attention">Offene Messungen · Abschluss gesperrt</small>
      <small v-else-if="!archived">Noch nicht abgeschlossen</small>
    </div>
    <div class="bar">
      <div class="actions">
        <button :disabled="busy||!page?.number" @click="load(page.number-1)">Zurück</button>
        <span role="status">{{busy?'Seite wird geladen …':page?'Seite '+(page.number+1)+' von '+page.count:'Keine Seite'}}</span>
        <button :disabled="busy||!page||page.number+1>=page.count" @click="load(page.number+1)">Weiter</button>
      </div>
      <button :aria-pressed="fit" @click="fit=!fit">{{fit?'Seitenbreite':'Ganze Seite'}}</button>
    </div>
    <div class="paper" ref="paper" tabindex="0" :aria-busy="busy">
      <p v-if="failure" role="alert">{{failure}}</p>
      <img v-else-if="page" :src="page.src" :class="{fit}" :alt="(copy?'Druckkopie':'Original')+' · Seite '+(page.number+1)">
    </div>
  </dialog>
</template>
<style scoped>
dialog.qcPrint{box-sizing:border-box;width:min(1140px,98vw);max-width:98vw;height:96vh;max-height:96vh;padding:14px;overflow:hidden}
.qcPrint[open]{display:flex;flex-direction:column;gap:8px}
.qcPrint .bar,.qcPrint .actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.qcPrint .bar{justify-content:space-between}
.qcPrint button{margin:0}
.paper{background:#e2ebf1;flex:1;min-height:0;overflow:auto;padding:8px;text-align:center}
.paper img{display:block;width:100%;margin:auto}
.paper img.fit{height:100%;object-fit:contain}
</style>
