import { useEffect, useState } from 'react'
import { Brain, Clock3, History, Plus, Settings2, Sparkles, WandSparkles } from 'lucide-react'
import { request } from '../auth'
import { Editor } from './Automations'
import { display, local, locationName, type Device, type Props, type Rule, type Value, type View } from './model'

type Values=Record<string,Value>
type Hints=Record<string,{value:Value;evidence:{value:Value;stamp:number}[]}>
type Learning={
  fields:string[]
  suggestions:Partial<Record<string,Hints>>
  scenes:{key:string;dates:string[];regular:boolean;draft:Rule}[]
  hidden:{key:string;label:string;untilDay:string}[]
}
type Insight={text:string;basis:string[];source:'local-model'|'fallback'}
type Tip=View['keeper']['advice'][number]
type Navigate={go:(name:'日志'|'自动化')=>void}
const label=(v:View,d:Device)=>locationName(v,d.room)+' · '+d.name
const format=(v:View,values:Values)=>Object.entries(values).map(([key,x])=>
  key==='power'?(x?'开启电源':'关闭电源'):v.caps[key].name+' '+display(v.caps[key],x)).join(' · ')

function EditPreference({v,d,keys,hints,close,save}:{
  v:View;d:Device;keys:string[];hints?:Hints;close:()=>void;save:(values:Values)=>Promise<boolean>
}){
  const stored=v.keeper.presets[d.id]
  const [values,set]=useState<Record<string,Value>>(()=>Object.fromEntries(keys.map(k=>
    [k,stored?.[k]??hints?.[k]?.value??d.values[k]??v.caps[k].default])))
  const [picked,pick]=useState(()=>stored?Object.keys(stored):hints?Object.keys(hints):[keys[0]])
  const [busy,lock]=useState(false)
  const [error,fail]=useState('')
  async function submit(){
    const patch=Object.fromEntries(picked.map(k=>[k,values[k]]))
    lock(true)
    try{
      if(await save(patch))close()
      else fail('未能保存，请检查取值和权限。')
    }finally{lock(false)}
  }
  return <form className="habit-edit" onSubmit={e=>{e.preventDefault();void submit()}}>
    <b>{label(v,d)}</b>
    <small>勾选要记住的项目。保存只更新你的偏好，设备保持当前状态。</small>
    {keys.map(k=>{
      const cap=v.caps[k], enabled=picked.includes(k)
      const update=(x:Value)=>set({...values,[k]:x})
      return <div key={k} className="habit-field">
        <label><input type="checkbox" checked={enabled} onChange={e=>pick(e.target.checked?[...picked,k]:picked.filter(x=>x!==k))}/>{cap.name}</label>
        {cap.options?<select disabled={!enabled} aria-label={'偏好'+cap.name} value={String(values[k])} onChange={e=>update(e.target.value)}>
          {cap.options.map(x=><option key={x}>{x}</option>)}
        </select>:<input type="number" required disabled={!enabled} min={cap.min} max={cap.max} step={1}
          aria-label={'偏好'+cap.name} value={String(values[k])} onChange={e=>update(e.target.value===''?'':Number(e.target.value))}/>}
        <small>{cap.unit}</small>
      </div>
    })}
    {error&&<small role="alert">{error}</small>}
    <div className="suggestions">
      <button className="accent" disabled={busy||!picked.length}>保存偏好</button>
      <button className="soft" type="button" disabled={busy} onClick={close}>取消</button>
    </div>
  </form>
}

function Preferences({v,post,data}:Props & {data:Learning}){
  const [editing,edit]=useState('')
  const [adding,add]=useState(false)
  const [removing,remove]=useState('')
  const options=v.devices.filter(d=>d.level===2&&d.keys.some(k=>data.fields.includes(k)))
  const saved=v.keeper.presets
  const known=options.filter(d=>saved[d.id]||data.suggestions[d.id])
  const others=options.filter(d=>!known.includes(d))
  const device=options.find(d=>d.id===editing)
  const close=()=>{edit('');add(false)}
  return <section className="paper stack" aria-label="我的设备偏好">
    <div className="row"><h2><Settings2 size={20}/>我的设备偏好</h2>
      {!!others.length&&!device&&<button className="soft" onClick={()=>add(!adding)}>{adding?'收起':<><Plus size={16}/>添加偏好</>}</button>}
    </div>
    <small>仅自己可见。保存后可以对管家说「把{(known[0]??others[0])?.name??'客厅主灯'}调成我喜欢的样子」。</small>
    {device?<EditPreference key={device.id} v={v} d={device} hints={data.suggestions[device.id]}
      keys={data.fields.filter(k=>device.keys.includes(k))} close={close}
      save={values=>post('housekeeper/preference',{device:device.id,values})}/>:<>
      {adding&&<div className="suggestions">{others.map(d=>
        <button className="soft" key={d.id} onClick={()=>edit(d.id)}>{label(v,d)}</button>)}</div>}
      {!known.length&&!adding&&<small>{others.length?'还没有保存偏好。可以手动添加，或等待管家从你的操作中学习。':'暂无支持偏好的可控设备。'}</small>}
      {known.map(d=>{
        const preset=saved[d.id], hints=data.suggestions[d.id]
        return <div className="memory-item" key={d.id}>
          <div className="row">
            <div><b>{label(v,d)}</b>
              {preset&&<small>{format(v,preset)}</small>}
              {!preset&&hints&&<small>建议值 · {format(v,Object.fromEntries(Object.entries(hints).map(([k,s])=>[k,s.value])))}</small>}
            </div>
            <div className="suggestions">
              <button className="soft" onClick={()=>edit(d.id)}>{preset?'编辑':'查看并保存'}</button>
              {preset&&(removing===d.id?<>
                <button className="danger" onClick={async()=>{if(await post('housekeeper/preference',{device:d.id}))remove('')}}>确认删除偏好</button>
                <button className="soft" onClick={()=>remove('')}>取消</button>
              </>:<button className="soft" onClick={()=>remove(d.id)}>删除</button>)}
            </div>
          </div>
          {hints&&<details><summary>查看最近三次操作与建议值</summary>
            {Object.entries(hints).map(([k,s])=><div key={k}><b>{format(v,{[k]:s.value})}</b>
              {s.evidence.map((e,i)=><small key={i}>{local(v,e.stamp)} · {display(v.caps[k],e.value)}</small>)}
            </div>)}</details>}
        </div>
      })}
    </>}
  </section>
}

export function KeeperTools({v,post,connected,go,adopt}:Props & Navigate & {connected:boolean;adopt:(tip:Tip)=>void}){
  const [data,setData]=useState<Learning>()
  const [error,fail]=useState('')
  const [refresh,reload]=useState(0)
  const [draft,edit]=useState<Rule>()
  const [saved,setSaved]=useState('')
  const [clearing,clear]=useState(false)
  const [insight,explain]=useState<{revision:string;value:Insight}>()
  const [thinking,think]=useState(false)
  const {advice=[],presets={},learning=true}=v.keeper
  const path='homes/'+v.houseId+'/housekeeper/'
  const revision=JSON.stringify([v.uid,v.role,learning,v.devices.map(d=>[d.id,d.level,d.name]),v.logs.slice(0,8).map(e=>[e.id,e.result]),v.rules.map(r=>r.rule),local(v,v.clock.stamp).slice(0,10),refresh])
  const analysisKey=revision+JSON.stringify(advice)
  useEffect(()=>{
    let active=true
    fail('')
    request<Learning>(path+'learning')
      .then(d=>{if(active)setData(d)})
      .catch(e=>{if(active){fail(e.message);setData(undefined)}})
    return ()=>{active=false}
  },[path,revision])
  async function change(url:string,body:object,note=''){
    if(await post('housekeeper/'+url,body)){
      setSaved(note)
      reload(n=>n+1)
    }
  }
  async function analyze(){
    think(true);fail('')
    try{explain({revision:analysisKey,value:await request<Insight>(path+'insight','GET',undefined,55000)})}
    catch(e){fail(e instanceof Error?e.message:'分析未完成，请稍后再试。')}
    finally{think(false)}
  }
  function dismiss(key:string){
    return <>{['明天再看','忽略'].map(action=><button className="soft" key={action}
      onClick={()=>change('choices',{key,action})}>{action}</button>)}</>
  }
  if(draft&&v.role!=='member')return <Editor v={v} draft={{rule:draft}} close={()=>edit(undefined)} post={async(path,body)=>{
    const ok=await post(path,body)
    if(ok){setSaved('已保存到自动化，尚未执行');reload(n=>n+1)}
    return ok
  }}/>
  const summary=insight?.revision===analysisKey?insight.value:undefined
  const routines=learning?data?.scenes??[]:[]
  const suggestions=learning?Object.keys(data?.suggestions??{}).length:0
  return <>
    <section className="paper stack brief" aria-label="管家的发现">
      <div className="row"><h2><Sparkles size={21}/>管家的发现</h2>
        {!!(advice.length+routines.length+suggestions)&&<button className="soft" onClick={analyze} disabled={thinking||!connected}>
          {thinking?'正在分析…':'请管家分析'}</button>}
      </div>
      <div className="habit-counts">
        <span><b>{Object.keys(presets).length}</b>已保存偏好</span>
        <span><b>{routines.length}</b>生活习惯</span>
        <span><b>{advice.length}</b>当前建议</span>
      </div>
      {summary&&<div><p>{summary.text}</p>{summary.basis.length?<details open><summary>本地 AI 推荐 · 查看依据</summary>
        {summary.basis.map((s,i)=><small key={i}>{s}</small>)}</details>:<small>依据家庭记录生成</small>}</div>}
      {error&&<button role="alert" onClick={()=>reload(n=>n+1)}>{error} · 重新读取</button>}
      {saved&&<p role="status">{saved}</p>}
      {!advice.length&&<small>{v.keeper.guard.phase==='守护异常'?'守护状态需要核实，暂不建议调整家中设备。':'暂无需要调整的设备。管家会根据温度、照度和离家状态给出建议。'}</small>}
      {advice.map(a=><div className="memory-item" key={a.key}>
        <b>{a.title}</b><small>{a.why}</small>
          {a.values&&Object.keys(a.values).some(k=>k!=='power')&&<p>{format(v,a.values)}</p>}
        <div className="suggestions">
          {a.values&&<button className="accent" disabled={!connected} onClick={()=>adopt(a)}>采纳并预览</button>}
          {dismiss(a.key)}
        </div>
      </div>)}
    </section>
    <section className="paper stack" aria-label="我的生活习惯">
      <div className="row"><h2><WandSparkles size={20}/>我的生活习惯</h2>
        {v.role!=='member'&&<button className="soft" onClick={()=>go('自动化')}>管理自动化</button>}
      </div>
      <small>{!learning?'已暂停学习。重新开启后，暂停期间的操作不会计入。':!data?'正在读取个人记录…':
        '管家会从近 90 天的操作中找出重复至少 3 天的习惯，包括相近时段的单次操作和 5 分钟内完成的设备组合。'}</small>
      {routines.map(s=><div className="memory-item" key={s.key}>
        <div className="row"><b>{s.draft.name}</b><small>{s.regular?s.draft.at+' 左右 · ':''}已重复 {s.dates.length} 天</small></div>
        {s.draft.actions.map(a=>{
          const device=v.devices.find(d=>d.id===a.device)
          return device&&<small key={a.device}>{label(v,device)} · {format(v,a.values)}</small>
        })}
        <details><summary>查看重复日期</summary>{s.dates.join('、')}</details>
        <div className="suggestions">
          {v.role!=='member'&&<>
            <button className="accent" onClick={()=>edit(s.draft)}>编辑为场景</button>
            <button className="soft" onClick={()=>edit({...s.draft,kind:'time'})}>设为定时计划</button>
          </>}
          {dismiss(s.key)}
        </div>
      </div>)}
    </section>
    {data&&<Preferences v={v} post={post} data={learning?data:{...data,suggestions:{}}}/>}
    <section className="paper stack" aria-label="管家记忆管理">
      <h2><Brain size={20}/>管家记忆管理</h2>
      <div className="row">
        <div><b>习惯学习</b><small>只统计你在这个家庭中成功完成的手动操作。</small></div>
        <button className="soft" role="switch" aria-checked={learning} aria-label="习惯学习"
          onClick={()=>change('memory',{action:learning?'暂停':'开启'})}>{learning?'已开启':'已暂停'}</button>
      </div>
      <details><summary>已忽略和稍后查看的建议（{data?.hidden.length??0}）</summary>
        {data?.hidden.map(h=><div className="row memory-item" key={h.key}>
          <span>{h.label}<small>{h.untilDay==='9999-12-31'?'已忽略':h.untilDay+' 恢复'}</small></span>
          <button className="soft" onClick={()=>change('choices',{key:h.key,action:'恢复'})}>恢复建议</button>
        </div>)}
      </details>
      <div className="row">
        <small>清除后将从新操作开始学习，保留家庭日志和手动保存的偏好。</small>
        {clearing?<div className="suggestions">
          <button className="danger" onClick={()=>{clear(false);void change('memory',{action:'清除记录'},'已清除个人学习记录。')}}>确认清除记录</button>
          <button className="soft" onClick={()=>clear(false)}>取消</button>
        </div>:<button className="danger" onClick={()=>clear(true)}>清除学习记录</button>}
      </div>
    </section>
  </>
}

export function Activity({v,post,go}:Props & Navigate){
  const {plans,seen}=v.keeper
  const now=v.clock.stamp
  const recent=v.logs.filter(e=>e.stamp<=now+1&&(seen?e.id>seen:e.stamp>=now-86400))
  const grouped=new Map<string,typeof recent>()
  for(const e of recent){
    const key=JSON.stringify([e.device,e.actor,e.result,e.action])
    const rows=grouped.get(key)??[]
    rows.push(e)
    grouped.set(key,rows)
  }
  return <>
    <section className="paper stack" aria-label="家庭动态">
      <div className="row"><h2><History size={20}/>家庭动态 · {recent.length} 条未读</h2>
        <button className="soft" onClick={()=>go('日志')}>查看日志</button>
      </div>
      <small>{seen?'自上次标记已读以来':'首次查看近 24 小时'} · 最近 200 条可见记录中合并同类操作，已读不影响守护提醒。</small>
      <div className="keeper-feed">{Array.from(grouped,([key,rows])=>{
        const e=rows[0]
        return <details key={key}>
          <summary>{e.name} · {e.action} · {e.result}{rows.length>1?' × '+rows.length:''}</summary>
          {rows.map(r=><small key={r.id}>{local(v,r.stamp)} · {r.actor}</small>)}
        </details>
      })}</div>
      {recent.length>0&&<button className="soft" onClick={()=>post('housekeeper/read',{through:recent[0].id})}>标记动态已读</button>}
    </section>
    <section className="paper stack" aria-label="近期计划">
      <div className="row"><h2><Clock3 size={20}/>近期计划</h2>
        <button className="soft" onClick={()=>go('自动化')}>查看自动化</button>
      </div>
      {!plans.length&&<small>没有可见的待执行计划。</small>}
      {plans.slice(0,5).map(p=><div className="row" key={p.id}>
        <b>{p.name}</b><small>{local(v,p.stamp)}{p.skip?' · 本次跳过':v.keeper.watch&&!v.keeper.allowed.includes(p.id)?' · 巡检中暂停':''}</small>
      </div>)}
      {v.reports.length>0&&<details>
        <summary>最近的场景与自动化回执</summary>
        <ul>{v.reports.slice(0,5).map(r=><li key={r.id}>{r.name} · {r.summary} · {r.result}<small>{local(v,r.stamp)}</small></li>)}</ul>
      </details>}
    </section>
  </>
}
