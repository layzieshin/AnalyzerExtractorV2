export type Entry = {
  id:string; assay:string; file:string; device:string; lot:string; plate:string
  date:string; time:string; pending:boolean; analyzer?:string
}
export type Page = {src:string; number:number; count:number; width:number; height:number}
export type Hit = {page:number; start:number; end:number; x:number; y:number; w:number; h:number}
export type Field = {key:string; value:string; next?:string; changed?:boolean}
export type Case = Entry & {
  ticket:string; page:Page|null; text:string; hits:Record<string,Hit[]>; rows:Field[]
  blocked:string; revision:number; incomplete:boolean
  compare:null | {keep:boolean; accept:boolean; error:string; details:{name:string;old:string;new:string}[]}
}
export const label = (key:string)=>({
  PLATTE:'Plattenname', ZEIT:'Uhrzeit', DATUM:'Datum', ANWENDER:'Anwender', TEST:'Test',
  CHARGE:'Kit-Charge', HALTBARKEIT:'Haltbarkeit', VALIDATION:'Validierung'
} as Record<string,string>)[key] || key.replaceAll('_',' · ')
