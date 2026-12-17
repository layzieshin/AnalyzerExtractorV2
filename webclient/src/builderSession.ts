// Editor-only authoring state. Never part of a field sent to ruleAdd/ruleReplace.
export type Inputs = {spec:Record<string,string|boolean>; useSearch:boolean}
type Bound = Inputs & {regex:string}
type Field = {saved?:Bound; applied?:Bound; paused?:Inputs}
type Fields = Map<string,Field>
function copy(input:Inputs):Inputs {
  return {spec:{...input.spec},useSearch:input.useSearch}
}

export class BuilderSession {
  private fields:Fields = new Map()
  private undo:Fields[] = []
  private redo:Fields[] = []

  read(key:string, regex:string) {
    const field=this.fields.get(key)
    const input=field?.paused ?? field?.applied
    return {input:input && copy(input), stale:!!field?.applied && field.applied.regex!==regex}
  }
  pause(key:string, input:Inputs) {
    this.fields.set(key,{...this.fields.get(key),paused:copy(input)})
  }
  cancel(key:string) {
    this.fields.set(key,{...this.fields.get(key),paused:undefined})
  }
  apply(key:string, input:Inputs, regex:string, unchanged:boolean) {
    const applied={...copy(input),regex}
    this.fields.set(key,{applied,saved:unchanged ? applied : this.fields.get(key)?.saved})
  }
  discardField(key:string) {
    const saved=this.fields.get(key)?.saved
    this.fields.set(key,{saved,applied:saved})
  }

  // Mirror Draft.change only after success, including meta edits and column sync.
  // Entries are replaced, not mutated, so shallow map snapshots are sufficient.
  changed(action:string, key:string, target=key) {
    if(action==='Undo'||action==='Redo'){
      const [from,to]=action==='Undo'?[this.undo,this.redo]:[this.redo,this.undo]
      const snapshot=from.pop()
      if(snapshot){to.push(this.fields);this.fields=snapshot}
      return
    }
    const before=new Map(this.fields)
    const entry=this.fields.get(key)
    if(action==='Add')before.delete('')
    if(action==='Replace' && entry?.applied!==entry?.saved)
      before.set(key,{saved:entry?.saved,applied:entry?.saved})
    this.undo.push(before)
    if(this.undo.length>40)this.undo.shift()
    this.redo=[]
    if(action==='Add'||action==='Replace'){
      this.fields.delete(key)
      this.fields.set(target,{...entry,saved:entry?.applied})
    }else if(action==='Duplicate'){
      this.fields.set(target,{...entry})
    }else if(action==='Remove'){
      this.fields.delete(key)
    }
  }
}
