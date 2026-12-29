import {useEffect,useState} from 'react'
import {request} from '../auth'
import {local,type View,type Entry,type Report} from './model'

type Props={v:View;show:(panel:string)=>void}
type Page={events:Entry[];reports:Report[];more:boolean}
function RecordLine({v,item}:{v:View;item:Entry|Report}){
  const report='summary' in item
  const description=report?item.summary:item.action
  const actor=item.actor||'网关'
  const removed=!report&&!v.devices.some(d=>d.id===item.device)
  return <>
    <time>{local(v,item.stamp).slice(11)}</time>
    <b title={item.name}>{item.name}</b>
    <span title={description+' · '+actor}>{description} · {removed?'已移出':actor}</span>
    <span className="journalResult" data-result={item.result}>{item.result}</span>
  </>
}

function EntryRow({v,e,show}:{e:Entry}&Props){
  const found=v.devices.some(d=>d.id===e.device)
  return <button className="logRow" disabled={!found} onClick={()=>show('详情/'+e.device)}>
    <RecordLine item={e} v={v}/>
  </button>
}

function Timeline({v,show,events,reports}:Props&Pick<Page,'events'|'reports'>){
  const records=[...reports,...events].sort((a,b)=>b.stamp-a.stamp||
    Number('summary' in b)-Number('summary' in a)||b.id-a.id)
  return <div className="timeline">{records.map(item=>'summary' in item?
    <Run key={'r'+item.id} v={v} show={show} r={item}/>:
    <EntryRow key={'e'+item.id} v={v} show={show} e={item}/>)}</div>
}

function Run({v,r,show}:Props&{r:Report}){
  return <details className="journalReport">
    <summary className="logRow"><RecordLine item={r} v={v}/></summary>
    <div className="stack py-4">
      {r.checks.map((t,i)=><p key={i}>{t}</p>)}
      {r.issues.map((t,i)=><p key={i}>{t}</p>)}
      {[...r.events].sort((a,b)=>b.stamp-a.stamp||b.id-a.id).map(e=><EntryRow key={e.id} e={e} v={v} show={show}/>)}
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
      {day?<button className="soft" onClick={()=>select('')}>返回摘要</button>:<small>按家庭时间显示</small>}
      <label>查看某一天<input type="date" value={day} onChange={e=>select(e.target.value)}/></label>
    </div>
    {error&&<p role="alert">{error}</p>}
    {day?page&&<section className="paper stack">
      <h2>{day} · 全部记录</h2>
      <Timeline v={v} show={show} events={page.events} reports={page.reports}/>
      {!page.events.length&&!page.reports.length&&<small>这天没有可见的记录</small>}
      <div className="row"><button className="soft" disabled={!offset} onClick={()=>move(offset-40)}>上一页</button>
        {offset/40+1}<button className="soft" disabled={!page.more} onClick={()=>move(offset+40)}>下一页</button></div>
    </section>:days.length?days.map(d=>{
      const runs=v.reports.filter(r=>date(r)===d)
      const items=v.logs.filter(e=>date(e)===d)
      const errors=items.filter(e=>!e.run&&e.result!=='成功')
      return <section className="paper" key={d}>
        <div className="row mb-3"><h2>{d===today?'今天':d===yesterday?'昨天':d}</h2><button className="soft" onClick={()=>select(d)}>当天详情</button></div>
        <Timeline v={v} show={show} reports={runs.slice(0,5)}
          events={errors.length?errors.slice(0,3):!runs.length?items.slice(0,1):[]}/>
        {runs.length>5&&<small>其余运行报告请查看当天详情</small>}
      </section>
    }):<p className="hint">暂无可见记录</p>}
  </div>
}
