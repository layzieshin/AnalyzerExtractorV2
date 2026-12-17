<script setup lang="ts">
import {onMounted,onBeforeUnmount,shallowRef} from 'vue'
const props=defineProps<{title:string}>()
const emit=defineEmits<{closed:[];failed:[]}>()
const target=shallowRef<HTMLElement>()
let popup:Window|null=null
let timer=0
let finished=false
function finish(failed=false){
  if(finished)return
  finished=true
  clearInterval(timer)
  if(failed)emit('failed')
  else emit('closed')
}
onMounted(()=>{
  const url=new URL('?builder',location.href)
  const deadline=Date.now()+15000
  popup=window.open(url.href,'_blank','popup,width=1060,height=700')
  if(!popup)return finish(true)
  function check(){
    try{
      if(!popup||popup.closed)return finish(!target.value)
      if(target.value)return
      if(Date.now()>deadline)return finish(true)
      if(popup.location.href!==url.href||popup.document.readyState==='loading')return
      const root=popup.document.getElementById('app')
      if(!root)return
      popup.document.title=props.title
      popup.addEventListener('pagehide',()=>finish(),{once:true})
      target.value=root
    }catch{finish(true)}
  }
  timer=window.setInterval(check,120)
  check()
})
onBeforeUnmount(()=>{
  finished=true
  clearInterval(timer)
  if(popup&&!popup.closed)popup.close()
})
</script>
<template>
  <Teleport v-if="target" :to="target"><slot/></Teleport>
</template>
