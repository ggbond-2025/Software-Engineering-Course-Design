import { Editor } from './Automations'
import { ChatModel } from './ChatModel'
import { useCallback, useEffect, useState } from 'react'
import { ArrowUp, ChevronRight, CircleAlert, DoorOpen, House, Lightbulb, LockKeyhole, RefreshCw, ShieldCheck, Sparkles, Thermometer, Wifi } from 'lucide-react'
import { request } from '../auth'
import { local, locationName, type DepartureGroup, type Rule, type View, type Props } from './model'
import { Activity, KeeperTools } from './KeeperTools'
import { Care, CareGuide, Effects, type Tip, type Tracking } from './Care'

type DeviceLink = {id:string; status?:string; level?:'紧急'|'一般'}
type ReplyRow = { title:string; detail:string; status:string; device:string|null; attention:boolean }
type SceneOption={key:string;name?:string;label:string;detail:string}
type NextStep={label:string;question:string;focus?:string;key?:string}
type Reply = { scheduleDraft?:Rule; provider?:string; answer:string; mode:'local-model'|'fallback'; evidence:string[]; devices:DeviceLink[]; rows:ReplyRow[]; stamp:number; followUps?:NextStep[]; ticket?:string; choices?:string[]; choiceLabels?:Record<string,string>; together?:string; alternative?:string; intent?:string; focusId?:string; confirmLabel?:string; selected?:string[]; needsRoom?:boolean; sceneOptions?:SceneOption[]; sceneMenu?:string; sleepOptions?:SceneOption[] }
type Receipt = {run:number|null; events:number[]}
type Outcome = {kind:'sent';receipt:Receipt} | {kind:'cancelled'} | {kind:'error';message:string}
type SnapshotReply = Reply & { checks:string; guard:string; outcome?:Outcome; discovery?:string; sceneOrigin?:string; adviceKey?:string; need?:string; relatedRules?:string[]; roomOptions?:string[]; roomWord?:string; addLampRoom?:string }

function ordinalIndex(text:string){
  const m=text.match(/^第?([一二三四五六七八九]|[1-9]\d?)(?:个|台|盏|项)?$/)
  return m?(Number(m[1])||'一二三四五六七八九'.indexOf(m[1])+1)-1:undefined
}

function matchSceneOption(options:SceneOption[],text:string){
  const term=text.replace(/^(?:那就|那|我想|我要|帮我|请|就|选|直接)+/,'').replace(/(?:吧|呀|就好|就行了?)$/,'')
  const index=ordinalIndex(term)
  if(index!==undefined)return options[index]
  const exact=options.filter(o=>o.label.replace(/[「」]/g,'')===term.replace(/[「」]/g,''))
  if(exact.length===1)return exact[0]
  if(/^(?:我)?(?:自己|单独|手动|逐个|分别|只)?(?:来|选|选择|调整|操作|调节|控制|调|选一下)?设备$|^(?:我自己选|自己选|单独调|手动)$/.test(term)){
    return options.find(o=>o.key==='devices')
  }
  const name=term.replace(/^(?:执行|运行|用|启用|启动|开启)/,'').replace(/[「」“”]/g,'')
  const matches=options.filter(o=>o.name&&([o.name,o.name+'场景',o.name+'模式'].includes(name)||/^(?:已有的?)?(?:自动化|场景|自动化场景)$/.test(name)))
  return matches.length===1?matches[0]:undefined
}
function guardKey(v:View){
  const desk=v.keeper
  return JSON.stringify([desk?.guard,desk?.alerts,desk?.reminders,desk?.watch,v.gateway?.online])
}
type Panel = {v:View; show:(panel:string)=>void}
const suggestions = ['哪些灯开着？', '门锁好了吗？', '哪些设备离线？', '最近有哪些操作？', '有哪些定时计划？', '有守护提醒吗？']
const icons = {lights:Lightbulb,locks:LockKeyhole,openings:DoorOpen,offline:Wifi}

function DeviceLinks({v,show,items}:{items:DeviceLink[]} & Panel) {
  const devices = new Map(v.devices.map(d=>[d.id,d]))
  if (!items.length) return null
  return <div className="keeper-links">{items.map(item=>{
    const d=devices.get(item.id)
    return d&&<button className="choice" key={d.id} onClick={()=>show('详情/'+d.id)}>
      <span>{locationName(v,d.room)} · {d.name}{item.status&&<small className={item.level==='紧急'?'urgent':''}>{item.level&&item.level+' · '}{item.status}</small>}</span><ChevronRight size={15}/>
    </button>
  })}</div>
}

// undefined means no visible sensor. A visible sensor with no reliable sample
// needs verification instead of falling back to the member's last declaration.
function occupancy(v:View){
  const sensor=v.devices.find(d=>d.kind==='people')
  if(!sensor)return undefined
  return !sensor.issue&&typeof sensor.values.people==='number'?sensor.values.people:null
}

function householdStatus(v:View,connected:boolean){
  const {guard,watch,presence}=v.keeper
  const people=occupancy(v)
  const markedHome=presence.some(p=>p.state==='在家')
  const allAway=presence.length>0&&presence.every(p=>p.state==='离家')
  const away=!!watch||guard.phase==='守护中'
  if(!connected)return '同步中'
  if(guard.phase==='守护异常'||guard.phase==='等待恢复'||people===null
    ||(people===0&&markedHome)||(away&&people!==undefined&&people>0))return '状态待核实'
  if(away)return '离家巡检'
  if(guard.phase==='离家确认中')return '离家确认'
  if(people!==undefined)return people>0?'在家概览':'无人状态'
  if(markedHome)return '在家概览'
  if(allAway)return '离家确认'
  return '家庭概览'
}
type HouseholdStatus=ReturnType<typeof householdStatus>

function HomeConditions({v}:{v:View}){
  const readings=v.rooms.flatMap(room=>{
    const sensors=v.environment[room.id]
    const air=sensors?.air?.value,humidity=sensors?.humidity?.value
    if(air==null&&humidity==null)return []
    return [{room,values:[air!=null&&air+'℃',humidity!=null&&'湿度 '+humidity+'%'].filter(Boolean).join(' · ')}]
  })
  if(!readings.length)return null
  return <div className="room-readings">{readings.map(({room,values})=>
    <div key={room.id}><Thermometer size={16}/><span>{room.name}</span><b>{values}</b></div>
  )}</div>
}

function HouseholdPanel({v,show,status}:Panel & {status:HouseholdStatus}) {
  const [preparing,prepare]=useState(false)
  const [selected,select]=useState<DepartureGroup['key']>()
  const atHome=status==='在家概览'
  const neutral=status==='家庭概览'
  const inspecting=status==='离家巡检'
  const title=preparing?'出门前检查':status
  const StatusIcon=preparing?DoorOpen:inspecting?ShieldCheck:status==='状态待核实'?CircleAlert:House
  const count=occupancy(v)
  const {guard,retained}=v.keeper
  const quiet=!preparing&&!inspecting
  const groups=v.departure
  const active=groups.find(g=>g.key===selected&&g.items.length)
  function attention(group:DepartureGroup,item:DepartureGroup['items'][number]){
    if(group.key==='lights'&&item.status==='亮着'&&(quiet||inspecting&&retained.includes(item.id)))return false
    return item.attention
  }
  const items=active?.items??groups.flatMap(g=>g.items.filter(i=>attention(g,i)))
  const statuses=new Map<string,string[]>()
  for(const item of items){
    const list=statuses.get(item.id)??[]
    if(!list.some(s=>s.includes(item.status)))list.push(item.status)
    statuses.set(item.id,list)
  }
  const links=Array.from(statuses,([id,values])=>({id,status:values.join(' · ')}))
  return <section className="paper stack household-panel" aria-label={title}>
    <div className="row">
      <h2 aria-live="polite"><StatusIcon size={21}/>{title}</h2>
      {(atHome||neutral)&&<button className="soft" aria-pressed={preparing}
        onClick={()=>{select(undefined);prepare(!preparing)}}>{preparing?'返回'+status:'准备出门'}</button>}
    </div>
    {status==='同步中'?<p role="status">正在连接家庭服务，暂时无法确认设备状态。</p>:<>
      {preparing?<small>仅检查当前账号可见的设备，不会更改成员状态或开启巡检。</small>:<>
        <small>{typeof count==='number'?'全屋探测到 '+count+' 人 · ':atHome?'有成员标记在家 · ':''}
          {v.home?.mode}模式 · 仅显示可见设备</small>
        {status==='状态待核实'&&<p className="guard-status" data-phase="守护异常">
          {guard.phase==='守护异常'||guard.phase==='等待恢复'?guard.detail:'请核对成员状态与人数探测器读数。'}
        </p>}
        {status==='离家确认'&&<p>{guard.phase==='离家确认中'?guard.detail:'成员均已标记离家，等待确认家中无人。'}</p>}
        {status==='无人状态'&&<p>当前未检测到有人，尚未开启巡检。</p>}
        {inspecting&&<small>正在检查门锁、门窗和运行中的设备。{retained.length>0&&'本次保留的设备不再提醒。'}</small>}
        {(atHome||neutral)&&<HomeConditions v={v}/>}
      </>}
      <div className="check-grid">{groups.map(g=>{
        const Icon=icons[g.key]
        return <button key={g.key} className={'choice'+(g.items.some(i=>attention(g,i))?' attention':'')}
          disabled={!g.items.length} aria-pressed={active===g} onClick={()=>select(active===g?undefined:g.key)}>
          <small><Icon size={16}/>{g.title}</small><span>{g.summary}</span>
        </button>
      })}</div>
      {links.length>0&&<div className="check-list">
        <DeviceLinks v={v} show={show} items={links}/>
      </div>}
    </>}
  </section>
}

type Selection={selected?:string[];toggleDevice?:(id:string)=>void;busy?:boolean}
function ResultRows({rows,v,show,expand=false,selected,toggleDevice,busy}:{rows:ReplyRow[];expand?:boolean} & Panel & Selection) {
  const visible=new Set(v.devices.map(d=>d.id))
  function render(item:ReplyRow,i:number) {
    const {device,title,detail,status,attention}=item
    const target=v.devices.find(d=>d.id===device)
    const duplicate=target&&v.devices.some(d=>d.id!==device&&d.room===target.room&&d.name===target.name)
    const content=<>
      <span className="reply-label">{title}{duplicate&&' · 编号 '+device?.slice(-6)}{detail&&<small>{detail}</small>}</span>
      <span className={'reply-status'+(attention?' caution':'')}>{attention&&<CircleAlert size={14}/>}{status}</span>
    </>
    if(device&&selected&&toggleDevice)return <label className="reply-item" key={device}>
      <input type="checkbox" disabled={busy} checked={selected.includes(device)} onChange={()=>toggleDevice(device)}/>{content}
    </label>
    return device&&visible.has(device)
      ?<button className="reply-item" key={i} onClick={()=>show('详情/'+device)}>{content}<ChevronRight size={16}/></button>
      :<div className="reply-item" key={i}>{content}</div>
  }
  return <div className="reply-list">
    {(expand?rows:rows.slice(0,5)).map(render)}
    {!expand&&rows.length>5&&<details><summary>其余 {rows.length-5} 项</summary>{rows.slice(5).map(render)}</details>}
  </div>
}

function CommandResult({reply,v,show,history,toggleDevice,busy}:{reply:SnapshotReply;history:boolean} & Panel & Selection){
  const outcome=reply.outcome
  if(!outcome)return <div className={history?'keeper-result':'keeper-result command-preview'}>
    <p className="reply">{history?'未确认，未下发。':reply.answer.split('\n')[0]}</p>
    {!history&&reply.answer.split('\n').slice(1).map(note=><small key={note}>{note}</small>)}
    {reply.selected&&!history&&<small>勾选要执行的设备，也可以说「只选{reply.rows[0].title}」。</small>}
    <ResultRows rows={reply.rows} v={v} show={show} expand={!history} selected={reply.selected} toggleDevice={toggleDevice} busy={busy}/>
    {reply.intent&&<small>{reply.provider||'本地 AI'} 识别 · 已核对当前设备和权限</small>}
  </div>
  if(outcome.kind==='cancelled')return <p role="status">已取消，未下发指令。</p>
  if(outcome.kind==='error')return <p role="alert">{outcome.message}</p>
  const {events,run}=outcome.receipt
  const report=v.reports.find(r=>r.id===run)
  const receipts=run===null?v.logs.filter(e=>events.includes(e.id)):report?.events??[]
  const skipped=report?.summary.includes('跳过')
  const rows=reply.rows.map(row=>{
    const entry=receipts.find(e=>e.device===row.device)
    const status=skipped?'已跳过':row.device?entry?.result:report?.result
    return {...row,detail:row.status,status:status??'等待回执',attention:!!status&&!['成功','完成','处理中','移动中','等待延时'].includes(status)}
  })
  const failed=rows.filter(row=>row.attention).length
  const moving=rows.some(row=>row.status==='移动中')
  const delayed=rows.some(row=>row.status==='等待延时')
  const waiting=rows.some(row=>row.device&&['等待回执','处理中'].includes(row.status))
  const message=skipped?'场景条件未满足，已跳过。':waiting?'指令已发送，正在等待回执。':
    moving||delayed?(v.clock.speed===0?'模拟时间暂停，恢复走时后继续。':moving?'窗帘移动中，等待到位。':'等待延时动作执行。'):
    failed?('有 '+failed+' 项未完成，请查看下方结果。'):'已执行成功。'
  return <div className="keeper-result">
    <p className="reply" role="status">{message}</p>
    <ResultRows rows={rows} v={v} show={show}/>
    <small>可在「日志」查看执行记录。</small>
  </div>
}

function Result({reply,v,show,history=false,brief=false,toggleDevice,busy}:{reply:SnapshotReply;history?:boolean;brief?:boolean} & Panel & Selection) {
  if(reply.ticket)return <CommandResult reply={reply} v={v} show={show} history={history} toggleDevice={toggleDevice} busy={busy}/>
  const outdated=reply.checks!==JSON.stringify(v.departure)
  const guardChanged=reply.guard!==guardKey(v)
  const [headline,...notes]=reply.answer.split('\n')
  const stamp=local(v,reply.stamp)
  return <div className="keeper-result">
    {outdated||guardChanged?<small role="status">
      {outdated&&'设备状态已变化。'}{guardChanged&&'守护状态或提醒已变化。'}以下为查询时的记录，请以实时信息为准。
    </small>:null}
    <p className="reply">{headline}</p>
    {notes.map((note,i)=><p className="reply-note" key={i}>{note}</p>)}
    {!brief&&(reply.rows?.length?<ResultRows rows={reply.rows} v={v} show={show}/>:<DeviceLinks v={v} show={show} items={reply.devices}/>)}
    <div className="row reply-foot">
      <small title={stamp}>{reply.mode==='local-model'?(reply.provider||'本地 AI')+' 回复':reply.intent?(reply.provider||'本地 AI')+' 识别':'本机规则'} · 家庭时间 {stamp.slice(5,16)}</small>
      {reply.evidence.length>0&&<details>
        <summary>查看依据（{reply.evidence.length}）</summary>
        <ul>{reply.evidence.map((line,i)=><li key={i}>{line}</li>)}</ul>
        {brief&&<DeviceLinks v={v} show={show} items={reply.devices}/>}
      </details>}
    </div>
  </div>
}

type KeeperProps = Panel & Props & {connected:boolean;go:(name:'日志'|'自动化',rule?:string)=>void;tracking?:Tracking;observe:(value:Tracking)=>void}

function Watch({v,post,connected}:Props & {connected:boolean}){
  const {presence,confirm,watch,retained,allowed,alerts,guard}=v.keeper
  const disputed=guard?.phase==='守护异常'&&guard.disputed
  const rules=v.rules.filter(r=>r.rule&&['time','event','when'].includes(r.rule.kind))
  const revision=Math.max(...presence.map(p=>p.revision))
  const mine=presence.find(p=>p.uid===v.uid)
  const [busy,lock]=useState(false)
  async function mark(state:string){
    lock(true)
    try{await post('housekeeper/presence',{state,revision})}finally{lock(false)}
  }
  return <div className="stack">
    <div className="row">
      <b>{disputed?'请重新确认成员状态':watch?'离家巡检中':'成员状态'}</b>
      <small>{watch?'开始于 '+local(v,watch.started):presence.filter(p=>p.state==='离家').length+' / '+presence.length+' 人已离家'}</small>
    </div>
    <small>{presence.map(p=>(p.uid===v.uid?'我':v.members.find(m=>m.uid===p.uid)?.username)+' · '+p.state).join('　')}</small>
    <div className="suggestions">{['在家','离家','未知'].map(state=>
      <button className="soft" key={state} disabled={!connected||busy||mine?.state===state}
        onClick={()=>mark(state)}>{state==='在家'?'我在家':state==='离家'?'我已离家':'暂不确定'}</button>)}
      {confirm&&<button className="accent" disabled={!connected||busy} onClick={()=>mark('确认无人')}>确认家中无人，开启巡检</button>}
    </div>
    <small>{watch?'任一成员标记在家或暂不确定，即结束手动巡检。':'全员标记离家后，由最后一人确认。'}手动巡检期间跳过普通定时、条件与事件规则，归家不补发。管理员可指定例外。状态有冲突时，依赖人员状态的自动操作暂停。</small>
    {watch&&v.devices.map(d=>{
      const kept=retained.includes(d.id)
      if(d.level!==2||(!kept&&!alerts.some(a=>a.id===d.id&&['离家期间仍在运行','烹饪中，请核实'].includes(a.status))))return null
      return <div key={d.id} className="row">
        <span>{locationName(v,d.room)} · {d.name}{kept?' · 已保留':''}</span>
        <button className="soft" disabled={!connected} onClick={()=>post('housekeeper/keep',
          {device:d.id,event:d.last?.id??0,started:watch.started,keep:!kept})}>{kept?'恢复提醒':'本次保留'}</button>
      </div>
    })}
    {rules.length>0&&<details>
      <summary>离家期间允许的规则（{allowed.length}）</summary>
      <small>编辑规则后需要重新勾选。</small>
      {rules.map(r=><label className="row" key={r.id}>{r.name}
        <input type="checkbox" checked={allowed.includes(r.id)} disabled={!connected}
          onChange={e=>post('housekeeper/exception',{rule:r.id,allow:e.target.checked})}/>
      </label>)}
    </details>}
  </div>
}

const sections=['简报与问答','习惯与偏好','动态与计划'] as const
type Section=typeof sections[number]
type Replan={device:string;question:string}
export function Housekeeper(props:KeeperProps){
  const {v}=props
  const [section,select]=useState<Section>('简报与问答')
  const [handled,setHandled]=useState<string[]>([])
  const [retry,replan]=useState<Replan>()
  const finish=useCallback((key:string)=>setHandled(old=>old.includes(key)?old:[...old,key]),[])
  const day=local(v,v.clock.stamp).slice(0,10)
  useEffect(()=>setHandled([]),[day])
  // Reset private replies on access changes without losing the active tab after saving a rule.
  const scope=JSON.stringify([v.houseId,v.uid,v.role,v.devices.map(d=>[d.id,d.level,d.room,d.name]),v.rules.filter(r=>r.rule).map(r=>r.id)])
  const [draft,setDraft]=useState('')
  return <KeeperPanel draft={draft} setDraft={setDraft} key={scope} {...props} section={section} select={select} handled={handled} finish={finish} retry={retry} replan={replan}/>
}

function KeeperPanel({draft,setDraft,v,show,connected,post,go,tracking,observe,section,select,handled,finish,retry,replan}:KeeperProps & {
  draft:string;setDraft:React.Dispatch<React.SetStateAction<string>>
  retry?:Replan;replan:(value?:Replan)=>void
  section:Section;select:(s:Section)=>void;handled:string[];finish:(key:string)=>void
}) {
  const [history,remember]=useState<{question:string;reply:SnapshotReply}[]>([])
  const path='homes/'+v.houseId+'/housekeeper/'
  const [summary,setSummary]=useState<SnapshotReply>()
  const [answer,setAnswer]=useState<SnapshotReply>()
  const [reviewing,setReviewing]=useState(false)
  const [question,setQuestion]=useState('')
  const [error,setError]=useState('')
  const [summaryError,setSummaryError]=useState('')
  const [asking,setAsking]=useState(false)
  const [sending,setSending]=useState(false)
  const [loading,setLoading]=useState(true)
  const [round,refresh]=useState(0)
  const guardSnapshot=guardKey(v)
  useEffect(()=>{
    if(!connected)return
    let active=true
    setLoading(true)
    setSummaryError('')
    request<Reply>(path+'summary','GET',undefined,55000)
      .then(data=>{if(active)setSummary({...data,checks:JSON.stringify(v.departure),guard:guardSnapshot})})
      .catch(e=>{if(active)setSummaryError(e.message)})
      .finally(()=>{if(active)setLoading(false)})
    return ()=>{active=false}
  },[path,round,connected,guardSnapshot])
  const ticket=answer?.outcome?undefined:answer?.ticket
  useEffect(()=>{
    if(!answer?.discovery||answer.outcome?.kind!=='sent')return
    const {events,run}=answer.outcome.receipt
    const success=run===null?events.length>0&&events.every(id=>v.logs.some(e=>e.id===id&&e.result==='成功'))
      :v.reports.some(r=>r.id===run&&r.result==='完成')
    if(success)finish(answer.discovery)
  },[answer,v.logs,v.reports,finish])
  const alternative=answer?.alternative
  const lampRoom=!answer?.outcome&&v.role!=='member'&&v.rooms.find(r=>r.id===answer?.addLampRoom&&
    !v.devices.some(d=>d.room===r.id&&d.keys.includes('brightness')))
  // Adding hardware resets the private reply panel. Replay only the user's
  // original question once the new authorized device appears in the snapshot.
  useEffect(()=>{
    if(retry&&connected&&!asking&&!sending&&v.devices.some(d=>d.id===retry.device)){
      replan()
      void ask(retry.question)
    }
  },[retry,connected,asking,sending,v.devices,replan])
  async function addLamp(){
    if(!lampRoom||sending||asking)return
    setSending(true)
    try{
      await post('devices',{kind:'lamp',room:lampRoom.id,name:lampRoom.name+'灯',requestId:crypto.randomUUID()},device=>{
        discard()
        replan({device,question})
      })
    }finally{setSending(false)}
  }
  const selected=answer?.selected
  function changeSelection(ids:string[]){
    if(!answer||!ticket||sending)return
    setError('')
    setAnswer({...answer,selected:ids})
  }
  function adopt(tip:Tip|string){
    select('简报与问答')
    if(typeof tip==='string')void ask(tip)
    else void ask(tip.question??'采纳建议 · '+tip.title,undefined,tip.question?undefined:tip.key,tip.key)
    requestAnimationFrame(()=>document.querySelector('.keeper .answer')?.scrollIntoView({block:'center'}))
  }
  function discard(){
    if(ticket)void request(path+'decision','POST',{ticket,confirm:false}).catch(()=>{})
  }
  async function decide(confirm:boolean){
    if(!ticket||sending||!answer)return
    setDraft('');setError('')
    if(!confirm){
      discard()
      setAnswer({...answer,outcome:{kind:'cancelled'}})
      return
    }
    if(!connected){setError('家庭连接中断，请恢复后重新确认。');return}
    if(selected&&!selected.length){setError('请至少勾选一台设备。');return}
    setSending(true)
    try{
      const receipt=await request<Receipt & Partial<Tracking>>(path+'decision','POST',{ticket,confirm:true,selected})
      if(receipt.observations?.length&&receipt.stamp!==undefined)observe({stamp:receipt.stamp,observations:receipt.observations})
      const rows=selected?answer.rows.filter(r=>r.device&&selected.includes(r.device)):answer.rows
      setAnswer({...answer,rows,devices:answer.devices.filter(d=>!selected||selected.includes(d.id)),outcome:{kind:'sent',receipt}})
    }catch(e){
      const message=e instanceof Error?e.message:'未收到确认结果，请先查看日志。'
      setAnswer({...answer,outcome:{kind:'error',message:message+' 请核对日志后再操作。'}})
    }finally{setSending(false)}
  }
  function cancelSchedule(){
    setReviewing(false)
    setDraft('')
    setError('')
    setAnswer(prev=>prev&&{...prev,scheduleDraft:undefined,relatedRules:undefined,answer:'已取消倒计时草稿，未保存计划。'})
  }
  function nextStep(item:NextStep){
    return item.key?ask(item.label,undefined,undefined,undefined,undefined,item):ask(item.question,item.focus)
  }
  async function ask(text:string,deviceId?:string,adviceKey?:string,discovery?:string,sceneOption?:SceneOption,step?:NextStep):Promise<void> {
    let q=text.trim()
    if (!q||asking||sending)return
    const short=q.replace(/\s+/g,'').replace(/[。！!]+$/,'')
    const cancel=/^(取消|算了|不执行|不用了?|暂时不用|先不用|先不了|不要了?|不了)$/.test(short)
    if(answer?.sceneOptions&&!deviceId&&!adviceKey&&!sceneOption&&!discovery){
      if(cancel){
        setDraft('');setError('')
        setAnswer({...answer,sceneOptions:undefined,sceneMenu:undefined,answer:'好的，保持当前状态。'})
        return
      }
      const option=matchSceneOption(answer.sceneOptions,short)
      if(option){
        await ask(question,undefined,undefined,answer.discovery,option)
        return
      }
      if(/^(?:好|好的|可以|执行|确认执行|确认|确定|直接执行|(?:直接)?(?:执行|运行)?(?:场景|自动化)|(?:我)?(?:单独|自己|手动)?(?:选|调整|操作)?设备)$/.test(short)){
        setError('请先选择下方的具体方案。');return
      }
    }
    if(cancel||/^(确认|确认执行|确定|执行|好|好的|好啊|好呀|可以|可以的|行|那就这样|就这样吧|按这个来|执行选中项)$/.test(short)){
      if(answer?.scheduleDraft){
        if(cancel)cancelSchedule()
        else {setDraft('');setReviewing(true)}
      }
      else if(ticket)await decide(!cancel)
      else if(alternative&&answer){
        if(!cancel)await ask(alternative,answer.focusId)
        else {setDraft('');setAnswer({...answer,alternative:undefined,answer:'好的，保持当前状态。'})}
      }
      else if(answer?.followUps?.length&&!answer.outcome){
        if(cancel){
          setDraft('');setAnswer({...answer,followUps:undefined,answer:'好的，保持当前状态。'})
        }else if(answer.followUps.length===1){
          const option=answer.followUps[0]
          await nextStep(option)
        }else setError('有多个建议，请点选要查看的那一项。')
      }
      else setError('当前没有待确认的操作。')
      return
    }
    if(ticket&&selected&&answer&&!deviceId&&!adviceKey){
      const keep=short.match(/^(?:那就|那)?只(?:打开|开启|开|关掉|关闭|关|调|要|选|保留|用)?(.+?)(?:就行了?|就好|吧)?$/)
      const skip=short.match(/^(?:不(?:要|用)|先别|别)(?:打开|开|关闭|关|动|调)?(.+?)(?:了|吧)?$/)
      const term=(keep??skip)?.[1]
      const index=ordinalIndex(term??short.replace(/^选/,''))
      if(keep||skip||index!==undefined||/^(全选|都选|全部选中)$/.test(short)){
        const matching=answer.rows.filter(r=>r.device).filter((r,i)=>index!==undefined?i===index:
          !term||r.title.includes(term)||(v.devices.find(d=>d.id===r.device)?.kind==='exhaustFan'&&['换气扇','排气扇'].includes(term)))
        if(!matching.length||term&&matching.length>1){
          setError('请在下方勾选具体设备，当前选择没有改变。');return
        }
        const ids=matching.map(r=>r.device!)
        changeSelection(skip?selected.filter(id=>!ids.includes(id)):ids)
        setDraft('')
        return
      }
    }
    const choosing=!!answer?.choices?.length
    if(answer?.needsRoom&&!deviceId&&!adviceKey){
      const room=short.replace(/^(?:是|在|就|选)/,'').replace(/(?:吧|啊|呀|就行)$/,'')
      if(v.rooms.some(r=>r.name===room)||['厕所','洗手间','浴室','大厅','全屋','所有房间'].includes(room)){
        q=answer.roomWord?question.replace(answer.roomWord,room):room+'，'+question
      }
    }
    if(!adviceKey&&!deviceId&&answer?.choices?.length){
      const pick=q.replace(/^(?:那就|就|选|只要|那)/,'').replace(/(?:吧|就行|好了|呗)?[。！!]*$/,'')
      const index=ordinalIndex(pick)
      const both=answer.choices.length===2&&/^(?:这?两盏|两个)(?:都|一起)?(?:要|调)?$/.test(pick)
      if(index!==undefined){
        deviceId=answer.choices[index]
        if(!deviceId){setError('没有这个序号，请按下方顺序选择设备。');return}
        q=question
      }else if(answer.together&&(both||/^(?:全部|全|都|一起)(?:都|一起)?(?:要|调)?$/.test(pick))){
        q=answer.together
      }else if(pick.length>=2){
        const matches=v.devices.filter(d=>answer.choices?.includes(d.id)&&
          (d.name.endsWith(pick)||locationName(v,d.room)===pick))
        if(matches.length===1){
          deviceId=matches[0].id
          q=question
        }
      }
    }
    const prior=answer?.focusId??(answer?.devices.length===1?answer.devices[0].id:undefined)
    const follow=/^(?:那就|那|请|帮我|帮忙|看看|看一下|把|将|打开|关闭|关掉|开启)*(它|这台|这盏|亮度呢|色温呢|温度呢|湿度呢|开着吗|现在呢|还开着吗|再亮|再暗|调到|调至|改为)/.test(q)
      ||/^(?:那就|那|请|帮我|现在)*(?:打开|关掉|关闭|开启|开|关)(?:一下|了)?吧?[。！!]*$/.test(q)
      ||/^(?:那就|那|请|帮我|再|稍微|稍稍|略微|给我|调|弄|往上|往下|声音|音量|亮度|温度|风速)*(?:亮|暗|大声|小声|大|小|高|低|升|降|暖和|凉快|冷|热|拉开|合上|开大|关小)(?:一点|一丢丢|一些|一丁点|点|些|[一二两三四五六七八九十\d]+[度档%])/.test(q)
    const focus=deviceId??(follow||/^(?:那就|那)?(?:按我平时的|照旧|老样子|用我的偏好)/.test(q)?prior:undefined)
    if(follow&&!focus){setError('请先选择下方设备，或在问题中写明设备名称。');return}
    const turns=(answer?[{question,reply:answer},...history]:history).slice(0,3).reverse()
      .map(entry=>({question:entry.question.slice(0,160),
        reply:entry.reply.mode==='local-model'?entry.reply.answer.slice(0,128):''}))
    discard()
    if(answer&&(!deviceId||choosing||answer.alternative||answer.followUps))remember(old=>[{question,reply:answer},...old].slice(0,5))
    setAsking(true);setQuestion(sceneOption?.label??text.trim());setAnswer(undefined);setError('');setDraft('')
    try {
      const data=sceneOption?await request<Reply>(path+'scene-choice','POST',{menu:answer?.sceneMenu,key:sceneOption.key})
        :adviceKey?await request<Reply>(path+'advice','POST',{key:adviceKey})
        :await request<Reply>(path+'ask','POST',step?{question:step.question,suggestion:step.key}:{question:q,focus,history:turns},55000)
      setAnswer({...data,checks:JSON.stringify(v.departure),guard:guardSnapshot,discovery,sceneOrigin:sceneOption?q:undefined,
        adviceKey:sceneOption?answer?.adviceKey:adviceKey})
    }
    catch(e){setError(e instanceof Error?e.message:'暂时无法回答');setDraft(current=>current||q)}
    finally{setAsking(false)}
  }
  if(!v.keeper)return <p role="status">请等待管家服务更新后刷新页面。</p>
  if(reviewing&&answer?.scheduleDraft&&v.role!=='member')return <section className="care-draft" aria-label="核对倒计时">
    <p>核对倒计时 · 保存后按家庭时钟开始计时。可在「自动化」中暂停或删除计划。</p>
    <Editor v={v} draft={{rule:answer.scheduleDraft}} close={cancelSchedule}
      post={(path,body)=>post(path,body,id=>go('自动化',id))}/>
  </section>
  const {alerts,reminders,watch,plans,guard}=v.keeper
  const status=householdStatus(v,connected)
  const atHome=status==='在家概览'
  const guardRecap=atHome&&(guard.phase==='守护结束'||guard.phase==='未开启'&&guard.recoveredAt!==undefined)
  const firstQuestion=status==='家庭概览'?'出门前帮我检查一下':'哪些设备正在运行？'
  const online=v.devices.filter(d=>!d.issue).length
  const pending=alerts.length+reminders.length+(guard?.level==='重要'?1:0)
  return <div className="keeper stack mt-6">
    <ChatModel path={path} disabled={asking||sending||!!ticket} onChange={()=>{
      remember([]);setQuestion('');setAnswer(undefined);setError('');setDraft('')
    }}/>
    <div className="keeper-tabs">{sections.map(s=><button key={s} className={section===s?'accent':'soft'}
      aria-pressed={section===s} onClick={()=>select(s)}>{s}</button>)}</div>
    {section==='动态与计划'&&<Activity v={v} post={post} go={go}/>}
    {section==='习惯与偏好'&&<KeeperTools v={v} post={post} connected={connected&&!asking&&!sending} go={go}
      adopt={adopt} handled={handled} finish={finish} applyPreset={id=>{
        select('简报与问答')
        void ask('按我喜欢的样子调一下',id)
        requestAnimationFrame(()=>document.querySelector('.keeper .answer')?.scrollIntoView({block:'center'}))
      }}/>}
    {section==='简报与问答'&&<>
    <CareGuide v={v}/>
    {connected&&<Care v={v} post={post} busy={sending||!!ticket||asking} adopt={adopt} openRule={id=>go('自动化',id)}/>}
    <section className="paper stack brief" aria-label="家庭摘要">
      <div className="row">
        <h2><Sparkles size={21}/>{v.home?.name} · 家庭摘要</h2>
        <button className="soft" disabled={loading} onClick={()=>refresh(n=>n+1)}>
          <RefreshCw size={15}/> 重新总结
        </button>
      </div>
      {connected?<div className="stack">
        {guard&&<div className="row guard-status" aria-live="polite" data-phase={guard.phase}>
          <b>{atHome?'家中有人':<>{guard.level==='重要'&&'重要 · '}{v.role==='member'&&guard.phase==='未开启'&&'手动巡检'}{guard.phase}</>}</b>
          <small>{v.gateway&&!v.gateway.online?'网关离线 · ':''}{atHome
            ?guard.phase==='守护结束'?'离家守护已结束':v.home?.mode+'模式'
            :watch?'手动巡检已开启':guard.phase==='未开启'?'可手动确认离家':'离家守护'}</small>
        </div>}
        <b>{pending?pending+' 项需要留意 · ':''}{online} / {v.devices.length} 台在线 · {v.departure.find(g=>g.key==='lights')?.summary}</b>
        {(alerts.length>0||reminders.length>0)&&<div className="keeper-feed">
          <DeviceLinks v={v} show={show} items={alerts}/>
          {reminders.map((r,i)=><p key={i}>重要 · {r}</p>)}
        </div>}
        {plans[0]&&<button className="keeper-next" onClick={()=>select('动态与计划')}>
          <span>下个计划 · {plans[0].name} · {local(v,plans[0].stamp)}{plans[0].skip?' · 本次跳过':watch&&!v.keeper.allowed.includes(plans[0].id)?' · 巡检中暂停':''}</span><ChevronRight size={16}/>
        </button>}
      </div>:<small>连接中断，请等待重新同步。</small>}
      {connected&&(summaryError?<p role="alert">{summaryError}</p>:loading?<p role="status">正在查看设备和近期动态…</p>:summary?.guard===guardSnapshot&&(
        guardRecap?<details><summary>查看上次守护记录</summary><Result brief reply={summary} v={v} show={show}/></details>
        :<Result brief reply={summary} v={v} show={show}/>
      ))}
    </section>
    <section className="paper stack" aria-label="问管家">
      <div className="row"><h2>问管家</h2>
        {(answer||history.length>0)&&<button className="soft" disabled={asking||sending} onClick={()=>{
          discard()
          remember([]);setAnswer(undefined);setQuestion('');setError('');setDraft('')
        }}>新对话</button>}
      </div>
      <small>可以查状态、控制设备或运行手动场景。{v.role!=='member'&&'也可以说「十分钟后关闭客厅主灯」创建倒计时草稿。'}操作前会列出变更，确认后才执行。</small>
      <div className="suggestions">{[firstQuestion,...suggestions,'关闭所有灯',...v.rules.filter(r=>r.enabled&&r.rule?.kind==='manual').slice(0,2).map(r=>'运行「'+r.name+'」')].map((q,i)=><button className="soft" key={i} disabled={asking||sending} onClick={()=>ask(q)}>{q}</button>)}</div>
      <form onSubmit={e=>{e.preventDefault();ask(draft)}}>
        <input aria-label="向管家提问" value={draft} onChange={e=>setDraft(e.target.value)} maxLength={500} placeholder={ticket?'输入「确认执行」或「取消」':answer?.sceneOptions?'点选下方方案，或说「第一个」':answer?.together?'说出灯名，或者说「都调」':'例如，把客厅的灯稍微调亮一点'} />
        <button className="accent" disabled={asking||sending||!draft.trim()} aria-label="发送问题"><ArrowUp size={20}/></button>
      </form>
      {error&&<p role="alert">{error}</p>}
      {error&&draft&&answer&&answer.devices.length>1&&<div className="suggestions">
        {answer.devices.map(item=>{
          const d=v.devices.find(d=>d.id===item.id)
          return d&&<button key={d.id} className="soft" onClick={()=>ask(draft,d.id)}>追问{locationName(v,d.room)} · {d.name}</button>
        })}
      </div>}
      {question&&<div className="stack answer" aria-live="polite">
        <b className="reply-question">{question}</b>
        {answer?.need&&!answer.outcome&&<small className="need-summary">{answer.need}</small>}
        {asking?<p role="status">正在理解你的意思并核对家庭状态…</p>:answer&&<Result reply={answer} v={v} show={show}
          busy={sending} toggleDevice={id=>selected&&changeSelection(selected.includes(id)?selected.filter(d=>d!==id):[...selected,id])}/>}
        {lampRoom&&<div className="suggestions">
          <button className="soft" disabled={!connected||sending||asking} onClick={addLamp}>
            添加{lampRoom.name}虚拟灯并重新规划
          </button>
          <small>添加后会重新预览，确认前不会开启设备。</small>
        </div>}
        {alternative&&<div className="suggestions">
          <button className="soft" disabled={!connected} onClick={()=>ask(alternative,answer?.focusId)}>
            预览{alternative}
          </button>
        </div>}
        {answer?.scheduleDraft&&v.role!=='member'&&<div className="suggestions">
          <button className="soft" onClick={cancelSchedule}>取消草稿</button>
          <button className="accent" disabled={!connected} onClick={()=>setReviewing(true)}>核对倒计时</button>
        </div>}
        {!!answer?.followUps?.length&&!answer.outcome&&<div className="suggestions" role="group" aria-label="建议下一步">
          {answer.followUps.map(item=><button className="soft" key={item.label} disabled={!connected||sending||asking}
            onClick={()=>nextStep(item)}>{item.label}</button>)}
        </div>}
        {answer?.sceneOptions&&<div className="scene-options" role="group" aria-label={answer.sleepOptions?'选择睡前方案':'选择场景方案'}>
          {answer.sceneOptions.map(option=><button className="choice" key={option.key} disabled={!connected||sending}
            onClick={()=>ask(question,undefined,undefined,answer.discovery,option)}>
            <span><b>{option.label}</b><small>{option.detail}</small></span><ChevronRight size={18}/>
          </button>)}
          <button className="soft" onClick={()=>ask('暂时不用')}>暂时不用</button>
        </div>}
        {!!answer?.relatedRules?.length&&!answer.outcome&&<div className="suggestions" aria-label="关联自动化">
          {v.rules.filter(r=>answer.relatedRules?.includes(r.id)).map(r=><button key={r.id} className="soft"
            onClick={()=>go('自动化',r.id)}>查看「{r.name}」 · {r.enabled?r.status||'已启用':'已暂停'}</button>)}
        </div>}
        {answer?.needsRoom&&<div className="suggestions">
          {v.rooms.filter(r=>!answer.roomOptions||answer.roomOptions.includes(r.id)).map(r=><button key={r.id} className="soft" onClick={()=>ask(r.name)}>{r.name}</button>)}
          {!!answer.roomOptions?.length&&!answer.roomWord&&<button className="soft" onClick={()=>ask('全屋')}>全屋</button>}
        </div>}
        {!!answer?.choices?.length&&<div className="suggestions">
          {answer.choices.map(id=>{
            const d=v.devices.find(item=>item.id===id)
            return d&&<button key={id} className="soft" onClick={()=>ask(question,id)}>{locationName(v,d.room)} · {answer.choiceLabels?.[id]??d.name}
              {v.devices.some(o=>o.id!==id&&o.room===d.room&&o.name===d.name)&&' · 编号 '+id.slice(-6)}</button>
          })}
          {answer.together&&<button className="soft" onClick={()=>ask('都调')}>都调</button>}
        </div>}
        {ticket&&<div className="row command-actions">
          <small>{connected?'仅限上列操作，预览 2 分钟内有效。':'连接中断，暂时无法执行。'}</small>
          <div className="suggestions">
            {answer?.sceneOrigin&&<button className="soft" disabled={sending||!connected}
              onClick={()=>ask(answer.sceneOrigin!,undefined,answer.adviceKey,answer.discovery)}>重新选择</button>}
            <button className="soft" disabled={sending} onClick={()=>decide(false)}>{answer?.confirmLabel?'暂时不用':'取消'}</button>
            <button className="accent" disabled={sending||!connected||selected?.length===0} onClick={()=>decide(true)}>
              {sending?'正在发送…':selected&&selected.length!==answer?.rows.length?'执行选中项（'+selected.length+'）':answer?.confirmLabel??'确认执行'}
            </button>
          </div>
        </div>}
      </div>}
      {history.length>0&&<details><summary>本次对话记录（{history.length}）</summary>
        {history.map((entry,i)=><div key={i} className="stack previous-answer">
          <b className="reply-question">{entry.question}</b><Result reply={entry.reply} v={v} show={show} history/>
        </div>)}
      </details>}
    </section>
    {connected&&<Effects v={v} tracking={tracking}/>}
    <HouseholdPanel key={status} v={v} show={show} status={status}/>
    <section className="paper stack"><Watch v={v} post={post} connected={connected}/></section>
    </>}
  </div>
}
