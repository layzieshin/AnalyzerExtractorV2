<script setup lang="ts">
import QcTip from './QcTip.vue'
defineProps<{layers:{manufacturer:boolean;sd:boolean}}>()
</script>
<template>
  <div class="qcLayers" role="group" aria-label="Diagramm und Druckkopie">
    <label><input type="checkbox" v-model="layers.manufacturer"> Herstellergrenzen anzeigen<QcTip topic="Herstellergrenzen" text="MIN und MAX im Diagramm und der Druckkopie. Ein Pfeil zeigt eine Grenze außerhalb der Skala. Das Original behält alle Grenzen."/></label>
    <label><input type="checkbox" v-model="layers.sd"> SD-Grenzen anzeigen<QcTip topic="SD-Grenzen" text="Zeigt die Mitte und ±1, 2 und 3 SD der bestätigten Referenz. Ausblenden verändert weder die Westgard-Prüfung noch das Original."/></label>
  </div>
</template>
