import {useEffect,useLayoutEffect,useRef,useState} from 'react'
import {Clock3, Play, Plus, SlidersHorizontal, Thermometer, ShieldCheck, X} from 'lucide-react'
import {request} from '../auth'
import {local,display,locationName,type View,type Props,type Cap,type Condition,type Rule,type Value,type Action,type Device,type Saved} from './model'

const modes=['日常','夜晚','离家','度假']
const modeCap:Cap={name:'模式',options:modes,default:'日常',min:0,max:0,unit:'',mode:'read'}
const ops:Record<string,string>={eq:'等于',ne:'不等于',gt:'高于',ge:'至少',lt:'低于',le:'至多',in:'进入区间',out:'离开区间'}
const kinds={manual:'手动运行',when:'条件满足时',time:'指定时间或事件',event:'指定时间或事件',comfort:'持续调节',guard:'离家守护'}
const icons={manual:Play,when:SlidersHorizontal,time:Clock3,event:Clock3,comfort:Thermometer,guard:ShieldCheck}
const entries=['manual','when','time','comfort'] as const
const weekdays=['一','二','三','四','五','六','日']
const fullWeek=weekdays.map((_,i)=>i)
const writable=(v:View,d:Device)=>d.keys.filter(k=>['write','action'].includes(v.caps[k].mode))
const label=(v:View,id:string)=>id==='home'?'家庭':v.rooms.find(r=>r.id===id)?.name||v.devices.find(d=>d.id===id)?.name||'请选择'
const cap=(v:View,key:string)=>key==='mode'?modeCap:v.caps[key]
const sourceName=(v:View,d:Device)=>locationName(v,d.room)+' · '+d.name+
  (v.devices.some(other=>other.id!==d.id&&other.room===d.room&&other.name===d.name)?' · 编号 '+d.id.slice(-6):'')
const condition=(source='home',key='mode',value:Value='日常',op='eq'):Condition=>({source,key,value,op})
function blank(v:View,kind:Rule['kind']):Rule{
  const ac=v.devices.find(d=>d.kind==='airConditioner')
  const first=v.rooms[0]
  return {kind,name:'',any:false,conditions:kind==='when'?[first?condition(first.id,'air',30,'ge'):condition()]:[],
    at:'20:00',date:'',days:fullWeek,countdown:0,actions:[],mode:null,priority:1,takeover:'hour',hold:0,wait:0,
    ac:kind==='comfort'?ac?.id||'':'',sensor:kind==='comfort'?ac?.room&&v.rooms.some(r=>r.id===ac.room)?ac.room:ac?.id||'':'',low:22,high:26}
}
function templates(v:View){
  const people=v.devices.find(d=>d.kind==='people')?.id
  const lamp=v.devices.find(d=>d.keys.includes('brightness'))?.id
  const lights=v.devices.filter(d=>d.keys.includes('brightness')).map(d=>({device:d.id,values:{power:false}}))
  const lux=v.devices.find(d=>d.kind==='lux')?.id
  const on=lamp?[{device:lamp,values:{power:true}}]:[]
  const home=condition(people,'people',0,'gt')
  const away=condition(people,'people',0)
  const ac=blank(v,'comfort')
  const arrival:Action[]=ac.ac?[...on,{device:ac.ac,adaptive:true,values:{power:true}}]:on
  const off=v.devices.filter(d=>d.keys.includes('brightness')||['tv','airConditioner'].includes(d.kind)).map(d=>({device:d.id,values:{power:false}}))
  const rows:Rule[]=[{...blank(v,'manual'),name:'晚安',usage:'睡眠',actions:lights,mode:'夜晚'}]
  if(people)rows.push({...blank(v,'manual'),name:'回家',conditions:[home],actions:arrival,mode:'日常'},
    {...blank(v,'manual'),name:'离家',conditions:[away],actions:off,mode:'离家'},
    {...blank(v,'event'),name:'检测到回家',trigger:home,actions:on,mode:'日常'},
    {...blank(v,'when'),name:'无人后离家',conditions:[away],hold:180,mode:'离家'},
    {...blank(v,'guard'),name:'离家守护',trigger:away,mode:'离家'})
  if(ac.ac)rows.push({...ac,name:'舒适温控',conditions:people?[home]:[]})
  if(lux&&lamp)rows.push({...blank(v,'when'),name:'天暗开灯',conditions:[condition(lux,'lux',100,'lt')],actions:on})
  return rows
}

function scheduleText(r:Rule){
  return r.countdown?'倒计时 '+(r.countdown%60?r.countdown+' 秒':r.countdown/60+' 分钟'):(r.date||(r.days.length===7?'每天':'周'+r.days.map(i=>weekdays[i]).join('、')))+' '+r.at
}

function phrase(v:View,r:Rule){
  function test(c:Condition){
    const a=cap(v,c.key)
    if(c.key==='people'&&c.value===0){
      if(c.op==='eq')return '家里无人'
      if(c.op==='gt')return '家里有人'
    }
    return label(v,c.source)+'的'+a.name+ops[c.op]+display(a,c.value)+(['in','out'].includes(c.op)?' – '+c.upper+a.unit:'')
  }
  const when=r.conditions.map(test).join(r.any?' 或 ':' 且 ')
  const start=r.kind==='time'?scheduleText(r):r.kind==='event'&&r.trigger?test(r.trigger)+'时':r.kind==='guard'?'全屋无人持续 3 分钟，检查门窗':r.kind==='manual'?'点按运行':''
  const targets=r.actions.map(a=>{
    if(a.adaptive)return label(v,a.device)+'按季节和温湿度调节'
    const prefix='power' in a.values?a.values.power?'打开':'关闭':'调节'
    const changes=Object.entries(a.values).filter(([k])=>k!=='power').map(([k,val])=>v.caps[k].name+(v.caps[k].mode==='action'?'':'设为'+display(v.caps[k],val)))
    return [(a.delay?a.delay+' 秒后':'')+prefix+label(v,a.device),...changes].join('，')
  })
  if(r.mode)targets.push('进入'+r.mode+'模式')
  if(r.kind==='comfort')targets.push(label(v,r.ac)+' 维持 '+r.low+'–'+r.high+'℃')
  return [start,when&&'当'+when+(r.hold?'持续 '+r.hold/60+' 分钟':'')+'时',...targets].filter(Boolean).join('，')
}

function ValueInput({c,value,set}:{c:Cap;value:Value;set:(n:Value)=>void}){
  if(c.options)return <select aria-label={c.name} value={String(value)} onChange={e=>set(e.target.value)}>{c.options.map(s=><option key={s}>{s}</option>)}</select>
  if(typeof c.default==='boolean')return <select aria-label={c.name} value={String(value)} onChange={e=>set(e.target.value==='true')}><option value="true">{c.name==='电源'?'打开':'是'}</option><option value="false">{c.name==='电源'?'关闭':'否'}</option></select>
  return <label>{c.unit}<input aria-label={c.name} type="number" min={c.min} max={c.max} step={c.mode==='measure'?0.1:1} value={Number(value)} onChange={e=>set(+e.target.value)}/></label>
}

function Predicate({v,c,change,remove}:{v:View;c:Condition;change:(c:Condition)=>void;remove?:()=>void}){
  const sources=[{id:'home',name:'家庭',keys:['mode']},...v.rooms.map(r=>({...r,keys:['air','humidity']})),
    ...v.devices.filter(d=>d.keys.length).map(d=>({...d,name:sourceName(v,d),keys:d.keys.filter(k=>v.caps[k].mode!=='action')}))]
  const a=cap(v,c.key)
  return <div className="clause">
    <select aria-label="观测来源" value={c.source+'/'+c.key} onChange={e=>{
      const [id,k]=e.target.value.split('/')
      change(condition(id,k,cap(v,k).default))
    }}>{sources.map(d=><optgroup key={d.id} label={d.name}>{d.keys.map(k=><option key={k} value={d.id+'/'+k}>{d.name} · {cap(v,k).name}</option>)}</optgroup>)}</select>
    <select aria-label="比较方式" value={c.op} onChange={e=>change({...c,op:e.target.value,upper:typeof c.value==='number'?c.upper??Math.min(a.max,c.value+3):undefined})}>
      {Object.entries(ops).slice(0,typeof a.default==='number'?8:2).map(([k,text])=><option key={k} value={k}>{text}</option>)}
    </select>
    <ValueInput c={a} value={c.value} set={value=>change({...c,value})}/>
    {['in','out'].includes(c.op)&&<ValueInput c={a} value={c.upper!} set={n=>change({...c,upper:Number(n)})}/>}
    {remove&&<button aria-label="移除条件" onClick={remove}><X size={17}/></button>}
  </div>
}

function Schedule({v,r,patch}:{v:View;r:Rule;patch:(p:Partial<Rule>)=>void}){
  const [scale,setScale]=useState(r.countdown%60?1:60)
  const type=r.kind==='event'?'事件':r.countdown?'倒计时':r.date?'单次预约':'按周'
  return <>
    <div className="options">{['按周','单次预约','倒计时','事件'].map(t=><button key={t} aria-pressed={type===t} onClick={()=>patch({
      kind:t==='事件'?'event':'time',takeover:'hour',trigger:t==='事件'?condition():undefined,countdown:t==='倒计时'?600:0,date:t==='单次预约'?local(v,v.clock.stamp).slice(0,10):''})}>{t}</button>)}</div>
    {r.kind==='event'&&r.trigger?<Predicate v={v} c={r.trigger} change={trigger=>patch({trigger})}/>:
      r.countdown?<div className="pair">
        <label>从保存起，倒计时（{scale===60?'分钟':'秒'}）<input type="number" min="1" max={604800/scale} value={r.countdown/scale}
          onChange={e=>patch({countdown:Math.min(604800,Math.max(1,Math.trunc(+e.target.value))*scale)})}/></label>
        <label>计时单位<select value={scale} onChange={e=>setScale(+e.target.value)}>
          <option value="60" disabled={r.countdown%60!==0}>分钟</option><option value="1">秒</option>
        </select></label>
      </div>:
      <div className="row">
        {r.date?<input aria-label="日期" type="date" value={r.date} onChange={e=>patch({date:e.target.value})}/>:<div className="options">
          {weekdays.map((t,i)=><button key={i} aria-pressed={r.days.includes(i)} onClick={()=>patch({days:r.days.includes(i)?r.days.filter(j=>i!==j):[...r.days,i].sort()})}>{t}</button>)}
          <button onClick={()=>patch({days:[0,1,2,3,4]})}>工作日</button><button onClick={()=>patch({days:fullWeek})}>每天</button>
        </div>}
        <label>家庭时间<input type="time" value={r.at} onChange={e=>patch({at:e.target.value})}/></label>
      </div>}
  </>
}

function Actions({v,r,patch}:{v:View;r:Rule;patch:(p:Partial<Rule>)=>void}){
  function replace(i:number,a?:Action){patch({actions:a?r.actions.map((b,j)=>i===j?a:b):r.actions.filter((_,j)=>i!==j)})}
  if(r.kind==='comfort')return <>
    <div className="pair"><label>温度来源<select value={r.sensor} onChange={e=>patch({sensor:e.target.value})}><option value="">请选择</option>
      {v.rooms.map(d=><option key={d.id} value={d.id}>{d.name} · 综合温度</option>)}
      {v.devices.filter(d=>d.keys.includes('air')).map(d=><option key={d.id} value={d.id}>{sourceName(v,d)}</option>)}</select></label>
      <label>调节设备<select value={r.ac} onChange={e=>patch({ac:e.target.value})}><option value="">请选择空调</option>
        {v.devices.filter(d=>d.kind==='airConditioner').map(d=><option key={d.id} value={d.id}>{sourceName(v,d)}</option>)}</select></label></div>
    <div className="pair">{(['low','high'] as const).map(k=><label key={k}>{k==='low'?'低于此温度制热':'高于此温度制冷'}（℃）<input type="number" min="16" max="30" value={r[k]} onChange={e=>patch({[k]:+e.target.value})}/></label>)}</div>
    <label><input type="checkbox" checked={r.seasonal!==false} onChange={e=>patch({seasonal:e.target.checked})}/> 按季节和温湿度选择目标</label>
    <small>{r.seasonal!==false?'超出温区时结合室内外温度和湿度判断，适合通风时暂不开机。':'达到 '+Math.floor((r.low+r.high)/2)+'℃ 时结束本轮。'}只关闭由本规则启动的空调。</small>
  </>
  if(r.kind==='guard')return <>
    <p>连续 3 分钟无人后检查门窗与门锁，仅在本次离家开始时执行所选动作。读数中断时保留守护，恢复后不重复操作。确认有人回家后结束。</p>
    <b>离家时关掉</b>
    {v.devices.filter(d=>d.keys.includes('power')).map(d=><label key={d.id}><input type="checkbox" checked={r.actions.some(a=>a.device===d.id)}
      onChange={e=>patch({actions:e.target.checked?[...r.actions,{device:d.id,values:{power:false}}]:r.actions.filter(a=>a.device!==d.id)})}/> {sourceName(v,d)}</label>)}
    <small>其余设备保持原状</small>
  </>
  return <>
    {r.actions.map((a,i)=>{
      const d=v.devices.find(d=>d.id===a.device)
      const update=(values:Action['values'])=>replace(i,{...a,values})
      return <div className="stack actionBlock" key={a.device}>
        <div className="row"><b>{d?sourceName(v,d):'设备已失效'}</b><button aria-label="移除设备" onClick={()=>replace(i)}><X size={18}/></button></div>
        {r.kind==='manual'&&d?.kind==='airConditioner'&&<label><input type="checkbox" checked={!!a.adaptive}
          onChange={e=>replace(i,{...a,adaptive:e.target.checked,delay:0,values:{power:true}})}/> 按季节和温湿度调节空调</label>}
        {a.adaptive?<small>根据执行时的读数决定是否开启制冷或制热。室温在 22–26℃、适合通风或缺少温度时保持原状。</small>:<>
        <label>延时（秒）<input type="number" min={0} max={86400} step={1} value={a.delay??0}
          onChange={e=>replace(i,{...a,delay:Number(e.target.value)})}/></label>
        {Object.entries(a.values).map(([key,value])=><div className="clause" key={key}>
          <select aria-label="操作属性" value={key} onChange={e=>{
            const k=e.target.value,c=v.caps[k],rest={...a.values}
            delete rest[key];update({...rest,[k]:c.mode==='action'?true:c.default})
          }}>{d&&writable(v,d).filter(k=>k===key||!(k in a.values)).map(k=><option value={k} key={k}>{v.caps[k].name}</option>)}</select>
          {v.caps[key].mode!=='action'&&<ValueInput c={v.caps[key]} value={value} set={val=>update({...a.values,[key]:val})}/>}
          {Object.keys(a.values).length>1&&<button aria-label="移除属性" onClick={()=>{const rest={...a.values};delete rest[key];update(rest)}}><X size={16}/></button>}
        </div>)}
        {d&&<select aria-label="添加属性" value="" onChange={e=>{const k=e.target.value;update({...a.values,[k]:v.caps[k].mode==='action'?true:v.caps[k].default})}}>
          <option value="" disabled>＋ 同时调节其他属性</option>{writable(v,d).filter(k=>!(k in a.values)).map(k=><option value={k} key={k}>{v.caps[k].name}</option>)}
        </select>}
        </>}
      </div>
    })}
    <select aria-label="添加动作设备" value="" onChange={e=>{
      const d=v.devices.find(d=>d.id===e.target.value)!,k=writable(v,d)[0]
      patch({actions:[...r.actions,{device:d.id,values:{[k]:k==='power'?true:v.caps[k].default}}]})
    }}><option value="" disabled>＋ 选择要控制的设备</option>
      {v.devices.filter(d=>writable(v,d).length&&!r.actions.some(a=>a.device===d.id)).map(d=><option key={d.id} value={d.id}>{sourceName(v,d)}</option>)}
    </select>
    <label>家庭模式<select value={r.mode||''} onChange={e=>patch({mode:e.target.value||null})}><option value="">保持原样</option>{modes.map(m=><option key={m}>{m}</option>)}</select></label>
  </>
}

type Draft={id?:string;rule:Rule}
export function Editor({v,post,draft,close}:Props&{draft:Draft;close:()=>void}){
  const [r,set]=useState(draft.rule)
  const [assume,hypothesize]=useState<Record<string,Value>>({})
  const [preview,result]=useState('')
  const [checkNow,check]=useState(false)
  const allowCheck=r.kind==='when'&&!r.hold&&(!draft.id||v.rules.some(s=>s.id===draft.id&&s.enabled))
  const checkOnSave=allowCheck&&checkNow
  const [busy,lock]=useState(false)
  const [error,fail]=useState('')
  function patch(p:Partial<Rule>){set({...r,...p});result('');hypothesize({});fail('')}
  async function submit(simulate:boolean){
    lock(true);fail('')
    try{
      if(simulate){
        const a=await request<{ready:boolean;status:string;checks:string[]}>('homes/'+v.houseId+'/rules/preview','POST',{rule:r,assume,checkOnSave})
        result([a.status,...a.checks].join('\n'))
      }else if(await post('rules',{rule:r,id:draft.id,checkOnSave}))close()
      else fail('未能保存，请查看页首提示')
    }catch(e){fail((e as Error).message)}
    finally{lock(false)}
  }
  const event=['time','event'].includes(r.kind)
  const tests:[string,Condition][] = r.conditions.map((c,i)=>[String(i),c])
  if(r.trigger)tests.unshift(['trigger',r.trigger])
  if(r.kind==='comfort')tests.push(['air',condition(r.sensor,'air',28)])
  return <div className="stack mt-6 editor">
    <div className="row"><button className="soft" onClick={close}>取消</button><h2>{kinds[r.kind]}</h2>
      <button className="accent" disabled={busy} onClick={()=>submit(false)}>保存规则</button></div>
    <section className="paper stack">
      <label>名称<input maxLength={48} placeholder="例如，傍晚开灯" value={r.name} onChange={e=>patch({name:e.target.value})}/></label>
      {r.kind==='manual'&&<label>什么时候用这个场景？<input maxLength={96} placeholder="留空由管家判断，例如，写作业、复习功课"
        value={r.usage??''} onChange={e=>patch({usage:e.target.value})}/>
        <small>可填日常说法，用顿号分隔。填写后管家优先按这些用途推荐。</small></label>}
      <p className="sentence">{phrase(v,r)||'添加条件和动作，看看它会如何运行。'}</p>
    </section>
    {event&&<section className="paper stack"><h2>什么时候检查</h2><Schedule v={v} r={r} patch={patch}/>
      <small>{r.kind==='event'?'从不符合变为符合时检查一次。':'按家庭时钟执行。手动跳过的时间不补发。'}</small></section>}
    {r.kind!=='guard'&&<section className="paper stack">
      <div className="row"><h2>{r.kind==='when'?'当以下条件成立时':'仅在这些条件下'}</h2>
      {r.conditions.length>1&&<div className="options"><button aria-pressed={!r.any} onClick={()=>patch({any:false})}>全部</button><button aria-pressed={r.any} onClick={()=>patch({any:true})}>任一</button></div>}</div>
      {!r.conditions.length&&<small>{r.kind==='when'?'请至少选择一个条件。':'可选。留空时无需额外检查。'}</small>}
      {r.conditions.map((c,i)=><Predicate v={v} key={i} c={c} change={next=>patch({conditions:r.conditions.map((x,j)=>j===i?next:x)})} remove={()=>patch({conditions:r.conditions.filter((_,j)=>i!==j)})}/>)}
      <button className="soft self-start" onClick={()=>patch({conditions:[...r.conditions,condition()]})}>＋ 添加条件</button>
      {r.kind==='when'&&<small>从不满足变为满足时执行一次，先后顺序不限。</small>}
      {allowCheck&&<label><input type="checkbox" checked={checkOnSave}
        onChange={e=>{check(e.target.checked);result('')}}/> 保存时也检查一次，条件满足就执行</label>}
    </section>}
    <section className="paper stack"><h2>{r.kind==='guard'?'离家检查':'执行动作'}</h2><Actions v={v} r={r} patch={patch}/></section>
    {r.kind!=='manual'&&<details className="paper"><summary>高级设置</summary><div className="pair mt-4">
      {r.kind==='when'&&<label>持续满足（分钟）<input type="number" min={0} value={r.hold/60} onChange={e=>patch({hold:+e.target.value*60})}/></label>}
      {event&&<label>未满足时最多等待（分钟）<input type="number" min={0} value={r.wait/60} onChange={e=>patch({wait:+e.target.value*60})}/></label>}
      <label>优先级<select value={r.priority} onChange={e=>patch({priority:+e.target.value})}>{['低','中','高'].map((t,i)=><option key={i} value={i}>{t}</option>)}</select></label>
      <label>人工接管<select value={r.takeover} onChange={e=>patch({takeover:e.target.value==='hour'?'hour':'clear'})}><option value="hour">暂停一小时</option>{r.kind!=='time'&&<option value="clear">直到条件解除</option>}</select></label>
    </div></details>}
    <section className="paper stack">
      <h2>模拟检查</h2><small>假设已到执行时机，检查当前条件与预期动作。不会控制设备或写入日志。</small>
      {tests.map(([key,c])=><div key={key} className="row">
        <label><input type="checkbox" checked={key in assume} onChange={e=>{
          const next={...assume};if(e.target.checked)next[key]=c.value;else delete next[key]
          hypothesize(next);result('')
        }}/> 假设 {label(v,c.source)} · {cap(v,c.key).name}</label>
        {key in assume&&<div><ValueInput c={cap(v,c.key)} value={assume[key]} set={value=>{hypothesize({...assume,[key]:value});result('')}}/></div>}
      </div>)}
      <button className="soft" disabled={busy} onClick={()=>submit(true)}>模拟检查</button>
      {preview&&<p className="sentence whitespace-pre-line" role="status">{preview}</p>}
      {error&&<p role="alert">{error}</p>}
    </section>
  </div>
}

function linkedDevices(v:View,r:Rule){
  const ids=new Set(r.actions.map(a=>a.device))
  function addSource(source:string,key:string){
    ids.add(source)
    if(v.rooms.some(room=>room.id===source)){
      for(const d of v.devices)if(d.room===source&&d.keys.includes(key))ids.add(d.id)
    }
  }
  if(r.kind==='comfort'){
    ids.add(r.ac)
    addSource(r.sensor,'air')
  }
  if(r.trigger)addSource(r.trigger.source,r.trigger.key)
  for(const c of r.conditions)addSource(c.source,c.key)
  return v.devices.filter(d=>ids.has(d.id))
}

function DeviceList({devices,show}:{devices:Device[];show:(panel:string)=>void}){
  const list=useRef<HTMLParagraphElement>(null)
  const [expanded,expand]=useState(false)
  const [width,setWidth]=useState(0)
  const [limit,setLimit]=useState(devices.length)
  const names=JSON.stringify(devices.map(d=>d.name))
  useLayoutEffect(()=>{
    const el=list.current!
    const observer=new ResizeObserver(()=>setWidth(el.clientWidth))
    observer.observe(el)
    return ()=>observer.disconnect()
  },[])
  useLayoutEffect(()=>setLimit(devices.length),[width,names,devices.length,expanded])
  useLayoutEffect(()=>{
    const el=list.current!
    if(!expanded&&limit>0&&el.scrollHeight>2*parseFloat(getComputedStyle(el).lineHeight)+1){
      // Drop all names beyond line two together, then reserve space for the count.
      const bottom=el.getBoundingClientRect().top+2*parseFloat(getComputedStyle(el).lineHeight)+1
      const overflow=Array.from(el.querySelectorAll('span button')).findIndex(b=>b.getBoundingClientRect().bottom>bottom)
      setLimit(overflow<0?limit-1:overflow)
    }
  },[expanded,limit,names,width])
  const more=!expanded&&limit<devices.length
  return <p className="linkedDevices" ref={list}>
    {devices.slice(0,expanded?devices.length:limit).map((d,i)=>
      <span key={d.id}>{i===0?'':i===devices.length-1?'与':'、'}<button onClick={()=>show('详情/'+d.id)}>{d.name}</button></span>)}
    {(expanded||more)&&<button className="deviceCount" aria-expanded={expanded} onClick={()=>expand(!expanded)}>
      {expanded?'收起':(limit?'等 ':'共 ')+devices.length+' 台设备'}
    </button>}
  </p>
}

export function Automations({v,post,show,ruleId}:Props&{show:(p:string)=>void;ruleId?:string}){
  const [draft,edit]=useState<Draft>()
  const linked=useRef<HTMLElement>(null)
  useEffect(()=>{linked.current?.scrollIntoView({block:'center'})},[ruleId,draft])
  const [adding,create]=useState(false)
  const [busy,mark]=useState('')
  const can=v.role!=='member'
  function open(rule:Rule,id?:string){edit({rule,id});create(false);document.querySelector('.live main')?.scrollTo(0,0)}
  if(draft&&can)return <Editor v={v} post={post} draft={draft} close={()=>edit(undefined)}/>
  async function act(s:Saved,key:string){
    if(key==='remove'&&!confirm('删除「'+s.name+'」？以往运行记录将保留。'))return
    mark(s.id)
    await post('rules/'+s.id+'/'+key)
    mark('')
  }
  return <div className="stack mt-6">
    <div className="row"><small>{local(v,v.clock.stamp)} · {v.home?.mode}模式</small>
      {can&&<button className="accent flex items-center gap-1" onClick={()=>create(!adding)}><Plus size={17}/>创建自动化</button>}
    </div>
    {can&&(adding||!v.rules.length)&&<section className="stack paper">
      <h2>从什么开始？</h2>
      <div className="ruleGrid">{entries.map((k,i)=>{
        const Icon=icons[k]
        return <button key={k} className="stack choice" onClick={()=>open(blank(v,k))}><Icon/><b>{kinds[k]}</b><small>{['点一下，准备入睡','有人在家且室温偏高','每晚八点或开门时','让客厅保持舒适'][i]}</small></button>
      })}</div>
      <b>从模板开始</b><div className="options">{templates(v).map(t=><button key={t.name} onClick={()=>open(t)}>{t.name}</button>)}</div>
      {!v.devices.some(d=>d.kind==='people')&&<small>添加全屋毫米波人数探测器后，可使用回家、离家和守护模板。</small>}
    </section>}
    {['快捷场景','自动运行'].map((title,i)=>{
      const list=v.rules.filter(s=>Number(!!s.rule&&s.rule.kind!=='manual')===i)
      return list.length>0&&<section key={title} className="stack"><h2>{title}</h2>
        <div className="ruleGrid">{list.map(s=>{
          const r=s.rule
          const Icon=icons[r?.kind||'manual']
          const devices=r?linkedDevices(v,r):[]
          const report=v.reports.find(x=>x.rule===s.id)
          const warning=report?.result==='请留意'?'上次 · '+report.summary+' · '+report.result:''
          const status=[s.enabled?s.status:'已暂停',!s.enabled&&s.status.startsWith('倒计时')?s.status:'',s.skip?'下次跳过':'',
            r?.kind==='time'?(s.due?local(v,s.due).slice(0,16):scheduleText(r)):'',warning,s.uses?.length?(r?.usage?'指定用途':'管家识别的用途')+' · '+s.uses.join('、'):''].filter(Boolean)
          return <article key={s.id} ref={s.id===ruleId?linked:undefined} className={'paper stack'+(s.id===ruleId?' linked-rule':'')}>
            <div className="row"><span className="bulb"><Icon size={21}/></span><b className="grow" title={s.name}>{s.name}</b>
              {can&&<button aria-label={s.name+'启用'} role="switch" aria-checked={s.enabled} disabled={!!busy} className="toggle" onClick={()=>act(s,'toggle')}/>}</div>
            {!r?<p>该场景包含超出你权限的操作</p>:devices.length?
              <DeviceList devices={devices} show={show}/>:<p>{r.mode?'切换至'+r.mode+'模式':'暂无关联设备'}</p>}
            <small className={warning?'ruleWarning':''} title={status.join(' · ')}>{status.map((part,index)=><span key={index}>{part}</span>)}</small>
            <div className="options mt-auto">
              {r?.kind==='manual'&&<button disabled={!s.enabled||!!busy} className="accent" onClick={()=>act(s,'run')}>运行</button>}
              {can&&r&&<><button onClick={()=>open(r,s.id)}>编辑</button>{r.kind==='time'&&<button onClick={()=>act(s,'skip')}>{s.skip?'取消跳过':'跳过下次'}</button>}
                <button disabled={!!busy} onClick={()=>act(s,'remove')}>删除</button></>}
            </div>
          </article>
        })}</div></section>
    })}
    {!can&&!v.rules.length&&<p className="hint">暂无可运行的场景。管理员可以为家庭创建场景。</p>}
  </div>
}
