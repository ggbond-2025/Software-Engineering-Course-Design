'use strict';

function climateDecision(weather, reading, state, fixedTarget) {
  const data=reading||{};
  const shown='室内 '+(data.temperature??'缺失')+' ℃，室外 '+(weather.outdoor??'缺失')+' ℃，湿度 '+(data.humidity??'缺失')+'%';
  if(weather.season==='spring'||weather.season==='autumn'){
    return {reason:(weather.season==='spring'?'春季':'秋季')+' · '+shown+'。过渡季优先考虑自然通风，保留空调状态。'};
  }
  const missing=[];
  if(data.temperature==null)missing.push('室内温度');
  if(weather.outdoor==null)missing.push('室外温度');
  if(data.humidity==null)missing.push('相对湿度');
  if(missing.length)return {reason:'缺少'+missing.join('、')+'，暂停本次温控。'};
  const heating=weather.season==='winter';
  const base=heating?20:27;
  let target=fixedTarget??base;
  const adjustments=[];
  function adjust(condition, amount, explanation){
    if(!condition)return;
    target+=amount;
    adjustments.push(explanation+(amount<0?' −':' +')+Math.abs(amount)+' ℃');
  }
  if(fixedTarget===null){
    if(heating){
      adjust(data.temperature<=15,1,'室内较冷');
      adjust(weather.outdoor<=3,1,'室外较冷');
      adjust(data.humidity<=45,-1,'湿度较低');
    }else{
      adjust(data.temperature>=30,-1,'室温偏高');
      adjust(weather.outdoor>=34,1,'室外较热');
      adjust(data.humidity>=70,-1,'湿度偏高');
    }
  }
  target=Math.max(heating?18:24,Math.min(heating?22:28,target));
  const start=target+(heating?-1:1);
  let power=state.power;
  if(heating&&data.temperature<=start||!heating&&data.temperature>=start)power=true;
  if(heating&&data.temperature>=target||!heating&&data.temperature<=target)power=false;
  const inBand=heating?data.temperature>start&&data.temperature<target:data.temperature<start&&data.temperature>target;
  const basis=fixedTarget===null?'基准 '+base+' ℃'+(adjustments.length?'，'+adjustments.join('，'):''):'固定当轮目标 '+fixedTarget+' ℃';
  return {values:{power,acMode:heating?'制热':'制冷',roomTemperature:target},
    reason:(heating?'冬季':'夏季')+' · '+shown+'。'+basis+'，目标 '+target+' ℃。'+
    (heating?'≤':'≥')+start+' ℃ 启动，'+(heating?'≥':'≤')+target+' ℃ 停止。'+
    (inBand?'处于缓冲区，保持':'本次决策')+(power?'开启。':'关闭。')};
}
