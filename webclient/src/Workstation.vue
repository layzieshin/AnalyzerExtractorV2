<script setup lang="ts">
import {computed, nextTick, onBeforeUnmount, onMounted, ref, watch} from 'vue'
import {call,type Login} from './bridge'
import {type Entry,type Case,type Page,label} from './model'
import Document from './Document.vue'
import Rows from './Rows.vue'
import Icon from './Icon.vue'
import './workstation.css'

const props=defineProps<{session:Login;leaving:boolean;target?:string}>()
defineEmits<{logout:[];home:[]}>()
let linked=props.target
const entries=ref<Entry[]>([]), item=ref<Case>(), search=ref('')
const loading=ref(''), error=ref(''), saved=ref(''), comment=ref(''), dialog=ref<HTMLDialogElement>()
const failure=ref(''),reason=ref('')
const failed=computed(()=>item.value?.analyzer==='failed'||!!failure.value)
const busy=computed(()=>!!loading.value || props.leaving)
const rail=ref(true), focus=ref(''), mode=ref(''), area=ref<HTMLElement>()
const viewer=ref<InstanceType<typeof Document>>()
const start=ref(0), count=ref(0), past=ref<number[]>([])
const filtered=computed(()=>entries.value.filter(e=>[e.plate,e.assay,e.file,e.lot,e.analyzer==='failed'?'Wiederholung nötig Analysenlauf fehlgeschlagen':''].join(' ').toLowerCase().includes(search.value.trim().toLowerCase())))
const visible=computed(()=>item.value?.rows.slice(start.value,start.value+count.value)||[])
const last=computed(()=>start.value+count.value===item.value?.rows.length)
const locked=computed(()=>!!(item.value?.blocked || item.value?.incomplete || item.value?.compare))
const manual=computed(()=>visible.value.some(f=>!item.value?.hits[f.key]?.length))
const request=<T,>(action:string,args:object={})=>call<T>(action,props.session.token,args)
async function work(title:string,fn:()=>Promise<void>){
  if(busy.value) return
  loading.value=title
  error.value=saved.value=''
  try{await fn()}
  catch(e){error.value=(e as Error).message}
  finally{loading.value=''}
}
function measure(){
  const target=area.value
  if(!target) return
  let h=0, n=0
  for(const row of Array.from(target.querySelectorAll('.ghost .data-row')).slice(start.value)){
    h+=row.getBoundingClientRect().height
    if(h>target.clientHeight) break
    n++
  }
  count.value=n
  if(focus.value && !visible.value.some(field=>field.key===focus.value)) focus.value=''
}
const observer=new ResizeObserver(measure)
watch(area,(el)=>{observer.disconnect(); if(el){observer.observe(el);measure()}},{flush:'post'})
const docKey=ref(0)
async function show(next:Case){
  item.value=next
  const queueEntry=entries.value.find(e=>e.id===next.id)
  if(queueEntry){
    const {id,assay,file,device,lot,plate,date,time,pending}=next
    Object.assign(queueEntry,{id,assay,file,device,lot,plate,date,time,pending})
  }
  start.value=count.value=0
  past.value=[]
  focus.value=''
  comment.value='';failure.value=reason.value=''
  docKey.value++
  await nextTick()
  await group()
  document.querySelector('.cases [aria-current=true]')?.scrollIntoView({block:'nearest'})
}
async function open(id:string){
  item.value=undefined
  await show(await request<Case>('open',{id}))
}
function refresh(){
  return work('Arbeitsliste wird geladen',async()=>{
    item.value=undefined
    entries.value=[]
    const target=linked
    linked=undefined
    entries.value=await request<Entry[]>('queue',{target})
    if(filtered.value.length) await open(filtered.value[0].id)
  })
}
async function loadPage(n:number,up=false){
  const c=item.value!
  if(c.page?.number!==n) c.page=await request<Page>('page',{ticket:c.ticket,page:n})
  await nextTick()
  await viewer.value?.decode()
  viewer.value?.place(up)
}
async function jump(key:string){
  focus.value=key
  const hit=item.value?.hits[key]?.[0]
  if(hit && !viewer.value?.text && item.value?.page?.number!==hit.page) await loadPage(hit.page)
  else await viewer.value?.decode()
  if(!hit) return
  await viewer.value?.jump()
}
async function group(){
  await nextTick()
  measure()
  await nextTick()
  const key=visible.value[0]?.key
  if(key) await jump(key)
  else await viewer.value?.decode()
}
function select(key:string){
  if(!busy.value) work('Fundstelle wird geladen',()=>jump(key))
}
function page(n:number,up:boolean){
  work('Seite wird geladen',()=>loadPage(n,up))
}
function change(action:string){
  dialog.value?.close()
  work(action==='analyze'?'Neuanalyse läuft':'Revision wird ausgewählt',async()=>{
    await show(await request<Case>(action,{ticket:item.value!.ticket}))
  })
}
function ready(){
  if(!viewer.value?.text && !viewer.value?.decoded) return false
  measure()
  const actual=Array.from(area.value?.querySelectorAll('.rows:not(.ghost) .data-row')||[])
  return count.value>0 && actual.length===count.value && actual.every((e,i)=>
    e.getBoundingClientRect().bottom<=area.value!.getBoundingClientRect().bottom+.1 &&
    e.querySelector('span')?.title===visible.value[i]?.key)
}
function move(back=false){
  const c=item.value
  if(!c || busy.value || dialog.value?.open || error.value || (back && !start.value) || (!back && !ready())) return
  if(locked.value){
    if(!back && last.value) return
    if(back) start.value=past.value.pop()||0
    else{past.value.push(start.value); start.value+=count.value}
    return work('Ansicht wird geladen',group)
  }
  const acknowledge=failed.value
  work(back?'Vorherige Gruppe':last.value?(acknowledge?'Kenntnisnahme wird gespeichert':'Validierung wird gespeichert'):'Gruppe wird bestätigt', async()=>{
    const result=await request<{ticket:string; start:number; saved?:boolean}>(back?'back':'confirm',
      {ticket:c.ticket,keys:visible.value.map(f=>f.key),final:last.value,comment:comment.value,
       failureReason:acknowledge?failure.value:undefined})
    if(result.saved){
      const index=filtered.value.findIndex(e=>e.id===c.id)
      entries.value=entries.value.filter(e=>e.id!==c.id)
      item.value=undefined
      saved.value=c.assay+(acknowledge?' · Gesehen – Analysenlauf fehlgeschlagen · ':' · validiert durch ')+props.session.initials
      const next=filtered.value[Math.max(index,0)]||filtered.value[0]
      if(next) await open(next.id)
    }else{
      c.ticket=result.ticket
      start.value=result.start
      await group()
    }
  })
}
function keydown(e:KeyboardEvent){
  if(e.key!=='Enter' || e.isComposing || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return
  if(e.repeat){e.preventDefault();return}
  if(dialog.value?.open || busy.value || error.value ||
    (e.target as Element)?.closest('input,textarea,button,select,[contenteditable=true]')) return
  if(!locked.value){e.preventDefault();move()}
}
const draftNote=ref('')
function popup(name:string){
  if(name==='failure')reason.value=failure.value
  if(name==='note') draftNote.value=comment.value
  mode.value=name
  dialog.value?.showModal()
}
function unfocus(e:MouseEvent){
  if(e.detail && (e.target as Element)?.closest('button') && document.activeElement instanceof HTMLButtonElement)
    document.activeElement.blur()
}
onMounted(()=>{window.addEventListener('keydown',keydown); refresh()})
onBeforeUnmount(()=>{window.removeEventListener('keydown',keydown);observer.disconnect()})
</script>
<template>
  <div class="workspace" @click="unfocus">
    <aside v-if="rail">
      <strong class="brand"><img src="./analyzer.svg" alt="" width="34" height="34"> Analyzer</strong>
      <div class="queueTitle">Arbeitsliste <span>{{entries.length}}</span>
        <button class="icon" title="Aktualisieren" @click="refresh" :disabled="busy"><Icon name="refresh"/></button>
      </div>
      <label class="search"><Icon name="search"/><input type="search" v-model="search" placeholder="Fälle suchen" title="Assay, Platte, Charge, Datei oder Wiederholung nötig" aria-label="Arbeitsliste filtern"></label>
      <div class="cases">
        <button v-for="e in filtered" :key="e.id" :aria-current="e.id===item?.id"
            @click="work('Bericht wird geladen',()=>open(e.id))" :disabled="busy || e.id===item?.id">
          <strong>{{e.assay}}</strong><span v-if="e.analyzer==='failed'">Wiederholung nötig</span>
          <span class="clip">{{e.plate || e.file}}</span>
          <small>{{e.date}} · {{e.time.slice(0,5)}} <em v-if="e.pending">Vergleich</em></small>
        </button>
        <p v-if="!busy && !filtered.length">{{search?'Keine Treffer':'Keine offenen Fälle'}}</p>
      </div>
      <button class="switch" :disabled="busy" @click="$emit('logout')" title="Benutzer wechseln">
        <b>{{session.initials}}</b><span>Benutzer wechseln</span><Icon name="out"/>
      </button>
    </aside>
    <main>
      <header>
        <button v-if="session.workspace" class="icon" title="Zur Arbeitsübersicht" :disabled="busy" @click="$emit('home')"><Icon name="left"/></button>
        <button class="icon" title="Arbeitsliste ein-/ausblenden" @click="rail=!rail"><Icon name="list"/></button>
        <div class="identity">
          <small>Prüfplatz <span v-if="item"> / {{item.plate || item.file}}</span></small>
          <h1 class="clip">{{item?.assay || 'Validierung'}}</h1>
        </div>
        <div class="facts" v-if="item">
          <span>Gerät<strong>{{item.device}}</strong></span>
          <span>Charge<strong>{{item.lot}}</strong></span>
        </div>
        <button v-if="item?.analyzer==='passed' && !item.compare" :disabled="busy || !!item.blocked || item.incomplete"
          @click="popup('failure')">{{failure?'Ausfall ändern':'Ausfall melden …'}}</button>
        <button v-if="item" :disabled="busy || !!item.blocked" @click="popup('analyze')"><Icon name="refresh"/>Erneut analysieren</button>
        <button v-if="!rail" :disabled="busy" @click="$emit('logout')" title="Benutzer wechseln">{{session.initials}}<Icon name="out"/></button>
      </header>
      <div v-if="error" class="notice problem" role="alert">{{error}}<button @click="refresh">Aktualisieren</button></div>
      <div v-if="saved" class="notice" role="status"><Icon name="check"/>{{saved}}<button class="icon" @click="saved=''" title="Schließen"><Icon name="close"/></button></div>
      <div v-if="loading" class="loading" role="status">{{loading}} …</div>
      <div v-if="item" class="panels" :inert="busy">
        <Document :item="item" :key="docKey" ref="viewer" :fields="visible" :focus="focus" :busy="busy" @page="page" @focus="select"/>
        <section class="panel values">
          <div class="tools">
            <h2>{{item.compare?'Neuanalyse':'Ergebnisse'}}</h2>
            <small class="badge">{{item.compare?'Vergleich':item.revision?'Revision '+item.revision:'Zur Prüfung'}}</small>
            <button v-if="item.compare" @click="popup('meta')" class="plain">Details</button>
            <button v-else @click="popup('note')" class="plain" title="Kommentar"><Icon name="note"/>{{comment?'Notiz ändern':'Kommentar'}}</button>
          </div>
          <div class="statusline">
            <span>Felder <b>{{count?start+1:0}}–{{start+count}}</b> von {{item.rows.length}}</span>
            <small v-if="item.compare">{{item.rows.filter(f=>f.changed).length}} geändert</small>
            <small v-else-if="!locked">{{start}} bestätigt</small>
          </div>
          <div class="progress"><div :style="{width:(start/(item.rows.length||1)*100)+'%'}"/></div>
          <div v-if="item.blocked || item.compare?.error || (item.incomplete && !item.compare)" class="warn">
            {{item.blocked || (item.compare?'Vergleich eingeschränkt.':'Felder fehlen. Bitte Regel prüfen.')}}
            <button v-if="item.compare?.error" @click="popup('meta')">Grund</button>
          </div>
          <div v-if="failed" class="warn" role="status">Analyse muss wiederholt werden · Von der Statistik ausgeschlossen
            <strong v-if="item.rows.some(r=>!r.value)"> · Fehlende Werte am Original prüfen</strong></div>
          <div class="columns" :class="{compare:item.compare}">
            <span>Feld</span><span>{{item.compare?'Bisher':'Wert'}}</span><span>{{item.compare?'Neu':'PDF'}}</span>
          </div>
          <div class="fieldArea" ref="area">
            <Rows :rows="visible" :hits="item.hits" :compare="!!item.compare" :focus="focus" @focus="select"/>
            <Rows :rows="item.rows" :hits="item.hits" :compare="!!item.compare" ghost/>
            <div class="blank" v-if="!count">Zu wenig Platz. Bitte Fenster vergrößern.</div>
          </div>
          <div class="hint" :class="{manual}">
            <Icon name="target"/>{{manual?'Ohne eindeutige Markierung: manuell prüfen.':item.compare?'Auswahl übernimmt die ganze Revision.':'Feld auswählen, um zur Fundstelle zu springen.'}}
          </div>
          <footer>
            <button :disabled="!start || !!error" @click="move(true)" title="Vorherige Gruppe"><Icon name="left"/>Zurück</button>
            <button v-if="locked" class="primary" :disabled="last || !count" @click="move()">Weiter<Icon name="right"/></button>
            <button v-else class="primary" :disabled="!count || !!error" @click="move()">
              <Icon v-if="last" name="check"/>{{last?(failed?'Als gesehen bestätigen':'Mit '+session.initials+' validieren'):'Gruppe bestätigen'}}<kbd>Enter <Icon name="enter"/></kbd>
            </button>
          </footer>
          <div v-if="item.compare" class="choices">
            <button :disabled="!item.compare.keep || !!item.blocked" @click="change('keep_old')">Bisherige behalten</button>
            <button class="primary" :disabled="!item.compare.accept || !!item.blocked" @click="change('accept_new')">Neue übernehmen</button>
          </div>
        </section>
      </div>
      <div v-else-if="!busy && !error" class="blank"><h2>{{entries.length?'Fall aus der Arbeitsliste wählen':'Keine offenen Validierungen'}}</h2>
        <button @click="refresh"><Icon name="refresh"/>Aktualisieren</button></div>
    </main>
    <dialog ref="dialog">
      <button title="Schließen" class="icon" @click="dialog?.close()"><Icon name="close"/></button>
      <template v-if="mode==='analyze'">
        <h2>Erneut analysieren?</h2>
        <p>{{item?.assay}} · {{item?.plate}}</p>
        <p>Die aktuelle Regel wird auf das Original angewendet. Der bisherige Stand bleibt erhalten. Der Prüffortschritt und die ungespeicherte Notiz werden zurückgesetzt.</p>
        <button @click="dialog?.close()">Abbrechen</button>
        <button class="primary" @click="change('analyze')">Analyse starten</button>
      </template>
      <template v-else-if="mode==='failure'">
        <h2>Analysenlauf fehlgeschlagen</h2>
        <p>{{item?.assay}} · {{item?.plate}} – Gerätekriterien erfüllt.</p>
        <p>Nur bei einem Fehlversuch. Bei falsch ausgelesenen Werten bitte die Regel prüfen. Gespeichert wird erst mit „Als gesehen bestätigen“.</p>
        <label>Kurze Begründung (Pflichtfeld)<textarea v-model="reason" rows="3" maxlength="1000"></textarea></label>
        <button @click="dialog?.close()">Abbrechen</button>
        <button v-if="failure" @click="failure='';dialog?.close()">Kennzeichnung entfernen</button>
        <button class="primary" :disabled="!reason.trim()" @click="failure=reason.trim();dialog?.close()">Ausfall vormerken</button>
      </template>
      <template v-else-if="mode==='note'">
        <h2>Kommentar zur Validierung</h2>
        <textarea v-model="draftNote" rows="4" maxlength="1000" aria-label="Kommentar"></textarea>
        <button class="primary" @click="comment=draftNote;dialog?.close()">Übernehmen</button>
      </template>
      <template v-else>
        <h2>Details zur Neuanalyse</h2>
        <p class="warn" v-if="item?.compare?.error">{{item.compare.error}}</p>
        <div class="meta"><b>Merkmal</b><b>Bisher</b><b>Neu</b>
          <template v-for="m in item?.compare?.details" :key="m.name">
            <span>{{m.name}}</span><span>{{m.old}}</span><span>{{m.new}}</span>
          </template>
        </div>
      </template>
    </dialog>
  </div>
</template>
