<script setup lang="ts">
defineProps<{name:string}>()
const paths:Record<string,string>={
  chart:'M3 3v18h18M6 15l4-6 5 4 6-9',pulse:'M2 12h5l3-9 4 18 3-9h5',
  home:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  options:'M3 6h7m4 0h7M3 18h11m4 0h3M3 12h2m4 0h12M10 4h4v4h-4zM5 10h4v4H5zM14 16h4v4h-4z',
  changes:'M3 6h17l-4-4M21 18H4l4 4M20 6l-4 4M4 18l4-4',
  upload:'M4 14v6h16v-6M12 16V3m-5 5 5-5 5 5',
  refresh:'M20 6v5h-5M4 18v-5h5M5 8a8 8 0 0 1 14 1l1 2M4 13l1 2a8 8 0 0 0 14 1',
  user:'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2',
  left:'M15 5l-7 7 7 7', right:'M9 5l7 7-7 7', minus:'M5 12h14', plus:'M5 12h14M12 5v14',
  check:'M4 12l5 5L20 6', list:'M8 5h13M8 12h13M8 19h13M3 5h.2M3 12h.2M3 19h.2',
  file:'M14 2H5v20h14V7l-5-5v5h5M9 12h6M9 16h6',
  target:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M1 12h5m12 0h5M12 1v5m0 12v5M12 12h.1',
  enter:'M20 5v10H4m5-5-5 5 5 5',close:'M5 5l14 14M19 5 5 19',
  note:'M4 3h16v14H9l-5 4zM8 8h8M8 12h5',
  expand:'M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5',
  search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5',
  out:'M10 4H4v16h6M9 12h12m-5-5 5 5-5 5'
}
</script>
<template><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor"
 stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="paths[name]"/></svg></template>
