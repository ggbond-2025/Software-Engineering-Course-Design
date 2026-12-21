import { roles, type Props } from './model'

export function Members({v,post}:Props){
  const manage=v.role!=='member'
  return <section className="paper stack">
    <div className="row"><h2>家庭成员 · {v.members.length}</h2>
      {manage&&<button className="soft" onClick={()=>{if(!v.invite||confirm('旧邀请码将失效，继续吗？'))post('invite')}}>{v.invite?'更换邀请码':'生成邀请码'}</button>}</div>
    {manage&&v.invite&&<div><strong className="tracking-widest select-all">{v.invite.code}</strong><small>邀请码生成后 24 小时有效，移除成员时自动失效。</small></div>}
    {v.members.map(m=><div className="row" key={m.uid}>
      <span className="avatar">{m.username.slice(0,1)}</span>
      <div className="grow">{m.username}<small>{roles[m.role]}</small></div>
      {m.role!=='owner'&&v.role==='owner'&&<button className="soft" onClick={()=>post('members/'+m.uid,{action:m.role==='admin'?'member':'admin'})}>{m.role==='admin'?'设为普通成员':'设为管理员'}</button>}
      {manage&&m.role==='member'&&<button className="danger" onClick={()=>{if(confirm('移除 '+m.username+' 并使邀请码失效？'))post('members/'+m.uid,{action:'remove'})}}>移除</button>}
    </div>)}
  </section>
}
