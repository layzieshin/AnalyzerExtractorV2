<script setup lang="ts">
import {computed, nextTick, ref, watch} from 'vue'
import Icon from './Icon.vue'
import {wheelPager} from './wheel'
import {label, type Case, type Field} from './model'
const props=defineProps<{item:Pick<Case,'file'|'page'|'text'|'hits'|'compare'>; fields:Field[]; focus:string; busy:boolean; editing?:boolean}>()
const emit=defineEmits<{page:[number,boolean]; focus:[string];selectText:[number,number]}>()
function selection(){
  const range=window.getSelection()
  const pre=view.value?.querySelector('pre')
  if(!props.editing||!pre||!range?.rangeCount)return
  const piece=range.getRangeAt(0)
  if(!pre.contains(piece.commonAncestorContainer))return
  if(piece.collapsed){
    const key=piece.startContainer.parentElement?.dataset.field
    if(key)emit('focus',key)
    return
  }
  const before=piece.cloneRange()
  before.selectNodeContents(pre)
  before.setEnd(piece.startContainer,piece.startOffset)
  const start=Array.from(before.toString()).length
  emit('selectText',start,start+Array.from(piece.toString()).length)
}
const zoom=ref(100), text=ref(false), view=ref<HTMLDivElement>()
const image=ref<HTMLImageElement>()
const decoded=ref(false)
const wheel=wheelPager()
const page=computed(()=>props.item.page)
const areas=computed(()=>props.fields.flatMap(f=>(props.item.hits[f.key]||[]).map(hit=>({...hit,key:f.key}))))
const visible=computed(()=>areas.value.filter(a=>a.page===page.value?.number))
const chunks=computed(()=>{
  const chars=Array.from(props.item.text)
  const points=[...new Set([0,chars.length,...areas.value.flatMap(a=>[a.start,a.end])])].sort((a,b)=>a-b)
  return points.slice(1).map((end,i)=>{
    const start=points[i], matches=areas.value.filter(a=>a.start<=start && a.end>=end)
    return {value:chars.slice(start,end).join(''),key:(matches.find(a=>a.key===props.focus)||matches[0])?.key}
  })
})
function place(up=false){
  if(view.value) view.value.scrollTop=up?view.value.scrollHeight:0
}
async function jump(){
  await nextTick()
  const pane=view.value
  if(!pane) return
  const mark=pane.querySelector('.active')
  if(!mark){place();return}
  const a=mark.getBoundingClientRect(), b=pane.getBoundingClientRect()
  if(a.top<b.top+10 || a.bottom>b.bottom-10) pane.scrollTop+=a.top-b.top-b.height*.32
  if(a.left<b.left || a.right>b.right) pane.scrollLeft+=a.left-b.left-b.width*.3
}
async function decode(){
  if(text.value || !page.value) return
  const active=image.value
  if(!active) throw new Error('Vorschau fehlt. Bitte aktualisieren.')
  try{await active.decode()}
  catch {throw new Error('PDF-Anzeige fehlgeschlagen. Bitte aktualisieren.')}
  if(active===image.value && active.naturalWidth===page.value.width) decoded.value=true
  else throw new Error('PDF-Anzeige veraltet. Bitte aktualisieren.')
}
watch([text,page],()=>{decoded.value=false},{flush:'sync'})
watch(text,()=>{
  if(props.focus) emit('focus',props.focus)
  else if(!text.value) emit('page',page.value?.number||0,false)
},{flush:'post'})
defineExpose({jump,place,text,decode,decoded})
</script>
<template>
  <section class="panel source">
    <div class="tools">
      <div class="tabs">
        <button :aria-pressed="!text" @click="text=false" :disabled="busy">Original-PDF</button>
        <button :aria-pressed="text" @click="text=true" :disabled="busy || !item.text">Extrahierter Text</button>
      </div>
      <div class="controls" v-if="page && !text">
        <button title="Vorherige Seite" :disabled="busy || !page.number" @click="emit('page',page.number-1,false)"><Icon name="left"/></button>
        <span>{{page.number+1}} / {{page.count}}</span>
        <button title="Nächste Seite" :disabled="busy || page.number+1>=page.count" @click="emit('page',page.number+1,false)"><Icon name="right"/></button>
        <b/>
        <button title="Verkleinern" :disabled="zoom<=60" @click="zoom-=20"><Icon name="minus"/></button>
        <button title="Auf Breite anpassen" @click="zoom=100">{{zoom}} %</button>
        <button title="Vergrößern" :disabled="zoom>=240" @click="zoom+=20"><Icon name="plus"/></button>
      </div>
    </div>
    <div v-if="text" ref="view" class="transcript" tabindex="0">
      <pre @mouseup="selection" @keyup="selection"><span v-for="(chunk,i) in chunks" :key="i" :data-field="chunk.key" :class="{mark:chunk.key,active:chunk.key===focus && !!focus}">{{chunk.value}}</span></pre>
    </div>
    <div v-else-if="page" class="paper-bed" ref="view" tabindex="0" aria-label="PDF-Vorschau"
         @wheel="wheel($event,page.number,page.count,busy,(n,up)=>emit('page',n,up))">
      <div class="paper" :style="{width:zoom+'%',aspectRatio:page.width+'/'+page.height}">
        <img :key="page.number" ref="image" :src="page.src" :alt="item.file+' · Seite '+(page.number+1)">
        <span v-for="(a,i) in decoded ? visible : []" :key="i" class="region mark" :class="{active:a.key===focus}"
              :style="{left:a.x*100+'%',top:a.y*100+'%',width:a.w*100+'%',height:a.h*100+'%'}"
              :title="label(a.key)" @click="emit('focus',a.key)"/>
      </div>
    </div>
    <div class="blank" v-else>Keine Vorschau verfügbar</div>
    <footer><Icon name="file"/><span class="clip">{{item.file}}</span>
      <small v-if="item.compare">Markierung: bisheriger Stand</small>
    </footer>
  </section>
</template>
