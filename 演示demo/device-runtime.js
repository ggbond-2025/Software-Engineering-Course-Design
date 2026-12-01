'use strict';

const HabitatDevices = {
  now(plan) {
    return Date.now()+(plan.clockOffset||0);
  },
  find(plan,id) {
    return plan.furniture.find(item=>item.id===id);
  },
  link(plan,device) {
    if(!Object.hasOwn(plan.links,device.id)){
      const at=device.report?.at||this.now(plan);
      const initial={seq:1,at,values:{...device.state},source:device.report?.source||'接入核实'};
      plan.links[device.id]={online:true,mode:'normal',current:initial,previous:null,
        confirmed:1,holdUntil:0,history:[initial]};
      device.report={at,source:initial.source};
    }
    return plan.links[device.id];
  },
  report(plan,device,report,reconnect=false,holdSeconds=null) {
    const link=this.link(plan,device);
    if(!link.online||report.seq<link.confirmed||(!reconnect&&report.seq===link.confirmed))return false;
    link.confirmed=report.seq;
    device.state={...report.values};
    device.report={source:report.source,at:report.at};
    link.history.push(report);
    if(link.history.length>100)link.history.shift();
    if(report.takeover&&plan.level===2)link.holdUntil=report.at+(holdSeconds??plan.policy.hold)*1000;
    return true;
  },
  apply(plan,device,values,source,actor=null,requestId=null,takeover=false,holdSeconds=null) {
    const link=this.link(plan,device),at=this.now(plan);
    const {feed,...patch}=values;
    const state={...link.current.values,...patch};
    if(device.type==='smartDoor'){
      if(patch.open)state.locked=false;
      if(state.locked)state.open=false;
    }
    if(feed){
      state.total=(state.total||0)+state.portion;
      state.lastFeed=state.portion;
      state.lastAt=at;
    }
    const report={seq:link.current.seq+1,at,values:state,patch:values,source,actor,requestId,takeover};
    link.previous=link.current;
    link.current=report;
    this.report(plan,device,report,false,holdSeconds);
    return report;
  },
  reconnect(plan,device) {
    const link=this.link(plan,device);
    link.online=true;
    const report={...link.current,source:'重连核实',at:this.now(plan),actor:null,requestId:null,takeover:false};
    this.report(plan,device,report,true);
  },
  queue(plan,device,request) {
    const previous=plan.commands.find(row=>row.id===request.id);
    if(previous&&['pending','ok'].includes(previous.status))return previous;
    const link=this.link(plan,device);
    const at=this.now(plan);
    const command=previous||{...request,deviceId:device.id,at,attempt:0};
    command.attempt++;
    command.status='pending';
    command.finishedAt=null;
    command.reason='等待设备回报';
    command.outcome=link.online?link.mode:'silent';
    command.due=at+(command.outcome==='silent'?1600:220);
    link.mode='normal';
    if(!previous)plan.commands.push(command);
    return command;
  },
  settle(plan,command) {
    const device=this.find(plan,command.deviceId);
    if(!device){
      command.status='denied';command.reason='设备已移除';command.finishedAt=this.now(plan);return;
    }
    const link=this.link(plan,device);
    if(!link.online||command.outcome==='silent'){
      command.status='timeout';command.reason='超时，结果未确认';
    }else if(command.outcome==='reject'){
      command.status='failed';command.reason='模拟器拒绝执行';
    }else{
      const report=this.apply(plan,device,command.values,command.source,command.actor,command.id,command.takeover,command.holdSeconds);
      command.status='ok';
      command.reason='设备已确认';
      command.seq=report.seq;
    }
    command.finishedAt=this.now(plan);
  },
};

