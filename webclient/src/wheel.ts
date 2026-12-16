// The same one-turn-per-wheel-gesture contract as the QMTool document viewer.
export function wheelPager(){
  let last=-Infinity, direction=0, turned=false
  return (e:WheelEvent, page:number, count:number, busy:boolean, go:(n:number,up:boolean)=>void)=>{
    if (!e.cancelable || e.defaultPrevented || !e.deltaY || e.shiftKey || e.ctrlKey || e.metaKey || e.altKey ||
        e.buttons || Math.abs(e.deltaX)>=Math.abs(e.deltaY)) return
    const view=e.currentTarget as HTMLElement
    const delta=Math.sign(e.deltaY)
    if(e.timeStamp-last>=180 || delta!==direction) turned=false
    direction=delta
    last=e.timeStamp
    const rest=delta>0 ? view.scrollHeight-view.clientHeight-view.scrollTop : view.scrollTop
    if (busy || rest>1 || page+delta<0 || page+delta>=count) return
    e.preventDefault()
    if(turned) return
    turned=true
    go(page+delta,delta<0)
  }
}
