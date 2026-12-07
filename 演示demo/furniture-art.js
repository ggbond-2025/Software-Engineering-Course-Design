// Shared by the standalone Demo and the formal plan editor.
globalThis.HabitatFurnitureArt = (() => {
const catalog = {
  sofa:{name:'三人沙发',group:'客厅',size:[2.2,.92,.8],body:'#ccb99f'},
  floorLamp:{name:'智能落地灯',group:'照明',size:[.39,.39,1.58],body:'#dfab71',defaults:{power:true,brightness:55,kelvin:3000}},
  lamp:{name:'智能吸顶灯',group:'照明',size:[.48,.48,.1],body:'#fff5c5',defaults:{power:true,brightness:75,kelvin:4000}},
  doubleBed:{name:'双人床',group:'卧室',size:[1.8,2,.45],body:'#d4c4ae'},
  fridge:{name:'智能冰箱',group:'厨餐',size:[.72,.72,1.82],body:'#d1d8cd',defaults:{temperature:4,freezer:-18,eco:false}},
  curtain:{name:'电动窗帘窗纱',group:'客厅',size:[1.6,.22,2.4],body:'#d7b494',mount:'window',defaults:{curtain:100,sheer:100}},
  feeder:{name:'智能宠物喂食器',group:'宠物',size:[.34,.48,.32],body:'#dbc0a6',defaults:{portion:25}},
  tv:{name:'电视',group:'客厅',size:[1.45,.27,.87],body:'#777970',defaults:{power:false,volume:25}},
  riceCooker:{name:'电饭煲',group:'厨餐',size:[.32,.38,.28],body:'#dfd5bf',stack:true,defaults:{riceMode:'待机'}},
  cabinet:{name:'厨房橱柜',group:'厨餐',size:[1.65,.62,.87],body:'#dfcbab',surface:true},
  sideboard:{name:'矮边柜',group:'客厅',size:[.85,.42,.72],body:'#d0aa83',surface:true},
  desk:{name:'书桌',group:'书房',size:[1.2,.62,.74],body:'#dbc1a1',surface:true},
  night:{name:'智能小夜灯',group:'照明',size:[.25,.25,.17],body:'#ffebaa',stack:true,defaults:{power:false,brightness:22,kelvin:2400}},
  dining:{name:'餐桌',group:'厨餐',size:[1.55,.87,.75],body:'#ead6bf',surface:true},
  chair:{name:'椅子',group:'厨餐',size:[.47,.49,.82],body:'#c7cab2'},
  singleBed:{name:'单人床',group:'卧室',size:[1.2,1.8,.45],body:'#d8c7b3'},
  microwave:{name:'微波炉',group:'厨餐',size:[.5,.36,.29],body:'#b4b6ab',stack:true},
  speaker:{name:'智能音箱',group:'客厅',size:[.19,.19,.24],body:'#a6ab98',stack:true,defaults:{power:true,playing:false,volume:35}},
  coffeeTable:{name:'茶几',group:'客厅',size:[1.05,.58,.38],body:'#dcc29e',surface:true},
  armchair:{name:'单人扶手椅',group:'客厅',size:[.76,.79,.78],body:'#c2c9ad'},
  nightstand:{name:'床头柜',group:'卧室',size:[.44,.42,.49],body:'#d8b491',surface:true},
  vanity:{name:'浴室洗手台',group:'卫浴',size:[.68,.46,.84],body:'#ccc5ad'},
  washer:{name:'滚筒洗衣机',group:'卫浴',size:[.60,.63,.85],body:'#e5e1d4'},
  plant:{name:'盆栽绿植',group:'装饰',size:[.53,.48,.75],body:'#a4b48a'},
  sectional:{name:'L 形转角沙发',group:'客厅',size:[2.65,1.55,.82],body:'#cebaa5'},
  mediaConsole:{name:'电视柜',group:'客厅',size:[1.6,.40,.50],body:'#ccb190',surface:true},
  wardrobe:{name:'双门衣柜',group:'卧室',size:[1.2,.58,2.10],body:'#c7a989'},
  bookshelf:{name:'开放式书架',group:'书房',size:[.85,.32,1.76],body:'#cbb699'},
  shoeCabinet:{name:'玄关鞋柜',group:'玄关',size:[.9,.34,1],body:'#c8b396',surface:true},
  island:{name:'厨房岛台',group:'厨餐',size:[1.6,.85,.91],body:'#b6bda4',surface:true},
  barstool:{name:'吧凳',group:'厨餐',size:[.42,.42,.76],body:'#c7a27b'},
  bathtub:{name:'独立浴缸',group:'卫浴',size:[1.65,.75,.58],body:'#e3e7da'},
  toilet:{name:'马桶',group:'卫浴',size:[.40,.68,.76],body:'#e9e5d8'},
  rug:{name:'编织地毯',group:'装饰',size:[1.8,1.2,.015],body:'#d9b99d',floorLayer:true},
  robotVacuum:{name:'智能扫地机器人',group:'清洁',size:[.35,.35,.10],body:'#dbd8c9',defaults:{cleaning:false,suction:2}},
  airConditioner:{name:'智能立式空调',group:'环境',size:[.43,.38,1.79],body:'#d9dfd1',defaults:{power:false,roomTemperature:24,acMode:'制冷',fanSpeed:2}},
  purifier:{name:'智能空气净化器',group:'环境',size:[.31,.31,.62],body:'#d5dfd0',defaults:{power:true,fanSpeed:2}},
  liftDesk:{name:'电动升降桌',group:'书房',size:[1.35,.68,1.20],body:'#d9bc97',surface:true,defaults:{deskHeight:74}},
  recliner:{name:'电动躺椅',group:'客厅',size:[.84,1.40,1.02],body:'#c6af95',defaults:{recline:0,footrest:false}},
  smartDoor:{name:'智能电动门',group:'门窗',size:[.9,.13,2.1],body:'#d0ab8b',mount:'door',defaults:{open:false,locked:false}},
  readingLamp:{name:'阅读灯',group:'照明',size:[.24,.24,.43],body:'#ffebaa',art:'night',stack:true,defaults:{power:false,brightness:40,kelvin:4000}},
  exhaustFan:{name:'排风扇',group:'环境',size:[.36,.36,.18],body:'#d2d9d0',art:'purifier',automation:'ventilation',defaults:{power:false}},
  smartLock:{name:'智能门锁',group:'门窗',size:[.08,.05,.24],body:'#6f7269',mount:'door',defaults:{locked:false}},
};

function lampColor(kelvin) {
  const colors=[[255,166,82],[255,205,131],[255,237,192],[223,237,255],[192,220,255]];
  const index=Math.max(0,Math.min(3.999,(kelvin-2200)/1075));
  const from=colors[Math.floor(index)],to=colors[Math.ceil(index)];
  return from.map((v,i)=>Math.round(v+(to[i]-v)*(index%1))).join(',');
}

function paint(ctx,item,type,width,height,state=item.defaults||{}) {
  const w=width,h=height;
  const x=-w/2,y=-h/2;
  ctx.lineWidth=Math.min(1.4,Math.min(w,h)*.065);
  const ink='#766152';
  function box(a,b,c,d,fill=item.body,stroke=ink,r=.13) {
    if(c<=0||d<=0)return;
    ctx.beginPath();ctx.roundRect(x+a*w,y+b*h,c*w,d*h,Math.min(c*w,d*h)*r);
    if(fill){ctx.fillStyle=fill;ctx.fill();}
    if(stroke){ctx.strokeStyle=stroke;ctx.stroke();}
  }
  function line(a,b,c,d,color=ink) {
    ctx.beginPath();ctx.moveTo(x+a*w,y+b*h);ctx.lineTo(x+c*w,y+d*h);ctx.strokeStyle=color;ctx.stroke();
  }
  function circle(a,b,r,fill,stroke=ink) {
    ctx.beginPath();ctx.arc(x+a*w,y+b*h,Math.min(w,h)*r,0,Math.PI*2);
    ctx.fillStyle=fill;ctx.fill();if(stroke){ctx.strokeStyle=stroke;ctx.stroke();}
  }
  switch(item.art||type) {
    case 'sectional':
      box(.02,.08,.96,.56,item.body,'#8b705c');box(.02,.12,.34,.84,item.body,'#8b705c');
      box(.12,.24,.22,.62,'#e9dcc8','#a58b73');box(.37,.24,.28,.32,'#e9dcc8','#a58b73');
      box(.66,.24,.23,.32,'#e9dcc8','#a58b73');box(.03,.10,.09,.84);box(.90,.10,.08,.50);break;
    case 'mediaConsole':
      box(.03,.08,.94,.84,item.body,'#876b54');
      box(.10,.19,.8,.55,'#ede0c9','#a48a71');line(.36,.20,.36,.76);line(.64,.20,.64,.76);
      line(.13,.82,.29,.82);line(.71,.82,.87,.82);break;
    case 'wardrobe':
    case 'shoeCabinet':
      box(.02,.04,.96,.92,item.body,'#8b7255');box(.07,.13,.86,.68,'#e6d3b4','#a28b71');
      line(.50,.14,.50,.87);
      if(type==='shoeCabinet'){line(.09,.47,.91,.47);line(.24,.71,.35,.71);line(.65,.71,.76,.71);}
      else{line(.44,.62,.44,.83);line(.56,.62,.56,.83);}
      break;
    case 'bookshelf': {
      box(.03,.04,.94,.92,item.body,'#8d7258');box(.09,.12,.82,.75,'#f2e6d1','#a58d71');
      const spines=['#a16b53','#798b70','#bb946d','#989581'];
      for(let i=0;i<8;i++)box(.13+i*.093,.20,.07,i%2?.58:.48,spines[i%4],null);
      break;
    }
    case 'island':
      box(.02,.05,.96,.9,item.body,'#7b826d');box(.075,.13,.85,.70,'#f0ebde','#ada896');
      box(.18,.23,.27,.49,'#d9dfd4','#929b8f');circle(.31,.48,.055,'#828c7d',null);
      line(.10,.88,.90,.88,'#7b826d');break;
    case 'barstool':
      circle(.5,.5,.46,'#8c735c');circle(.5,.46,.37,item.body,'#927358');
      circle(.5,.46,.25,'#ddbb93','#ac8e70');break;
    case 'bathtub':
      box(.03,.02,.94,.96,item.body,'#879081',.45);
      box(.13,.14,.74,.72,'#f8f6eb','#a6ae9d',.45);
      box(.21,.23,.58,.54,'#e7ebe1','#b9c2b4',.45);circle(.73,.50,.05,'#8f9b8b',null);break;
    case 'toilet':
      box(.09,.04,.82,.27,item.body,'#8e8a7e');
      box(.14,.29,.72,.65,'#f8f6ec','#9f9c8e',.48);
      box(.28,.43,.44,.35,'#e0e5d9','#a0aca0',.46);circle(.67,.17,.06,'#919d90',null);break;
    case 'rug':
      box(.045,.07,.91,.86,item.body,'#ad8b70',.06);
      box(.11,.16,.78,.68,'#ecd6bb','#b99b80',.08);
      for(let i=1;i<=8;i++){
        const offset=.09+i*.09;
        line(offset,.02,offset,.10,'#b99b80');line(offset,.90,offset,.98,'#b99b80');
      }
      line(.17,.38,.83,.38,'#d1ac91');line(.17,.62,.83,.62,'#d1ac91');break;
    case 'robotVacuum':
      circle(.5,.5,.46,item.body,'#818174');
      circle(.50,.44,.29,'#eeeade','#a19c8b');
      circle(.58,.49,.12,state.cleaning?'#729663':'#a9a296',null);
      if(state.cleaning)circle(.32,.73,.04+state.suction*.018,'#729663',null);
      break;
    case 'airConditioner':
      box(.08,.06,.84,.88,item.body,'#778577',.25);
      box(.18,.18,.64,.42,'#eef0e6','#9ca694');
      for(let i=0;i<3;i++)line(.23,.30+i*.09,.77,.30+i*.09,'#869486');
      circle(.5,.74,.10,state.power?(state.acMode==='制热'?'#ca8956':'#739886'):'#b8b8a9',null);break;
    case 'purifier':
      box(.08,.08,.84,.84,item.body,'#748775',.32);
      circle(.5,.5,.31,'#f0f2e8','#9ba896');
      circle(.5,.5,.10+state.fanSpeed*.035,state.power?'#86a47e':'#b4baa9',null);break;
    case 'liftDesk': {
      box(.03,.08,.94,.84,item.body,'#95795f',.18);
      box(.08,.16,.84,.56,'#f1e0c8','#b09778',.14);
      const level=(state.deskHeight-70)/50;
      box(.73,.76,.17,.10,'#c8baa6',null);
      box(.735,.77,.16*level,.08,'#6c8662',null);break;
    }
    case 'recliner':
      box(.07,.05,.86,.64,item.body,'#8b7057',.2);
      box(.21,.27,.58,.34,'#eadccb','#a48b72',.23);
      box(.17,.09,.66,.13+state.recline/600,'#dcc2a6','#9f856a',.20);
      if(state.footrest)box(.21,.65,.58,.3,'#e5ccb1','#9f856a',.16);
      break;
    case 'sofa':
      box(0,.02,1,.96);box(.12,.12,.76,.66,'#eee4d3');
      for(let i=0;i<3;i++)box(.13+i*.25,.36,.24,.39,'#e1d3bd','#a58b6f');
      box(.01,.2,.13,.73);box(.86,.2,.13,.73);break;
    case 'singleBed':
    case 'doubleBed':
      box(.03,0,.94,1,'#e8dfcf','#877057');
      box(.06,.045,.88,.065,'#bfa88f','#877057');
      if(type==='doubleBed'){box(.12,.14,.35,.19,'#fff','#a08b73');box(.53,.14,.35,.19,'#fff','#a08b73');}
      else box(.17,.14,.66,.19,'#fff','#a08b73');
      box(.105,.37,.79,.57,item.body,'#a08b73');
      line(.105,.52,.895,.52,'#a08b73');break;
    case 'lamp':
    case 'night': {
      const tone=state.power?'rgb('+lampColor(state.kelvin)+')':'#e8e2d7';
      circle(.5,.5,.46,state.power?'#fffdf4':'#f6f1e8',state.power?'#b38b45':'#918374');
      circle(.5,.5,.30,tone,state.power?'#bea169':'#a99d8d');
      if(type==='night')circle(.5,.5,.12,'#fffdf2',null);
      break;
    }
    case 'floorLamp': {
      const tone=state.power?'rgb('+lampColor(state.kelvin)+')':'#e9dece';
      circle(.5,.54,.46,'#8a6c51','#704f37');
      circle(.5,.43,.38,tone,'#9d754f');
      circle(.5,.43,.14,state.power?'#fff7df':'#d4bfaa','#ad8b65');
      break;
    }
    case 'fridge':
      box(.03,.02,.94,.96,item.body,'#6a776b');box(.11,.1,.78,.50,'#e8ede3','#8b9888');
      box(.11,.65,.78,.25,'#d9e1d6','#8b9888');line(.75,.23,.75,.46,'#6a776b');line(.74,.70,.74,.84,'#6a776b');
      circle(.23,.22,.045,state.eco?'#6a925f':'#90927e',null);break;
    case 'curtain': {
      line(0,.15,1,.15, '#9e775b');
      const a=.5*(1-state.sheer/100)+.07,b=.5*(1-state.curtain/100)+.085;
      box(0,.27,a,.32,'#f7eadd','#c4a68a');box(1-a,.27,a,.32,'#f7eadd','#c4a68a');
      box(0,.47,b,.48,'#d3ad8e','#946e53');box(1-b,.47,b,.48,'#d3ad8e','#946e53');
      for(let i=1;i<=2;i++){line(b*i/3,.54,b*i/3,.89,'#b68d71');line(1-b*i/3,.54,1-b*i/3,.89,'#b68d71');}
      break;
    }
    case 'feeder':
      box(.08,.03,.84,.61,item.body,'#936e50',.25);box(.18,.12,.64,.35,'#ecd7c0','#af8a69',.3);
      circle(.5,.75,.31,'#fcf4e7','#936e50');circle(.5,.75,.20,state.total?'#bd8158':'#ecdfcd',null);break;
    case 'tv':
      box(.19,.36,.62,.58,'#cbc8b9','#858578');box(.02,.08,.96,.4,state.power?'#81a2a7':'#71746a','#505348');line(.11,.19,.89,.19,'#a7aa9a');break;
    case 'riceCooker':
      box(.09,.04,.82,.91,item.body,ink,.32);circle(.5,.4,.29,'#eee6d3');
      box(.31,.7,.38,.13,state.riceMode==='煮饭'?'#b65d39':'#71836d',ink);break;
    case 'cabinet':
      box(.02,.04,.96,.92,item.body,'#917355');box(.08,.13,.84,.63,'#f6ead5','#a08b6e');
      line(.5,.14,.5,.95,'#a58e70');line(.13,.85,.38,.85,'#917355');line(.63,.85,.86,.85,'#917355');break;
    case 'sideboard':
    case 'nightstand':
      box(.03,.04,.94,.92,item.body,'#917052');
      box(.075,.11,.85,.64,'#ead4b7','#a68b71');
      line(.07,.75,.93,.75,'#9a795b');
      if(type==='sideboard')line(.5,.12,.5,.76,'#ac8a6a');
      line(.38,.86,.62,.86,'#8b6749');break;
    case 'coffeeTable':
      box(.03,.06,.94,.88,item.body,'#947252',.44);
      box(.09,.14,.82,.72,'#eedcc2','#b79b78',.42);
      line(.25,.34,.67,.34,'#cfb591');line(.39,.65,.76,.65,'#cfb591');break;
    case 'armchair':
      box(.04,.04,.92,.92,item.body,'#777a61',.24);
      box(.20,.25,.60,.64,'#e3e4d2','#92977b',.20);
      box(.05,.27,.17,.61,'#b8bea1','#777a61');box(.78,.27,.17,.61,'#b8bea1','#777a61');break;
    case 'vanity':
      box(.03,.04,.94,.88,item.body,'#857762');
      box(.12,.13,.76,.62,'#f9f4e8','#a59a85',.3);
      box(.25,.28,.50,.39,'#e2e5d9','#a6ab99',.45);
      line(.5,.17,.5,.32,'#7f8376');circle(.5,.51,.04,'#9ca090',null);break;
    case 'washer':
      box(.04,.04,.92,.92,item.body,'#817c70');
      box(.13,.11,.74,.15,'#f3eee4','#aaa296');
      circle(.5,.57,.29,'#afbbb0','#717d72');circle(.5,.57,.20,'#dbe4d9','#849487');
      circle(.77,.18,.043,'#7c897b',null);break;
    case 'plant':
      circle(.5,.55,.37,'#bf8c68','#8d6a50');
      circle(.5,.52,.28,'#746650',null);
      for(let i=0;i<6;i++){
        const angle=i*Math.PI/3;
        circle(.5+Math.cos(angle)*.23,.48+Math.sin(angle)*.23,i%2?.17:.21,i%2?'#a5b48a':'#7c946c','#647a54');
      }
      circle(.49,.49,.16,'#bdc8a3','#7b9168');break;
    case 'desk':
    case 'dining':
      box(.03,.04,.94,.92,item.body,'#907457',.18);
      box(.08,.13,.84,.72,'#f3e5d3','#ac9170',.18);
      line(.17,.25,.79,.25,'#d8bfa0');line(.24,.67,.86,.67,'#d8bfa0');break;
    case 'chair':
      box(.08,.05,.84,.90,item.body);box(.19,.22,.62,.63,'#eef0e4','#898f73');line(.08,.22,.92,.22);break;
    case 'microwave':
      box(.03,.06,.94,.88,'#dedfd4','#6b7165');box(.1,.18,.59,.65,'#93998c','#6b7165');box(.74,.22,.15,.21,'#f0f0e5','#6b7165');circle(.82,.66,.09,'#efeee4','#6b7165');break;
    case 'speaker':
      circle(.5,.5,.46,item.body,'#747b63');circle(.5,.5,.32,'#d1d5c4','#879077');
      circle(.5,.5,.09,state.power&&state.playing?'#6c9a61':'#747c66',null);break;
    case 'smartDoor':
      box(.02,.16,.96,.69,state.locked?'#bd8e6c':item.body,'#8b634a');circle(.88,.5,.18,'#fff',null);break;
    case 'smartLock':
      box(.07,.05,.55,.9,item.body,'#4b504a');circle(.35,.26,.10,state.locked?'#f4bd89':'#b4dab5');
      box(.32,.47,.61,.15,'#d9cebb','#665f53');break;
    case 'plain':
      box(.03,.04,.94,.92,item.body);box(.12,.14,.76,.72,'#e8d5b9','#a68a68');break;
  }
}

return { catalog, lampColor, paint };
})();
