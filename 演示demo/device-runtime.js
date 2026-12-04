'use strict';

const HabitatDevices = {
  now(plan) {
    return Date.now()+(plan.clockOffset||0);
  },
  find(plan,id) {
    return plan.furniture.find(item=>item.id===id);
  },
  link(plan,device) {
    if(plan.managedGateway){
      return plan.links[device.id]||{online:false,mode:'normal',history:[],holdUntil:0,confirmed:0};
    }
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
    if(plan.managedGateway)return false;
    const link=this.link(plan,device);
    if(!link.online||link.awaitingSnapshot&&!reconnect||report.seq<link.confirmed||(!reconnect&&report.seq===link.confirmed))return false;
    link.confirmed=report.seq;
    device.state={...report.values};
    device.report={source:report.source,at:report.at};
    link.history.push(report);
    if(link.history.length>100)link.history.shift();
    if(report.takeover&&plan.level===2)link.holdUntil=report.at+(holdSeconds??plan.policy.hold)*1000;
    return true;
  },
  apply(plan,device,values,source,actor=null,requestId=null,takeover=false,holdSeconds=null,deliver=true) {
    const link=this.link(plan,device),at=this.now(plan);
    const {feed,...patch}=values;
    const state={...link.current.values,...patch};
    if(Object.hasOwn(state,'open')&&Object.hasOwn(state,'locked')){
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
    if(!link.online&&takeover&&plan.level===2)link.offlineManual=true;
    if(deliver)this.report(plan,device,report,false,holdSeconds);
    return report;
  },
  snapshot(plan,device,reconnect=false) {
    const link=this.link(plan,device);
    const source=reconnect?'重连核实':'查询设备快照';
    const report={seq:link.current.seq,values:{...link.current.values},source,at:this.now(plan)};
    return this.report(plan,device,report,reconnect);
  },
  reconnect(plan,device,holdSeconds=plan.policy.hold) {
    if(plan.managedGateway)return false;
    const link=this.link(plan,device);
    link.online=true;link.awaitingSnapshot=true;
    link.connection=(link.connection||0)+1;
  },
  confirmConnection(plan,device,holdSeconds=plan.policy.hold){
    const link=this.link(plan,device);
    if(!link.online||!link.awaitingSnapshot)return false;
    if(!this.snapshot(plan,device,true))return false;
    link.awaitingSnapshot=false;
    if(link.offlineManual&&plan.level===2)link.holdUntil=device.report.at+holdSeconds*1000;
    delete link.offlineManual;return true;
  },
  queue(plan,device,request) {
    const previous=plan.commands.find(row=>row.id===request.id);
    if(previous&&previous.status!=='failed')return previous;
    const link=this.link(plan,device);
    const at=this.now(plan);
    const command=previous||{...request,deviceId:device.id,at,attempt:0,executions:0};
    if(link.awaitingSnapshot||!link.online)return {status:'denied',reason:'设备离线或等待本次连接快照，零下发。'};
    command.connection=link.connection||0;command.attempt++;
    command.status='pending';
    command.finishedAt=null;
    command.reason='等待设备回报';
    command.outcome=link.online?link.mode:'silent';
    command.due=at+(['silent','lost','delayed'].includes(command.outcome)?1600:450);
    link.mode='normal';
    if(previous)plan.commands.splice(plan.commands.indexOf(previous),1);
    plan.commands.push(command);
    return command;
  },
  settle(plan,command) {
    if(command.status!=='pending')return;
    const device=this.find(plan,command.deviceId);
    if(!device){
      command.status='denied';command.reason='设备已移除';command.finishedAt=this.now(plan);return;
    }
    const link=this.link(plan,device);
    if(link.awaitingSnapshot||(command.connection||0)!==(link.connection||0)){
      command.status='denied';command.reason='原连接已结束，零下发';
    }else if(!link.online||command.outcome==='silent'){
      command.status='timeout';command.reason='超时，结果未确认';
    }else if(command.outcome==='reject'){
      command.status='failed';command.reason='模拟器拒绝执行';
    }else{
      const deliver=command.outcome==='normal';
      const report=this.apply(plan,device,command.values,command.source,command.actor,command.id,command.takeover,command.holdSeconds,deliver);
      command.executions=(command.executions||0)+1;
      if(deliver){
        command.status='ok';command.reason='设备已确认';command.seq=report.seq;
      }else{
        command.receipt=report;
        command.status='timeout';command.reason='超时，结果未确认';
      }
    }
    if(command.status==='timeout')command.lastConfirmedAt=device.report.at;
    command.finishedAt=this.now(plan);
  },
  sceneTotals(run){
    const count=run.rows.filter(row=>row.status==='ok').length;
    if(run.rows.some(row=>row.status==='waiting'||row.status==='pending'))return 'running';
    if(count===run.rows.length&&count>0)return 'success';
    if(count>0)return 'partial';
    return 'incomplete';
  },
  updateSceneReceipts(run){
    let changed=false;
    let latest=run.finishedAt||0;
    for(const row of run.rows){
      if(!row.lateAt||!row.receiptSeq||!['timeout','pending'].includes(row.status))continue;
      row.status='ok';
      row.reason=(row.reason||'').replace('超时，结果未确认','').trim();
      latest=Math.max(latest,row.lateAt);
      changed=true;
    }
    if(!changed)return;
    if(run.finishedAt&&!run.firstSummary)run.firstSummary={status:run.status,at:run.finishedAt};
    run.status=this.sceneTotals(run);
    if(run.status!=='running')run.finishedAt=latest;
  },
  checkReceipt(plan,device,command,deliverLate=false) {
    const link=this.link(plan,device);
    if(command.status!=='timeout'||command.deviceId!==device.id)return;
    const at=this.now(plan);
    command.checkedAt=at;
    if(link.awaitingSnapshot||(command.connection||0)!==(link.connection||0)){command.reason='原连接已结束';return;}
    if(!link.online){command.reason='设备离线，原请求结果未确认';return;}
    let receipt=link.history.find(row=>row.requestId===command.id);
    if(deliverLate||command.outcome==='lost')receipt=command.receipt||receipt;
    if(receipt?.requestId!==command.id){
      this.snapshot(plan,device);
      command.reason='已核对当前快照，原请求仍未确认';
      return;
    }
    // A receipt can confirm an old request even after a newer device state arrived.
    this.report(plan,device,{...receipt,at,takeover:false});
    if(receipt.takeover&&plan.level===2&&link.confirmed===receipt.seq)
      link.holdUntil=Math.max(link.holdUntil,at+(command.holdSeconds??plan.policy.hold)*1000);
    command.status='ok';command.finishedAt=at;command.seq=receipt.seq;
    command.reason=deliverLate?'原请求的迟到回执已确认':'查到原请求成功回执，已确认';
    for(const run of plan.runs){
      const row=run.rows.find(item=>item.commandId===command.id);
      if(row){row.lateAt=at;row.receiptSeq=receipt.seq;this.updateSceneReceipts(run);}
    }
  },
};

