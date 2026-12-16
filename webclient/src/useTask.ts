import {ref} from 'vue'
export function useTask(){
  const busy=ref(false),message=ref(''),error=ref('')
  async function run(task:()=>Promise<void>){
    if(busy.value) return
    busy.value=true
    message.value=error.value=''
    try{await task()}catch(e){error.value=(e as Error).message}
    finally{busy.value=false}
  }
  return {run,busy,error,message}
}
