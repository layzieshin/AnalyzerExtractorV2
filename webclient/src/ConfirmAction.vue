<script setup lang="ts">
import {ref,onMounted} from 'vue'
defineProps<{title:string;action:string;disabled?:boolean;busy:boolean;error?:string}>()
defineEmits<{cancel:[];confirm:[]}>()
const el=ref<HTMLDialogElement>()
onMounted(()=>el.value!.showModal())
</script>
<template>
  <dialog ref="el" class="confirmAction" @cancel.prevent="!busy&&$emit('cancel')">
    <h2>{{title}}</h2>
    <div :inert="busy"><slot/></div>
    <p v-if="error" class="problem" role="alert">{{error}}</p>
    <div class="bar"><button :disabled="busy" autofocus @click="$emit('cancel')">Abbrechen</button>
      <button class="primary" :disabled="busy||disabled" @click="$emit('confirm')">{{busy?'Bitte warten …':action}}</button></div>
  </dialog>
</template>
