<script setup lang="ts">
import {label, type Field, type Hit} from './model'
import Icon from './Icon.vue'
defineProps<{rows:Field[]; compare:boolean; hits:Record<string,Hit[]>; focus?:string; ghost?:boolean}>()
defineEmits<{focus:[string]}>()
</script>
<template>
  <div :class="['rows', {compare,ghost}]" :inert="ghost">
    <button v-for="row in rows" :key="row.key" class="data-row"
      :aria-pressed="focus===row.key" :class="{changed:row.changed,missing:!row.value || (compare && !row.next)}"
      @click="$emit('focus',row.key)">
      <span :title="row.key">{{label(row.key)}}</span>
      <strong>{{row.value || 'Fehlt'}}</strong>
      <strong v-if="compare">{{row.next || 'Fehlt'}}</strong>
      <span class="pageRef" v-else-if="hits[row.key]">{{hits[row.key][0].page+1}} <Icon name="target"/></span>
      <small v-else title="Keine eindeutige Markierung">Manuell</small>
    </button>
  </div>
</template>
