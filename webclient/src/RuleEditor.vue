<script setup lang="ts">
import {computed,nextTick,onMounted,onUnmounted,ref,watch} from 'vue'
import {useTask} from './useTask'
import {resetBuilderWindow,type Request} from './bridge'
import BuilderWindow from './BuilderWindow.vue'
import {BuilderSession,type Inputs} from './builderSession'
import Icon from './Icon.vue'
import Document from './Document.vue'
import RuleDialog from './RuleDialog.vue'
import RegexBuilder from './RegexBuilder.vue'
import RuleReport from './RuleReport.vue'
const props=defineProps<{initial:any;guided:boolean;identity:boolean;request:Request}>()
const emit=defineEmits<{close:[boolean]}>()
const {run,busy,error,message}=useTask()
const edit=ref(props.initial),guided=ref(props.guided),current=ref(''),modal=ref('')
const dialog=ref<HTMLDialogElement>(),viewer=ref<InstanceType<typeof Document>>()
const form=ref<any>({}),original=ref(''),test=ref<any>(),selection=ref<any>(),nextKey=ref('')
const data=computed(()=>edit.value.data),doc=computed(()=>edit.value.document)
const target=ref(''),assignment=ref<any>()
const candidate=computed(()=>doc.value?.identity?.targets.find((item:any)=>item.key===target.value))
const fields=computed<any[]>(()=>data.value.extract_rules.fields)
const idx=computed(()=>fields.value.findIndex(f=>f.key===current.value))
const group=ref(1),marks=ref('Alle markieren'),hidden=ref<string[]>([])
const dirty=computed(()=>JSON.stringify(form.value)!==original.value)
const shown=computed(()=>fields.value.filter(f=>!hidden.value.includes(f.key)&&marks.value!=='Alle ausblenden'&&
  (marks.value!=='Nur aktives Feld'||current.value===f.key)&&(marks.value!=='Nur Treffer'||hit(f.key)?.matched)))
const log=ref<string[]>([]),report=ref<any>(),proof=ref<any>(),library=ref<any[]>([]),pattern=ref<HTMLTextAreaElement>()
const info=ref<any>(),auto=ref(true),saved=ref(''),initialInfo=ref('')
const titles:Record<string,string>={assign:'Neue Herstellerkennung zuordnen',remove:'Feld löschen?',copy:'Feld duplizieren',options:'Feldoptionen',library:'Regex-Bibliothek',
  meta:'Regeldetails',log:'Sitzungsprotokoll',structure:'Strukturprüfung',diff:'Änderungsnachweis',batch:'Feldprüfung',
  release:'Regelprüfung',activate:'Regel aktivieren?',replace:'Markiertes Feld ersetzen?',discard:'Nicht übernommene Eingaben',details:'Testergebnis'}
const call=(action:string,args:object={})=>props.request('rule'+action,{ticket:edit.value.ticket,...args})
const hit=(key:string)=>doc.value?.rows.find((r:any)=>r.key===key)
function note(text:string){message.value=text;log.value.unshift(new Date().toLocaleTimeString()+' · '+text)}
const builders=new BuilderSession()
function applyBuilder(regex:string,anchor:unknown,input:Inputs){
  assign(regex,anchor)
  builders.apply(current.value,input,regex,!dirty.value)
  selection.value=null
}
function discard(){
  builders.discardField(current.value)
  selected(current.value)
}
function selected(key:string){
  selection.value=null
  const field=fields.value.find(f=>f.key===key)
  current.value=field?.key||''
  const s=field?.search_from
  form.value={key:current.value,regex:field?.regex||'',required:!!field?.required,
    mode:s?.after!==undefined?'after':s?.line!==undefined?'line':'none',after:s?.after||'',line:s?.line??0,
    column:data.value.excel_rules?.column_mapping?.[key]||'',dedupe:data.value.extract_rules.dedupe_fields?.includes(key)||false}
  original.value=JSON.stringify(form.value)
  test.value=undefined
  nextTick(()=>dialog.value?.querySelector('.fieldItem.selected')?.scrollIntoView({block:'nearest'}))
}
function search(){
  const f=form.value
  return f.mode==='after'?{after:f.after}:f.mode==='line'?{line:Number(f.line)}:null
}
function insert(value:string){
  const area=pattern.value!
  form.value.regex=form.value.regex.slice(0,area.selectionStart)+value+form.value.regex.slice(area.selectionEnd)
  closeModal()
}
function assign(regex:string,anchor?:any){
  form.value.regex=regex
  if(anchor){form.value.mode='after' in anchor?'after':'line';Object.assign(form.value,anchor)}
  modal.value=''
}
watch(form,()=>{test.value=undefined},{deep:true,flush:'sync'})
function closeModal(){modal.value='';error.value=''}
let pending:()=>void
function guard(fn:()=>void){
  if(!dirty.value)return fn()
  pending=fn
  modal.value='discard'
}
function exit(){guard(()=>emit('close',false))}
function select(key:string){
  if(key===current.value&&key)return run(()=>jump(key))
  guard(()=>{
    if(!key)builders.discardField('')
    selected(key);run(()=>jump(key))
  })
}
async function jump(key:string){
  await nextTick()
  if(!doc.value||!viewer.value)return
  const page=doc.value.hits[key]?.[0]?.page
  if(!viewer.value.text){
    if(page!=null&&page!==doc.value.page.number)doc.value.page=await call('Page',{page})
    await nextTick()
    await viewer.value.decode()
  }
  await viewer.value.jump()
}
function page(n:number,up:boolean){
  run(async()=>{doc.value.page=await call('Page',{page:n});await nextTick();await viewer.value?.decode();viewer.value?.place(up)})
}
function accept(state:any){
  edit.value=state
  proof.value=selection.value=null
  const targets=state.document?.identity?.targets||[]
  target.value=targets.length===1?targets[0].key:''
  assignment.value=null
  hidden.value=[]
  selected(fields.value[idx.value]?.key||fields.value[0]?.key||'')
  if(state.note)note(state.note)
}
function pdf(){
  run(async()=>{
    const result=await call('Pdf')
    if(!result)return
    const keep=form.value, snapshot=original.value, key=current.value
    accept(result)
    selected(key)
    form.value=keep;original.value=snapshot
    await jump(current.value)
  })
}
function mutate(action:string,params:object={},key=current.value,advance=false){
  run(async()=>{
    const result=await call(action,{key:current.value,...params})
    builders.changed(action,current.value,key)
    accept(result)
    if(key&&fields.value.some(f=>f.key===key))selected(key)
    closeModal()
    if(advance) selected(fields.value[idx.value+1]?.key||'')
    await jump(current.value)
  })
}
const dragging=ref(''), insertion=ref(-1)
function move(key:string, direction:'up'|'down'|'to', targetIndex?:number){
  if(busy.value||!key)return
  run(async()=>{
    const result=await call('Move',{key,direction,targetIndex})
    const byKey=new Map(fields.value.map(field=>[field.key,field]))
    data.value.extract_rules.fields=result.order.map((k:string)=>byKey.get(k))
    builders.changed('Move',key)
    edit.value.ticket=result.ticket
    edit.value.undo=result.undo
    edit.value.redo=result.redo
    proof.value=null
    note('Reihenfolge gespeichert.')
    await nextTick()
    if(direction!=='to')dialog.value?.querySelector('.fieldItem.selected')?.scrollIntoView({block:'nearest'})
  })
}
function dragStart(event:DragEvent,key:string){
  if(!event.dataTransfer||busy.value)return
  dragging.value=key
  event.dataTransfer.effectAllowed='move'
  event.dataTransfer.setData('application/x-are-field',key)
}
function dragOver(event:DragEvent,index:number){
  if(!dragging.value)return
  event.preventDefault()
  const row=event.currentTarget as HTMLElement
  const bounds=row.getBoundingClientRect()
  insertion.value=index+Number(event.clientY>bounds.top+bounds.height/2)
  const list=row.parentElement!
  const area=list.getBoundingClientRect()
  if(event.clientY<area.top+24)list.scrollTop-=24
  if(event.clientY>area.bottom-24)list.scrollTop+=24
}
function dragEnd(){
  dragging.value=''
  insertion.value=-1
}
function drop(){
  const key=dragging.value
  const from=fields.value.findIndex(f=>f.key===key)
  const dest=insertion.value-Number(insertion.value>from)
  dragEnd()
  if(from>=0&&dest>=0&&dest!==from)move(key,'to',dest)
}
function commit(advance=false){
  if(current.value&&form.value.key!==current.value&&modal.value!=='replace'){modal.value='replace';return}
  mutate(current.value?'Replace':'Add',{form:{...form.value,search:search()}},form.value.key,advance)
}
function testOne(){
  run(async()=>{
    test.value=await call('Test',{regex:form.value.regex,search:search(),group:group.value})
    note(test.value.error||(!test.value.matched?'Kein Treffer':'Treffer: '+test.value.value))
  })
}
function selectText(start:number,end:number){
  selection.value=null
  run(async()=>{selection.value=await call('Suggest',{start,end});note('Auswahl: '+selection.value.value)})
}
function showReport(which:string){
  run(async()=>{
    report.value=await call(which,{group:group.value})
    modal.value=which.toLowerCase()
  })
}
function assignKey(confirm=false){
  run(async()=>{
    if(confirm){
      const state=await call('AssignmentConfirm',{target:target.value,confirmation:assignment.value.confirmation,confirm:true})
      closeModal()
      accept(state)
      await jump(current.value)
    }else{
      assignment.value=await call('AssignmentCheck',{target:target.value})
      modal.value='assign'
    }
  })
}
function secondary(automatic=false){
  run(async()=>{
    const updated=await call(automatic?'SecondaryAuto':'SecondaryPdf')
    if(!updated)return
    Object.assign(edit.value,updated)
    proof.value=null
    note(automatic?'Zweitprüfung wieder automatisch':'Zweit-PDF: '+updated.secondaryFile)
    if(modal.value==='release'){
      modal.value=''
      proof.value=await call('Proof')
      modal.value='release'
    }
  })
}
function check(){
  if(dirty.value){error.value='Bitte zuerst das Feld übernehmen oder die Eingabe abbrechen.';return}
  run(async()=>{
    proof.value=null
    proof.value=await call('Proof')
    modal.value='release'
    note(proof.value.ready?'Entwurf geprüft':'Regelprüfung fehlgeschlagen')
  })
}
function activate(){
  if(dirty.value||!proof.value?.ready){closeModal();error.value='Bitte Änderungen übernehmen und erneut prüfen.';return}
  run(async()=>{
    await call('Activate',{attempt:proof.value.attempt,confirm:true})
    emit('close',true)
  })
}
function meta(){
  const item=data.value
  info.value={name:item.assay_name,lot:item.lot_rule?.regex||'',filename:item.excel_rules?.excel_filename_template||'',sheet:item.excel_rules?.sheetname_template||''}
  initialInfo.value=JSON.stringify(info.value)
  modal.value='meta'
}
function saveMeta(background=false){
  run(async()=>{
    const updated=await call('Meta',info.value)
    builders.changed('Meta',current.value)
    accept(updated)
    saved.value=new Date().toLocaleTimeString()
    initialInfo.value=JSON.stringify(info.value)
    if(!background)closeModal()
    await jump(current.value)
  })
}
function shortcut(e:KeyboardEvent){
  if(busy.value||modal.value||!e.ctrlKey||(e.target as Element).matches('input,textarea,select'))return
  const key=e.key.toLowerCase()
  if(key==='z'||key==='y'){
    e.preventDefault()
    const undo=key==='z'&&!e.shiftKey
    if(undo?edit.value.undo:edit.value.redo)guard(()=>mutate(undo?'Undo':'Redo'))
  }
}
let timer=0
onMounted(()=>{
  dialog.value?.showModal()
  accept(props.initial)
  run(()=>jump(current.value))
  timer=window.setInterval(()=>{
    if(modal.value==='meta'&&auto.value&&!busy.value&&initialInfo.value!==JSON.stringify(info.value))saveMeta(true)
  },45000)
})
onUnmounted(()=>{clearInterval(timer);resetBuilderWindow()})
</script>
<template>
  <dialog ref="dialog" class="studio" aria-label="Regel bearbeiten" @cancel.prevent="!busy&&!modal&&exit()" @keydown="shortcut">
    <div class="studioGrid" :inert="busy||modal==='builder'">
      <div class="studioTop">
        <button @click="exit"><Icon name="left"/>{{identity?'Änderungen':'RuleSuite'}}</button>
        <div class="ruleName"><small>ENTWURF · {{edit.keys?.join(' · ')||data.assay_key}}</small><h2 class="clip">{{data.assay_name}}</h2></div>
        <button @click="guided=!guided">{{guided?'Direkter Editor':'Geführter Modus'}}</button>
        <button class="primary" v-if="doc?.identity" @click="assignKey()" :disabled="!candidate||dirty">Kennung prüfen</button>
        <button class="primary" v-else @click="check" :disabled="!doc?.text||dirty">Regel prüfen</button>
        <button @click="modal='activate'" :disabled="!proof?.ready||dirty">Aktivieren</button>
      </div>
      <div class="ruleBar">
        <button @click="pdf"><Icon name="upload"/>PDF laden</button>
        <span class="clip" :title="doc?.file">{{doc?.file||'Keine Test-PDF'}}</span>
        <button class="secondaryChoice" :title="edit.secondaryFile||'Automatisch · Zweit-PDF selbst auswählen'"
          @click="secondary()"><span class="clip">Zweit-PDF: {{edit.secondaryFile||'Auto'}}</span></button>
        <button v-if="edit.secondaryFile" aria-label="Wieder automatisch" title="Wieder automatisch" @click="secondary(true)">×</button>
        <button title="Rückgängig (Strg+Z)" :disabled="!edit.undo" @click="guard(()=>mutate('Undo'))">↶</button>
        <button title="Wiederholen (Strg+Y)" :disabled="!edit.redo" @click="guard(()=>mutate('Redo'))">↷</button>
        <button @click="guard(meta)">Regeldetails</button>
        <button @click="showReport('Structure')">Struktur</button>
        <button @click="showReport('Diff')">Änderungen</button>
        <button @click="modal='log'">Protokoll</button>
      </div>
      <div class="guideBar newKey" v-if="doc?.identity">
        <b>Neue Kennung {{doc.identity.key}}</b>
        <span class="clip" :title="doc.identity.name">{{doc.identity.name}}</span>
        <select v-if="doc.identity.targets.length>1" v-model="target" aria-label="Aktive Zielregel">
          <option value="" disabled>Zielregel wählen …</option>
          <option v-for="row in doc.identity.targets" :key="row.key" :value="row.key">{{row.name}} · {{row.keys.join(', ')}}</option>
        </select>
        <template v-else-if="candidate">Bisher: {{candidate.keys.join(', ')}}</template>
        <template v-else>Keine passende aktive Regel · Nur Vorschau</template>
      </div>
      <div class="guideBar" v-if="guided">
        <b>{{idx<0?'Neues Feld':'Feld '+(idx+1)+' von '+fields.length}}</b>
        <span class="clip">{{!doc?'Test-PDF laden oder Entwurf weiterbearbeiten':dirty?'Regex testen und übernehmen':'Feld prüfen oder hinzufügen'}}</span>
        <button :disabled="idx<=0" @click="select(fields[idx-1].key)">Zurück</button>
        <button @click="select(fields[idx+1]?.key||'')">{{idx===fields.length-1?'Weiteres Feld':'Weiter'}}</button>
        <button @click="exit">Später</button>
      </div>
      <div class="authorGrid">
        <section class="panel fieldPanel">
          <h3>Extraktionsfelder <small>{{fields.length}}</small></h3>
          <div class="ruleLine">
            <select aria-label="Markierungen" v-model="marks" @change="hidden=[]">
              <option>Alle markieren</option><option>Alle ausblenden</option><option>Nur Treffer</option><option>Nur aktives Feld</option>
            </select>
          </div>
          <div class="fieldScroll">
            <div v-for="(f,i) in fields" :key="f.key" :class="['fieldItem',{selected:current===f.key,
              before:insertion===i,after:insertion===fields.length&&i===fields.length-1,dragging:dragging===f.key}]"
              @dragover="dragOver($event,i)" @drop.prevent="drop" @dragend="dragEnd">
              <span class="grip" draggable="true" @dragstart="dragStart($event,f.key)" title="Zum Verschieben ziehen" aria-hidden="true">⠿</span>
              <input type="checkbox" :aria-label="'Markieren '+f.key" :checked="shown.includes(f)"
                @change="hidden=shown.includes(f)?[...hidden,f.key]:hidden.filter(k=>k!==f.key)">
              <button @click="select(f.key)" :title="f.key">
                <span class="clip">{{f.key}}</span><small v-if="doc" class="clip" :class="{bad:!hit(f.key)?.matched}">{{hit(f.key)?.value||'Kein Treffer'}}</small>
              </button>
            </div>
          </div>
          <div class="fieldTools">
            <button @click="select('')">+ Neu</button>
            <button :disabled="!current" @click="guard(()=>{nextKey='';modal='copy'})">Duplizieren</button>
            <button title="Nach oben" :disabled="idx<=0" @click="move(current,'up')">↑</button>
            <button title="Nach unten" :disabled="idx<0||idx===fields.length-1" @click="move(current,'down')">↓</button>
            <button class="danger" :disabled="!current" @click="modal='remove'">Löschen</button>
          </div>
        </section>
        <Document v-if="doc" editing ref="viewer" :item="doc" :fields="shown" :focus="current" :busy="busy"
          @focus="select" @page="page" @selectText="selectText"/>
        <div class="panel emptyDocument" v-else>
          <Icon name="file"/><h3>Test-PDF auswählen</h3>
          <p>{{edit.secondaryFile?'Zweit-PDF: '+edit.secondaryFile:'Die Zweitprüfung läuft automatisch. Du kannst auch selbst eine zweite PDF auswählen.'}}</p>
          <button class="primary" @click="pdf">PDF laden</button>
        </div>
        <section class="panel fieldForm">
          <h3>{{current?'Feld bearbeiten':'Feld hinzufügen'}} <small v-if="dirty">Geändert</small></h3>
          <label>Feldschlüssel<input v-model.trim="form.key" placeholder="z. B. PCQ1_IST"></label>
          <div class="ruleLine"><label><input type="checkbox" v-model="form.required"> Pflichtfeld</label>
            <button @click="modal='options'">Feldoptionen</button></div>
          <label>Erkennungsregel (Regex)<textarea ref="pattern" v-model="form.regex" spellcheck="false" rows="3"/></label>
          <button class="primary" @click="modal='builder'">Regex-Baukasten ↗</button>
          <div class="ruleLine">
            <button @click="run(async()=>{library=await call('Library');modal='library'})">Bibliothek</button>
            <button :disabled="!selection" @click="assign(selection.suggestion.regex)">Aus Auswahl</button>
          </div>
          <div class="ruleLine">
            <button :disabled="!doc?.text||!form.regex" @click="testOne">Regex testen</button>
            <select title="Testgruppe" v-model="group" @change="test=null"><option v-for="i in [0,1,2,3]" :key="i" :value="i">Gruppe {{i}}</option></select>
          </div>
          <button class="clip testValue" :disabled="!test&&!current" :class="{bad:test&&!test.matched}" @click="modal='details'">
            {{test?(test.error||(!test.matched?'Kein Treffer':'Treffer: '+test.value)):hit(current)?.matched?'Wert: '+hit(current).value:'Noch nicht getestet'}}
          </button>
          <button @click="showReport('Batch')" :disabled="!doc?.text">Alle Felder testen</button>
          <div class="applyField">
            <button class="primary" :disabled="!form.key||!form.regex||!!current&&!dirty" @click="commit(guided)">
              {{guided?'Übernehmen & weiter':!current?'Feld hinzufügen':form.key===current?'Änderung anwenden':'Markiertes Feld ersetzen'}}
            </button>
            <button @click="discard" :disabled="!dirty">Abbrechen</button>
          </div>
        </section>
      </div>
      <div class="studioFoot" :class="{bad:error||doc&&!doc.text}">
        <span :class="{clip:!doc?.textHint}" :role="error&&!modal?'alert':'status'">{{busy?'Wird verarbeitet …':error||
          (doc&&!doc.text?doc.textHint||'Kein eindeutiger Assayabschnitt. Bitte PDF und Kennung prüfen.':message||'Bereit')}}</span>
        <button v-if="proof" :disabled="dirty" @click="modal='release'">Prüfnachweis</button>
        <span v-else-if="doc">{{doc.rows.filter((r:any)=>r.matched).length}} / {{fields.length}} Treffer</span>
      </div>
    </div>
    <BuilderWindow v-if="modal==='builder'" :title="'Regex-Baukasten · '+(form.key||'Neues Feld')" @closed="selection=null;closeModal()"
      @failed="closeModal();error='Baukasten konnte nicht geöffnet werden. Bitte erneut versuchen.'">
      <RegexBuilder :field="form.key" :selection="selection" :request="request" :ticket="edit.ticket" :existing="search()"
        v-bind="{initial:builders.read(current,form.regex).input,stale:builders.read(current,form.regex).stale}"
        @pause="builders.pause(current,$event)" @apply="applyBuilder"
        @cancel="builders.cancel(current);selection=null;closeModal()" @close="selection=null;closeModal()"/>
    </BuilderWindow>
    <RuleDialog v-else-if="modal" :title="titles[modal]" @close="closeModal" :busy="busy">
      <div v-if="error" role="alert" class="bad">{{error}}</div>
      <div v-if="modal==='options'" class="ruleOptions">
        <label>Suchbeginn<select v-model="form.mode"><option value="none">Dokumentanfang</option>
          <option value="line">Ab Zeile</option><option value="after">Nach Marker</option></select></label>
        <label v-if="form.mode==='after'">Marker (Regex)<input v-model="form.after"></label>
        <label v-if="form.mode==='line'">Zeile (ab 0)<input type="number" min="0" v-model="form.line"></label>
        <div class="ruleLine">
          <button :disabled="!selection" @click="form.mode='line';form.line=selection.line">Ab Auswahlzeile</button>
          <button :disabled="!selection" @click="form.mode='after';form.after=selection.marker">Nach Auswahl</button>
          <button :disabled="!selection?.previous" @click="form.mode='after';form.after=selection.previous">Nach Vorzeile</button>
        </div>
        <label>Excel-Spalte<input v-model="form.column"></label>
        <label><input type="checkbox" v-model="form.dedupe"> In Dublettenprüfung einbeziehen</label>
        <button class="primary" @click="closeModal">Zurück zum Feld</button>
      </div>
      <div v-else-if="modal==='meta'" class="ruleOptions">
        <label>Assayname<input v-model="info.name"></label>
        <label>Herstellerkennung<input readonly :value="data.assay_key"></label>
        <label>Kit-Charge · Regex<input v-model="info.lot"></label>
        <div class="ruleSplit">
          <label>Dateiname<input v-model="info.filename"></label>
          <label>Tabellenblatt<input v-model="info.sheet"></label>
        </div>
        <label><input type="checkbox" v-model="auto"> Automatisch speichern (alle 45 s) {{saved}}</label>
        <div class="ruleLine"><button :disabled="initialInfo!==JSON.stringify(info)" @click="mutate('Sync')">Spalten abgleichen</button>
          <button class="primary" @click="saveMeta()">Speichern</button></div>
        <details><summary>Spaltenzuordnung</summary><pre>{{JSON.stringify(data.excel_rules?.column_mapping,null,2)}}</pre></details>
      </div>
      <div v-else-if="modal==='library'">
        <div v-for="entry in library" :key="entry.name" class="libRow">
          <button @click="insert(entry.pattern)">{{entry.name}}</button>
          <div><code>{{entry.pattern}}</code><p>{{entry.explain}}</p></div>
        </div>
      </div>
      <div v-else-if="modal==='details'">
        <p>{{test?.error||test?.value||hit(current)?.value||'Kein Treffer'}}</p>
        <pre>{{test?.context_snippet||hit(current)?.regex}}</pre>
        <button @click="test=null;closeModal()">Ergebnis leeren</button>
      </div>
      <template v-else-if="modal==='log'"><p v-for="(line,i) in log" :key="i">{{line}}</p></template>
      <div v-else-if="modal==='copy'" class="ruleOptions">
        <label>Neuer Feldschlüssel<input v-model.trim="nextKey"></label>
        <button class="primary" :disabled="!nextKey" @click="mutate('Duplicate',{newKey:nextKey},nextKey)">Duplizieren</button>
      </div>
      <template v-else-if="modal==='discard'">
        <p>Das aktuelle Feld wurde geändert. Ungespeicherte Eingaben verwerfen?</p>
        <div class="ruleLine"><button @click="closeModal">Zurück</button><button @click="closeModal();discard();pending()">Verwerfen</button></div>
      </template>
      <template v-else-if="modal==='replace'||modal==='remove'">
        <p>{{modal==='remove'?'Feld „'+current+'“ aus diesem Entwurf löschen?':'„'+current+'“ durch „'+form.key+'“ ersetzen?'}}</p>
        <div class="ruleLine"><button @click="closeModal">Abbrechen</button>
          <button v-if="modal==='remove'" class="danger" @click="mutate('Remove')">Löschen</button>
          <button v-else class="primary" @click="commit(guided)">Feld ersetzen</button>
        </div>
      </template>
      <template v-else-if="modal==='assign'">
        <h3>{{doc.identity.key}} → {{candidate.name}} · {{candidate.keys.join(', ')}}</h3>
        <p>Geprüft wurde die aktive Regel. Der Entwurf wird nicht aktiviert.</p>
        <section v-for="(row,i) in assignment.reports" :key="i">
          <strong :class="row.ok?'good':'bad'">{{row.file}} · {{Object.values(row.fields).filter(v=>v!=null&&String(v).trim()).length}}
            von {{Object.keys(row.fields).length}} Feldern · {{row.ok?'Bestanden':'Nicht bestanden'}}</strong>
          <details><summary>Feldwerte anzeigen</summary>
            <table><tbody><tr v-for="(value,key) in row.fields" :key="key"><td>{{key}}</td><td>{{value??'–'}}</td></tr></tbody></table>
          </details>
        </section>
        <p v-if="!assignment.ok" class="bad">Die Regel passt nicht vollständig. Bitte Regel bearbeiten oder eine eigene Variante anlegen.</p>
        <div class="dialogEnd"><button @click="closeModal">Abbrechen</button>
          <button v-if="assignment.ok" class="primary" @click="assignKey(true)">Kennung dauerhaft zuordnen</button>
        </div>
      </template>
      <template v-else-if="modal==='activate'">
        <p v-if="edit.keys?.length>1">Diese Regel gilt für alle Kennungen: {{edit.keys.join(', ')}}</p>
        <p>{{data.assay_name}} · {{proof.mode==='update'?'Aktive Regel aktualisieren':'Neue Regel aktivieren'}}?</p>
        <p>{{proof.changes.length}} Änderungen · {{proof.secondary.status==='passed'?'Zweitprüfung bestanden':'Zweitprüfung noch offen'}}</p>
        <p v-if="identity">Danach kannst du diesen Fall unter „Änderungen“ erneut verarbeiten.</p>
        <div class="ruleLine"><button @click="closeModal">Abbrechen</button><button class="primary" @click="activate">Jetzt aktivieren</button></div>
      </template>
      <RuleReport v-else :mode="modal" :report="report" :proof="proof" :fields="fields" :text="doc?.text||''"
        @secondary="secondary"
        @focus="key=>{closeModal();select(key)}" @activate="!dirty&&(modal='activate')" @close="closeModal" @later="exit"/>
    </RuleDialog>
  </dialog>
</template>
