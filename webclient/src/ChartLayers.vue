<script setup lang="ts">
defineProps<{layers:{manufacturer:boolean;sd:boolean}}>()
</script>
<template>
  <div class="qcLayers" role="group" aria-label="Diagramm und Druckkopie">
    <label><input type="checkbox" v-model="layers.manufacturer"> Herstellergrenzen anzeigen</label>
    <label><input type="checkbox" v-model="layers.sd"> SD-Grenzen anzeigen</label>
  </div>
</template>
