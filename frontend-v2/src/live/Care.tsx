import { Sparkles } from 'lucide-react'
import { useState } from 'react'
import { Editor } from './Automations'
import { local, locationName, type Props, type Rule, type View } from './model'

export type Tip=View['keeper']['advice'][number]
type Sample={event:number;device:string;room:string} & (
  | {metric:'odor'}
  | {metric:'air'|'humidity'|'lux';before:number;direction:number;source:string|null}
)
export type Tracking={stamp:number;observations:Sample[]}

export function CareGuide({v}:{v:View}){
  if(v.role==='member'||!v.home)return null
  const sensor=v.devices.find(d=>d.kind==='people')
  const people=sensor&&!sensor.issue?sensor.values.people:undefined
  const clock=local(v,v.clock.stamp)
  const comfort=v.rules.filter(r=>r.rule?.kind==='comfort')
  return <details className="care-guide">
    <summary>如何测试主动提醒？</summary>
    <div className="stack">
      <div className="row">
        <b>{v.home.name} · {clock.slice(5,16)} · {v.clock.speed?v.clock.speed+'×':'暂停'} · {people==null?'人数待核实':people+' 人'} · {v.home.mode}模式</b>
        <a href={'http://127.0.0.1:'+import.meta.env.QI_SIM+'/#'+v.houseId} target="_blank" rel="noreferrer">打开模拟控制台 ↗</a>
      </div>
      <p>确认顶部选择的是「{v.home.name}」。展开「房间数据」并选中房间，修改数值后按 Tab 保存。测试前记下原值，调整时间和人数可能触发自动化。</p>
      <ol>
        <li><b>时间和温度一起测</b>　日常模式下设为 1 人，跳到 22:10，客厅调到 32℃。同时查看睡前方案和空调建议。空调已经运行时会显示目标温度。已推迟的提醒可以单独恢复。</li>
        <li><b>午间遮阳</b>　跳到 12:00，保持客厅 32℃、窗帘开度大于 30%。点「设为定时联动」检查时间、人数和室温条件。只想试试就点「模拟检查」后取消。</li>
        <li><b>晚间合帘</b>　窗帘仍开着时跳到 19:50，点「查看关联自动化」核对计划。时钟自然走到设定时间才会检查条件，直接跳过不会补跑。回拨时间不会重复执行旧计划。</li>
        <li><b>无人提醒</b>　保留一盏亮灯，确认没有成员标记在家。全屋人数设为 0，倍速设为 10，连续等待约 1 分钟。已启用离家守护时，可能提前巡检或关灯。</li>
      </ol>
      {comfort.map(r=><p key={r.id}>「{r.name}」{r.enabled?r.status||'已启用，可能先打开空调':'已暂停，不会自动调温'}。</p>)}
      <small>每条提醒可独立预览或推迟。倍速为 0 时温度不会自行变化。测试后还原人数、室温、设备和时钟，使用实时时钟时点「恢复真实时间」。</small>
    </div>
  </details>
}

export function Care({v,post,busy,adopt,openRule}:Props & {busy:boolean;adopt?:(tip:Tip|string)=>void;openRule:(id:string)=>void}){
  const [draft,edit]=useState<Rule>()
  const {advice,deferred=[]}=v.keeper
  if(draft&&v.role!=='member')return <section className="care-draft">
    <p>定时联动草稿 · 保存后新增一条独立的自动化，原有规则保持不变。已过的时间不会补跑。</p>
    <Editor v={v} post={(path,body)=>post(path,body,openRule)} draft={{rule:draft}} close={()=>edit(undefined)}/>
  </section>
  if(!advice.length&&!deferred.length)return null
  const improvements=advice.filter(t=>t.goal&&t.values)
  return <section className="care-list" aria-label="管家主动提醒">
    {adopt&&improvements.length>1&&<div className="row">
      <b>有 {improvements.length} 项环境建议可合并预览</b>
      <button className="soft" disabled={busy} onClick={()=>adopt('帮我综合改善全屋环境')}>查看综合方案</button>
    </div>}
    {advice.map(tip=>{
      const scene=v.rules.find(r=>r.id===tip.sceneId)
      const id=tip.ruleId
      return <article key={tip.key} className="care-tip paper stack">
        <b><Sparkles size={18}/>{tip.title}</b>
        <p>{tip.why}</p>
        <div className="row">
          {adopt&&(tip.values||tip.question)&&<button className="accent" disabled={busy} onClick={()=>adopt(tip)}>
            {tip.question?'查看睡前方案':tip.hasScene?'选择场景或设备':'查看调整方案'}
          </button>}
          {adopt&&scene&&<button className="soft" disabled={busy} onClick={()=>adopt({...tip,question:null,title:scene.name})}>预览「{scene.name}」</button>}
          {id&&<button className="soft" disabled={busy} onClick={()=>openRule(id)}>查看关联自动化</button>}
          {adopt&&tip.draft&&v.role!=='member'&&<button className="soft" disabled={busy} onClick={()=>edit(tip.draft)}>设为定时联动</button>}
          {!adopt&&(tip.values||tip.question)&&<small>打开「问管家」查看方案</small>}
          <button className="soft" disabled={busy} onClick={()=>post('housekeeper/choices',{key:tip.key,action:'明天再看'})}>今天不再提醒</button>
        </div>
      </article>
    })}
    {deferred.map(tip=><div className="row deferred" key={tip.key}>
      <small>今天已推迟 · {tip.title}</small>
      <button className="soft" disabled={busy} onClick={()=>post('housekeeper/choices',{key:tip.key,action:'恢复'})}>恢复提醒</button>
    </div>)}
  </section>
}

function progress(v:View,item:Sample,elapsed:number){
  const d=v.devices.find(d=>d.id===item.device&&d.room===item.room)
  if(!d||d.last?.id!==item.event||d.last.result!=='成功'||d.issue)return
  if(item.metric==='odor')return d.name+'已开启。家里没有异味传感器，请现场确认气味是否改善。'
  const {metric,before,direction,source}=item
  const sensor=v.devices.find(s=>s.id===source&&s.room===item.room&&!s.issue)
  const current=metric==='lux'?sensor?.values.lux:v.environment[item.room]?.[metric]?.value
  const label=locationName(v,item.room)+{air:'室温',humidity:'湿度',lux:'照度'}[metric]
  const unit={air:'℃',humidity:'%',lux:' lux'}[metric]
  if(typeof current!=='number')return label+'暂时没有可靠读数，无法判断变化。'
  const delta=(current-before)*direction
  const message=delta>0?'正在向预期方向变化':elapsed<60?'还在观察':delta===0?'暂未变化，建议检查设备和门窗':'变化与预期相反，请检查设备和门窗'
  return label+' '+before+unit+' → '+current+unit+'，'+message+'。'
}

export function Effects({v,tracking}:{v:View;tracking?:Tracking}){
  if(!tracking)return null
  const elapsed=v.clock.stamp-tracking.stamp
  if(elapsed<0||elapsed>900)return null
  const notes=[...new Set(tracking.observations.map(item=>progress(v,item,elapsed)).filter(Boolean))]
  if(!notes.length)return null
  return <section className="care-tip paper stack" aria-label="操作后的变化">
    <b><Sparkles size={18}/>操作后的变化</b>
    {notes.map(text=><p key={text}>{text}</p>)}
  </section>
}
