'use strict';

function familySample(catalog, roomsFromWalls, pointInside, sceneAppearance) {
  const walls = [];
  function wall(id, x1, y1, x2, y2) {
    walls.push({id, a:{x:x1,y:y1}, b:{x:x2,y:y2}});
  }
  wall('north',-30,-25,30,-25);
  wall('east',30,-25,30,25);
  wall('south',30,25,-30,25);
  wall('west',-30,25,-30,-25);
  wall('hall',-30,-5,30,-5);
  wall('master-side',-8,-25,-8,-5);
  wall('study-side',11,-25,11,-5);
  wall('service-hall',6,1,30,1);
  wall('kitchen-side',6,1,6,25);
  wall('bath-side',20,1,20,25);

  const openings = [];
  function opening(id, type, wallId, t, width, side=1) {
    const w = walls.find(row => row.id === wallId);
    const dx = w.b.x-w.a.x, dy = w.b.y-w.a.y;
    const pose = {x:w.a.x+t*dx,y:w.a.y+t*dy,angle:Math.atan2(dy,dx)+(side<0?Math.PI:0)};
    openings.push({id,type,wallId,t,width,side});
    return pose;
  }
  const entry = opening('entry-door','door','south',.69,4.5);
  const study = opening('study-door','door','hall',.78,4.5,-1);
  opening('master-door','door','hall',.29,4.5,-1);
  opening('child-door','door','hall',.57,4.5,-1);
  opening('kitchen-door','door','service-hall',.27,4.5);
  opening('bath-door','door','service-hall',.79,4.5);
  const childWindow = opening('child-window','window','north',.52,9);
  const livingWindow = opening('living-window','window','west',.32,12);
  opening('master-window','window','north',.17,9);
  opening('study-window','window','north',.84,9);
  opening('kitchen-window','window','south',.28,7);

  const furniture = [];
  function item(id,type,name,x,y,values={},extra={}) {
    furniture.push({id,type,name,x,y,angle:0,hostId:null,state:{...catalog[type].defaults,...values},...extra});
  }
  item('living-light','lamp','客厅吸顶灯',-10,9,{power:false});
  item('living-floor-lamp','floorLamp','客厅落地灯',-26,2,{power:false});
  item('living-tv','tv','客厅电视',1,14,{power:true},{angle:Math.PI/2});
  item('living-ac','airConditioner','客厅空调',1,22);
  item('living-curtain','curtain','客厅窗帘',livingWindow.x+1,livingWindow.y,{}, {angle:livingWindow.angle,openingId:'living-window'});
  item('living-sofa','sofa','客厅沙发',-20,13,{}, {angle:Math.PI/2});
  item('living-table','coffeeTable','客厅茶几',-13,13,{}, {angle:Math.PI/2});
  item('living-dining','dining','餐桌',-4,5);
  item('hall-cabinet','shoeCabinet','玄关鞋柜',-21,23);
  item('master-bed','doubleBed','主卧双人床',-21,-16);
  item('master-light','lamp','主卧灯',-17,-12,{power:true});
  item('master-ac','airConditioner','主卧空调',-11,-22);
  item('child-bed','singleBed','儿童房单人床',6,-16);
  item('child-desk','desk','儿童房书桌',-4,-19);
  item('child-light','readingLamp','儿童房阅读灯',-3,-18,{power:false,brightness:40},{hostId:'child-desk'});
  item('child-curtain','curtain','儿童房窗帘',childWindow.x,childWindow.y+1,{}, {angle:childWindow.angle,openingId:'child-window'});
  item('study-desk','desk','书房书桌',22,-20);
  item('study-light','lamp','书房灯',21,-13,{power:true});
  item('study-bookshelf','bookshelf','书房书架',27,-13,{}, {angle:Math.PI/2});
  item('kitchen-light','lamp','厨房灯',13,13,{power:true});
  item('fridge','fridge','厨房冰箱',17,20);
  item('kitchen-cabinet','cabinet','厨房橱柜',9,16,{}, {angle:Math.PI/2});
  item('rice-cooker','riceCooker','厨房电饭煲',9,15,{riceMode:'煮饭'},{hostId:'kitchen-cabinet'});
  item('bath-light','lamp','卫生间灯',25,13);
  item('bath-fan','exhaustFan','卫生间排风扇',27,22);
  item('bath-vanity','vanity','卫生间洗手台',25,5);
  item('entry-lock','smartLock','入户门锁',entry.x,entry.y,{}, {angle:entry.angle,openingId:'entry-door'});
  item('study-lock','smartLock','书房门锁',study.x,study.y,{}, {angle:study.angle,openingId:'study-door'});

  const rooms = roomsFromWalls(walls);
  const roomNames = {};
  const occupancy = {};
  const coordinates = [['主卧',-20,-15,'empty'],['儿童房',0,-15,'occupied'],['书房',20,-15,'occupied'],
    ['客厅',-15,10,'occupied'],['厨房',12,10,'empty'],['卫生间',25,10,'empty']];
  let childRoom;
  for (const [name,x,y,presence] of coordinates) {
    const room = rooms.find(row => pointInside({x,y},row.polygon));
    roomNames[room.key] = name;
    occupancy[room.key] = presence;
    if (name==='儿童房') childRoom=room.key;
  }

  function scene(id,name,iconId,entries,onlyVacant=false) {
    return {id,name,...sceneAppearance(iconId),entries,onlyVacant,enabled:true};
  }
  const scenes = [
    scene('after-school','放学回家','guest',[{id:'living-light',values:{power:true}},{id:'child-light',values:{power:true}}]),
    scene('personal-away','个人离家','work',[{id:'master-light',values:{power:false}},{id:'living-light',values:{power:false}}],true),
    scene('family-away','全家离家','away',[{id:'entry-lock',values:{locked:true}}]),
    scene('child-sleep','儿童睡眠','sleep',[{id:'child-curtain',values:{curtain:0,sheer:0}},{id:'child-light',values:{power:true,brightness:20}}]),
    scene('parents-home','家长回家','wake',[{id:'living-light',values:{power:true}},{id:'master-ac',values:{},climate:true}]),
  ];
  return {walls, openings, furniture, roomNames, occupancy, scenes, activeScene:null,
    access:{child:{rooms:[childRoom],devices:[],scenes:['after-school','child-sleep']},relative:{rooms:[],devices:[],scenes:[]}}};
}
