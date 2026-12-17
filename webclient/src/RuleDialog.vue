<script setup lang="ts">
import {ref,onMounted} from 'vue'
import Icon from './Icon.vue'
defineProps<{title:string;busy?:boolean;nativeTitle?:boolean}>()
defineEmits<{close:[]}>()
const el=ref<HTMLDialogElement>()
onMounted(()=>el.value?.showModal())
</script>
<template>
  <dialog ref="el" class="ruleDialog" :aria-label="title" @cancel.prevent="!busy&&$emit('close')">
    <div v-if="!nativeTitle" class="ruleTitle"><h2>{{title}}</h2><button class="closeButton" title="Schließen" :disabled="busy" @click="$emit('close')"><Icon name="close"/></button></div>
    <div class="inner" :inert="busy"><slot/></div>
    <div class="dialogEnd" v-if="$slots.end"><slot name="end"/></div>
  </dialog>
</template>
