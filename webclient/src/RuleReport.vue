<script setup lang="ts">
defineProps<{mode:string;report:any;proof:any;fields:any[];text:string}>()
defineEmits<{focus:[string];activate:[];close:[];later:[];secondary:[automatic:boolean]}>()
</script>
<template>
  <template v-if="mode==='release'">
    <div class="ruleSplit">
      <section v-for="(label,k) in {primary:'Test-PDF',secondary:proof.secondaryFile?'Manuelle Zweitprüfung':'Automatische Zweitprüfung'}" :key="k">
        <h3>{{label}}</h3>
        <strong :class="proof[k].status==='passed'?'good':proof[k].status==='failed'?'bad':'pending'">
          {{proof[k].status==='passed'?'Bestanden':proof[k].status==='failed'?'Nicht bestanden':'Noch offen'}}
        </strong>
        <p>{{proof[k].file||(k==='secondary'&&proof.secondaryFile)||'Keine geeignete zweite PDF gefunden.'}}</p>
        <p v-if="proof[k].message">{{proof[k].message}}</p>
        <p v-if="proof[k].missing?.length">Fehlt: {{proof[k].missing.join(', ')}}</p>
        <div v-if="k==='secondary'" class="ruleLine secondActions">
          <button @click="$emit('secondary',false)">{{proof.secondaryFile?'PDF wechseln':'Zweit-PDF auswählen'}}</button>
          <button v-if="proof.secondaryFile" @click="$emit('secondary',true)">Wieder automatisch</button>
        </div>
      </section>
    </div>
    <div class="ruleLine">
      <button @click="$emit('later')">Später</button><button @click="$emit('close')">Im Editor</button>
      <button class="primary" :disabled="!proof.ready" @click="$emit('activate')">Aktivieren …</button>
    </div>
    <p class="bad" v-if="proof.errors.length">{{proof.errors.join(' · ')}}</p>
    <table><thead><tr><th>Feld</th><th>Test-PDF</th><th>Zweitprüfung</th></tr></thead>
      <tbody><tr v-for="f in fields" :key="f.key"><td>{{f.key}}</td>
        <td>{{proof.primary.data[f.key]??'–'}}</td><td>{{proof.secondary.data[f.key]??'–'}}</td></tr></tbody>
    </table>
    <details><summary>Änderungen · {{proof.changes.length}}</summary><pre>{{JSON.stringify(proof.changes,null,2)}}</pre></details>
  </template>
  <template v-else-if="mode==='batch'">
    <h3>{{report.hits}} von {{report.total_fields}} Treffern</h3>
    <details v-for="r in report.results" :key="r.key">
      <summary>{{r.key}} · {{r.error||r.value||'Kein Treffer'}}</summary>
      <code>{{r.regex}}</code><p v-if="r.span">{{Array.from(text).slice(Math.max(0,r.span[0]-60),r.span[1]+60).join('')}}</p>
      <button @click="$emit('focus',r.key)">Zum Feld</button>
    </details>
    <button @click="$emit('close')">Ergebnisse leeren</button>
  </template>
  <template v-else-if="mode==='structure'">
    <b>{{report.ok?'Struktur in Ordnung':'Struktur prüfen'}}</b><p v-for="e in report.errors" :key="String(e)">{{e}}</p>
  </template>
  <template v-else>
    <h3>{{report.changes.length}} Änderungen</h3>
    <details v-for="(item,i) in report.changes" :key="i">
      <summary>{{item.path}}</summary><pre>{{JSON.stringify(item,null,2)}}</pre>
    </details>
  </template>
</template>
