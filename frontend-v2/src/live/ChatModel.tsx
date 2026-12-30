import {useEffect,useState} from 'react'
import {Settings2} from 'lucide-react'
import {request} from '../auth'
import {Modal} from '../ui'

type Status={provider:string; model:string; builtin:boolean; defaults:Record<string,string>}
export function ChatModel({path,disabled,onChange}:{path:string;disabled:boolean;onChange:()=>void}){
  const [current,setCurrent]=useState<Status>()
  const [open,setOpen]=useState(false)
  const [provider,choose]=useState('default')
  const [model,setModel]=useState('')
  const [error,fail]=useState('')
  const [busy,setBusy]=useState(false)
  useEffect(()=>{
    let active=true
    request<Status>(path+'model').then(data=>{if(active)setCurrent(data)})
      .catch(e=>{if(active)fail(e.message)})
    return ()=>{active=false}
  },[path])
  const builtin=current?.builtin?'内置本地模型':'本机规则'
  const label=current?.provider==='default'?builtin:current?.provider+' · '+current?.model
  const cloud=provider!=='default'&&provider!=='Ollama'
  return <div className="row">
    <small role="status">{current?'对话模型 · '+label:error||'正在读取模型设置'}</small>
    <button className="soft flex items-center gap-2" disabled={disabled||!current} onClick={()=>{
      choose(current!.provider);setModel(current!.model);fail('');setOpen(true)
    }}><Settings2 size={16}/>模型设置</button>
    {open&&current&&<Modal title="对话模型" close={()=>{if(!busy)setOpen(false)}}>
      <form className="stack" autoComplete="off" onSubmit={async e=>{
        e.preventDefault()
        if(busy)return
        const fields=new FormData(e.currentTarget)
        setBusy(true);fail('')
        try{
          const result=await request<Status>(path+'model','POST',{provider,model,key:fields.get('key')||''},26000)
          setCurrent(result);onChange();setOpen(false)
        }catch(err){fail((err as Error).message)}finally{setBusy(false)}
      }}>
        <label>模型服务<select disabled={busy} value={provider} onChange={e=>{
          choose(e.target.value);setModel(current.defaults[e.target.value]||'');fail('')
        }}>
          <option value="default">{builtin}（默认）</option>
          {Object.keys(current.defaults).map(name=><option key={name} value={name}>{name==='Ollama'?'Ollama（本地）':name}</option>)}
        </select></label>
        {provider!=='default'&&<label>模型名称<input disabled={busy} value={model} required onChange={e=>setModel(e.target.value)}/></label>}
        {cloud&&<label>API Key<input key={provider} disabled={busy} type="password" autoComplete="new-password" name="key" required placeholder="粘贴服务商提供的密钥"/></label>}
        <small>{cloud?'发送问题时，所选服务商可能收到问题、最近三轮对话和相关家庭读数。测试仅发送“只回复 OK”，可能产生少量费用。':provider==='Ollama'?'请先启动本机 Ollama（端口 11434），填写已安装的模型名称。':'恢复默认会清除本次配置。未加载内置模型时使用本机规则。'}</small>
        <small>仅对当前登录会话和家庭有效，退出登录或重启服务后清除。切换时将清空本页对话。</small>
        {error&&<p role="alert">{error}</p>}
        <button className="accent" disabled={busy}>{busy?'正在连接…':provider==='default'?'恢复默认':'测试并启用'}</button>
      </form>
    </Modal>}
  </div>
}
