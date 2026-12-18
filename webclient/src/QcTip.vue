<script setup lang="ts">
import {onMounted,onUnmounted,ref,useId} from 'vue'
defineProps<{topic:string;text:string}>()
const id=useId(),icon=ref<HTMLElement>(),box=ref<HTMLElement>()
function show(){
  const target=icon.value!,tip=box.value!
  if(!tip.matches(':popover-open'))tip.showPopover()
  const r=target.getBoundingClientRect()
  tip.style.left=Math.max(8,Math.min(innerWidth-tip.offsetWidth-12,r.left-18))+'px'
  const actions=target.closest('dialog')?.querySelector(':scope > .bar:last-child')
  const bottom=Math.min(innerHeight,actions?.getBoundingClientRect().top??innerHeight)
  tip.style.top=Math.max(8,r.bottom+tip.offsetHeight+12>bottom?r.top-tip.offsetHeight-6:r.bottom+6)+'px'
}
function hide(){
  if(box.value?.matches(':popover-open'))box.value.hidePopover()
}
function reposition(){
  if(!box.value?.matches(':popover-open'))return
  const r=icon.value!.getBoundingClientRect()
  if(r.bottom<0||r.top>innerHeight)hide()
  else show()
}
function leave(){
  if(document.activeElement!==icon.value)hide()
}
onMounted(()=>{
  window.addEventListener('scroll',reposition,true)
  window.addEventListener('resize',hide)
})
onUnmounted(()=>{
  window.removeEventListener('scroll',reposition,true)
  window.removeEventListener('resize',hide)
})
</script>
<template>
  <span ref="icon" class="qcHelp" role="button" tabindex="0" :aria-label="'Hilfe: '+topic" :aria-describedby="id"
    @mouseenter="show" @mouseleave="leave" @focus="show" @blur="hide" @click.stop.prevent="show"
    @keydown.space.stop.prevent="show" @keydown.enter.stop.prevent="show" @keydown.esc.stop.prevent="hide">?</span>
  <span :id="id" ref="box" class="qcTip" role="tooltip" popover="auto" @click.stop.prevent>
    <b>{{topic}}</b>{{text}}
  </span>
</template>
<style scoped>
.qcHelp{display:inline-grid;place-items:center;vertical-align:middle;border:1px solid #a9c5cd;border-radius:50%;width:18px;height:18px;background:#eff8f8;color:#075e69;font:bold 12px system-ui;cursor:help;flex:none;margin-inline:4px}
.qcHelp:focus-visible{outline:2px solid teal}
.qcTip{position:fixed;inset:auto;margin:0;box-sizing:border-box;max-width:min(310px,calc(100vw - 24px));padding:12px 15px;border:0;border-radius:8px;color:white;background:#143447;box-shadow:0 6px 16px #1130412e;font:14px/1.45 system-ui;white-space:normal;text-align:left}
.qcTip b{display:block;color:#9be6d6;margin-bottom:4px}
</style>
