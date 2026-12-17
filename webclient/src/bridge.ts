type Reply = {id:number, result:unknown, error?:string}
interface Channel {
  addEventListener(type:'message', cb:(event:MessageEvent<Reply>)=>void):void
  postMessage(data:unknown):void
}
const channel = (window as unknown as {chrome?:{webview?:Channel}}).chrome?.webview
export function resetBuilderWindow(){
  channel?.postMessage({action:'builderWindowReset'})
}
let id = 0
const waiting = new Map<number, {resolve:(value:any)=>void,reject:(err:Error)=>void}>()
channel?.addEventListener('message', ({data})=>{
  const task = waiting.get(data.id)
  if (!task) return
  waiting.delete(data.id)
  if (data.error) task.reject(new Error(data.error))
  else task.resolve(data.result)
})
export type Login = {token:string, initials:string, workspace:boolean}
export type Request = (action:string,args?:object)=>Promise<any>
export function call<T>(action:string, token='', args:object={}):Promise<T> {
  return new Promise((resolve,reject)=>{
    if (!channel) throw new Error('Bitte die Desktop-App starten.')
    waiting.set(++id,{resolve,reject})
    channel.postMessage({id, action, token, args})
  })
}
