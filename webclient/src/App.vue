<script setup lang="ts">
import {nextTick, onMounted,ref} from 'vue'
import {call, type Login} from './bridge'
import Desktop from './Desktop.vue'
const automatic=ref<boolean>()
async function startup(){
  automatic.value=undefined
  try{automatic.value=(await call<{automatic:boolean}>('startup')).automatic}
  catch(e){error.value=(e as Error).message}
}
onMounted(startup)
const session=ref<Login>()
const initials=ref(''), error=ref(''), busy=ref(false)
const input=ref<HTMLInputElement>()
async function change(){
  if (busy.value) return
  busy.value=true
  error.value=''
  try {
    if (session.value) {
      await call('logout',session.value.token)
      session.value=undefined
      await startup()
    } else session.value=await call<Login>('login','',{initials:initials.value})
    initials.value=''
  } catch(e){error.value=(e as Error).message}
  finally {busy.value=false; await nextTick(); input.value?.focus()}
}
</script>

<template>
  <div v-if="!session" class="login">
    <form @submit.prevent="change">
      <strong class="brand"><img src="./analyzer.svg" alt="" width="34" height="34"> Analyzer</strong>
      <h1>Arbeitsbereich öffnen</h1>
      <div class="login-state" v-if="automatic!==undefined">Autovalidierung <b>{{automatic?'Ein':'Aus'}}</b></div>
      <p>Dein Kürzel wird bei der Validierung gespeichert.</p>
      <label>Kürzel<input autofocus ref="input" v-model="initials" maxlength="24" autocomplete="off" required></label>
      <button class="primary" :disabled="busy || automatic===undefined || !initials.trim()">Anmelden</button>
    </form>
  </div>
  <Desktop v-else :session="session" :leaving="busy" @logout="change"/>
  <div v-if="error" role="alert" class="error">{{error}}</div>
</template>
