import {useEffect,useState} from 'react'
import {request} from '../auth'
import {local,type View,type Entry,type Report} from './model'

type Props={v:View;show:(panel:string)=>void}
type Page={events:Entry[];reports:Report[];more:boolean}
function EntryRow({v,e,show}:{e:Entry}&Props){
  const found=v.devices.some(d=>d.id===e.device)
  return <button className="row logRow" disabled={!found} onClick={()=>show('详情/'+e.device)}>
    <div className="grow"><b>{e.name} · {e.action}</b><small>{e.actor||'网关'} · {local(v,e.stamp).slice(11)}{!found?' · 已移出':''}</small></div>
    <span className={e.result==='成功'?'text-green-800':'text-amber-800'}>{e.result}</span>
  </button>
}

function Run({v,r,show}:Props&{r:Report}){
  return <details className="run">
    <summary><b>{r.name}</b>　{r.summary} · {r.result}<small>{local(v,r.stamp).slice(11)} · {r.actor} · 第 {r.id} 次记录</small></summary>
    <div className="stack py-4">
      {r.checks.map((t,i)=><p key={i}>{t}</p>)}
      {r.issues.map((t,i)=><p key={i}>{t}</p>)}
      {r.events.map(e=><EntryRow key={e.id} e={e} v={v} show={show}/>)}
    </div>
  </details>
}

export function Logs({v,show}:Props){
  const [day,open]=useState('')
  const [offset,move]=useState(0)
  const [page,set]=useState<Page>()
  const [error,fail]=useState('')
  const today=local(v,v.clock.stamp).slice(0,10)
  const yesterday=new Date(Date.parse(today)-86400000).toISOString().slice(0,10)
  const date=(e:{stamp:number})=>local(v,e.stamp).slice(0,10)
  const days=[...new Set([...v.reports,...v.logs].map(date))].sort().reverse()
  function select(d:string){open(d);move(0)}
  useEffect(()=>{
    set(undefined);fail('')
    if(!day)return
    let active=true
    const load=()=>request<Page>('homes/'+v.houseId+'/journal?day='+day+'&offset='+offset)
      .then(p=>{if(active){set(p);fail('')}}).catch(e=>{if(active)fail(e.message)})
    load()
    const timer=setInterval(load,3000)
    return ()=>{active=false;clearInterval(timer)}
  },[day,offset,v.houseId,JSON.stringify(v.devices.map(d=>d.id))])
  return <div className="stack mt-6">
    <div className="row">
      {day?<button className="soft" onClick={()=>select('')}>返回摘要</button>:<small>近期运行与异常 · 家庭时间</small>}
      <label>查看某一天<input type="date" value={day} onChange={e=>select(e.target.value)}/></label>
    </div>
    {error&&<p role="alert">{error}</p>}
    {day?page&&<section className="paper stack">
      <h2>{day} · 全部记录</h2>
      {page.reports.map(r=><Run key={r.id} v={v} show={show} r={r}/>)}
      {page.events.map(e=><EntryRow key={e.id} e={e} v={v} show={show}/>)}
      {!page.events.length&&!page.reports.length&&<small>这天没有可见的记录</small>}
      <div className="row"><button className="soft" disabled={!offset} onClick={()=>move(offset-40)}>上一页</button>
        {offset/40+1}<button className="soft" disabled={!page.more} onClick={()=>move(offset+40)}>下一页</button></div>
    </section>:days.length?days.map(d=>{
      const runs=v.reports.filter(r=>date(r)===d)
      const items=v.logs.filter(e=>date(e)===d)
      const errors=items.filter(e=>!e.run&&e.result!=='成功')
      return <section className="paper" key={d}>
        <div className="row mb-3"><h2>{d===today?'今天':d===yesterday?'昨天':d}</h2><button className="soft" onClick={()=>select(d)}>当天详情</button></div>
        {runs.slice(0,5).map(r=><Run key={r.id} v={v} show={show} r={r}/>)}
        {runs.length>5&&<small>其余运行报告请查看当天详情</small>}
        {(errors.length?errors.slice(0,3):!runs.length?items.slice(0,1):[]).map(e=><EntryRow key={e.id} e={e} v={v} show={show}/>)}
      </section>
    }):<p className="hint">暂无可见记录</p>}
  </div>
}
