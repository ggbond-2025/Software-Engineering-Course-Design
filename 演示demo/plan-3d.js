'use strict';

function createPlan3d(container, {select, showZoom, labelPosition, canControl}) {
  const renderer = new THREE.WebGLRenderer({alpha:true, antialias:true});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setClearColor(0xf7efe2, 0);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.shadowMap.autoUpdate = false;
  const canvas = renderer.domElement;
  canvas.tabIndex = 0;
  canvas.setAttribute('aria-label', '三维户型，拖动或按方向键旋转，使用滚轮或加减键缩放，点击家具查看');
  container.prepend(canvas);

  const scene = new THREE.Scene();
  const plan = new THREE.Group();
  scene.add(plan, new THREE.HemisphereLight(0xfffaf2, 0xc3b4a1, 1.65));
  const light = new THREE.DirectionalLight(0xfff4e6, 1.95);
  light.castShadow = true;
  light.shadow.mapSize.set(2048, 2048);
  light.shadow.bias = -.00025;
  light.shadow.normalBias = .012;
  light.shadow.intensity = .72;
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(1,1), new THREE.ShadowMaterial({opacity:.18}));
  ground.rotation.x = -Math.PI/2;
  ground.receiveShadow = true;
  scene.add(light, light.target, ground);
  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .01, 100);
  const ray = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  const center = new THREE.Vector3();
  const itemModels = new Map();
  const doors = new Map();
  const grain = finishTexture('wood');
  const weave = finishTexture('linen');
  const meters = .2;
  let size = 6, yaw = .56, pitch = .91, zoom = 1, width = 0, height = 0;
  let geometry = '', drag;

  function finishTexture(kind) {
    const paper = document.createElement('canvas');
    paper.width=256;paper.height=128;
    const ink=paper.getContext('2d');
    ink.fillStyle='#fffaf4';
    ink.fillRect(0,0,256,128);
    if (kind==='wood') {
      for (let row=0;row<64;row++) {
        const y=row*2, wave=Math.sin(row*.62)*2.4;
        ink.beginPath();ink.moveTo(-1,y);
        ink.bezierCurveTo(56,y+wave,78,y-wave*1.6,140,y);
        ink.quadraticCurveTo(192,y+wave,257,y);
        ink.strokeStyle=row%5===0?'#926f4852':'#ac8b6533';
        ink.lineWidth=row%4===0?1.35:.7;
        ink.stroke();
      }
    } else {
      ink.fillStyle='#826f5b21';
      for (let x=0;x<256;x+=3) ink.fillRect(x,0,.9,128);
      for (let y=0;y<128;y+=3) ink.fillRect(0,y,256,.8);
    }
    const texture=new THREE.CanvasTexture(paper);
    texture.colorSpace=THREE.SRGBColorSpace;
    texture.anisotropy=Math.min(4,renderer.capabilities.getMaxAnisotropy());
    return texture;
  }

  function solid(parent, geometry, x, y, z, color, extras) {
    const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({color, roughness:.78, ...extras}));
    mesh.position.set(x, y, z);
    mesh.castShadow = !extras?.transparent;
    mesh.receiveShadow = true;
    parent.add(mesh);
    return mesh;
  }

  function box(parent, x, y, z, wide, tall, deep, color, radius=0, extras) {
    const shape = radius ? new THREE.RoundedBoxGeometry(wide,tall,deep,2,radius) : new THREE.BoxGeometry(wide,tall,deep);
    return solid(parent,shape,x,y,z,color,extras);
  }

  function floor(room, name) {
    const xs = room.polygon.map(point=>point.x), zs = room.polygon.map(point=>point.y);
    const left = Math.min(...xs), top = Math.min(...zs);
    const w = Math.max(...xs) - left, h = Math.max(...zs) - top;
    const paper = document.createElement('canvas');
    const scale = Math.min(46, 1536 / Math.max(w,h));
    paper.width = Math.max(2, Math.ceil(w * scale));
    paper.height = Math.max(2, Math.ceil(h * scale));
    const ctx = paper.getContext('2d');
    ctx.scale(paper.width/w, paper.height/h);
    ctx.beginPath();
    for (const [i, point] of room.polygon.entries()) {
      if (i === 0) ctx.moveTo(point.x-left, point.y-top);
      else ctx.lineTo(point.x-left, point.y-top);
    }
    ctx.closePath();
    const tile = /厨|卫|浴|盥洗/.test(name);
    ctx.fillStyle = tile ? (/厨/.test(name) ? '#d6ccbb' : '#c6d3cd') : '#d8b88e';
    ctx.fill();
    ctx.clip();
    const strip = Math.max(tile ? 2.6 : 1.12, Math.max(w,h)/150);
    const span = tile ? strip : strip*6.4;
    ctx.strokeStyle = tile ? '#88877d65' : '#8b674e50';
    ctx.lineWidth = tile ? .065 : .035;
    for (let row=0; row*strip<h; row++) {
      const y = row*strip, offset = tile ? 0 : (row%3)*span/3;
      for (let col=0; col*span-offset<w; col++) {
        const x = col*span-offset;
        ctx.fillStyle = ['#fff8ed19','#8056340b','#fff8ed30','#80563414'][(row*3+col*7)%4];
        ctx.fillRect(x,y,span,strip);
        ctx.strokeRect(x,y,span,strip);
        if (!tile) {
          ctx.fillStyle = '#86644118';
          ctx.fillRect(x+span*.12,y+strip*.35,span*.54,.025);
          ctx.fillRect(x+span*.48,y+strip*.72,span*.42,.021);
        }
      }
    }
    const labelSize = Math.min(1.65, w / Math.max(name.length,1) * .86, h / 2);
    ctx.font = '650 '+labelSize+'px "Microsoft YaHei", sans-serif';
    ctx.textAlign = 'center';ctx.textBaseline = 'middle';
    ctx.fillStyle = '#64574a';
    const label = labelPosition(room,name);
    ctx.fillText(name, label.x-left, label.y-top);
    const map = new THREE.CanvasTexture(paper);
    map.colorSpace = THREE.SRGBColorSpace;
    map.anisotropy = Math.min(4,renderer.capabilities.getMaxAnisotropy());
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w*meters, h*meters), new THREE.MeshStandardMaterial({map, roughness:.95, alphaTest:.45}));
    mesh.receiveShadow = true;
    mesh.rotation.x = -Math.PI/2;
    mesh.position.set((left+w/2)*meters, .015, (top+h/2)*meters);
    plan.add(mesh);
  }

  function wallMesh(wall, openings) {
    const dx = (wall.b.x-wall.a.x)*meters, dz = (wall.b.y-wall.a.y)*meters;
    const length = Math.hypot(dx,dz), height = .86, depth = .16;
    const group = new THREE.Group();
    group.position.set(wall.a.x*meters, 0, wall.a.y*meters);
    group.rotation.y = -Math.atan2(dz,dx);
    plan.add(group);
    function segment(start,end) {
      if (end-start < .001) return;
      const mid = (start+end)/2, span = end-start;
      box(group,mid,height/2,0,span,height,depth,0xeadfcd);
      box(group,mid,height+.015,0,span,.03,depth+.016,0xf9f1e2,.007);
      box(group,mid,.064,0,span,.095,depth+.02,0xc7af92);
    }
    box(group,length/2,-.085,0,length+.015,.17,depth+.025,0xa58c73);
    let start = 0;
    for (const opening of openings) {
      const span = opening.width*meters, mid = opening.t*length;
      const left = mid-span/2, right = mid+span/2;
      segment(start,left);
      box(group,left+.018,height/2,0,.036,height,depth+.025,0xac8766);
      box(group,right-.018,height/2,0,.036,height,depth+.025,0xac8766);
      if (opening.type === 'window') {
        box(group,mid,.17,0,span,.34,depth,0xf0e4d0);
        box(group,mid,.35,0,span,.045,depth+.06,0xc2ac91);
        box(group,mid,.60,0,span-.05,.46,.025,0xabccd0,0,{transparent:true,opacity:.46,depthWrite:false,roughness:.19});
        box(group,mid,.84,0,span,.036,depth+.02,0xac8766);
        box(group,mid,.60,0,.035,.47,.05,0xac8766);
      } else {
        const side = opening.side < 0 ? -1 : 1;
        const door = new THREE.Group();
        door.position.x = side < 0 ? right : left;
        door.userData.closedAngle = side < 0 ? Math.PI : 0;
        door.rotation.y = door.userData.closedAngle-.95;
        doors.set(opening.id,door);
        group.add(door);
        box(door,span/2,.39,0,span-.04,.77,.048,0xbf9874,.012);
        box(door,span/2,.39,0,span*.79,.62,.054,0xcaab89,.012,{map:grain});
        box(door,span-.11,.49,side*.044,.10,.028,.042,0x64584b,.009);
      }
      start = right;
    }
    segment(start,length);
  }

  function furnitureMesh(f, item, items, catalog, opening) {
    const door = doors.get(f.openingId);
    if (door && (item.art || f.type)==='smartDoor') {
      door.userData.id=f.id;
      door.userData.label=f.name || item.name;
      itemModels.set(f.id,door);
      return;
    }
    const model = new THREE.Group();
    const [w,d,h] = item.size;
    const kind = item.art || f.type;
    const host = catalog[items.get(f.hostId)?.type];
    model.position.set(f.x*meters,.032+(host?.size[2] || 0),f.y*meters);
    model.rotation.y = -f.angle;
    model.userData = {id:f.id, label:f.name || item.name};
    itemModels.set(f.id,model);
    plan.add(model);
    // 各部件使用家具宽、高、深的比例，自定义模板改尺寸时同步缩放。
    const timber = 0xa78362, walnut = 0x745b48, linen = 0xeee3d1, sage = 0x899d8f;
    const metal = 0x646e69, porcelain = 0xf2eee2;
    function part(x,y,z,width,height,depth,color=item.body,radius=0,map) {
      return box(model,x*w,y*h,z*d,width*w,height*h,depth*d,color,radius,map?{map}:undefined);
    }
    function round(x,y,z,top,bottom,height,color) {
      const radius = Math.min(w,d)/2;
      return solid(model,new THREE.CylinderGeometry(top*radius,bottom*radius,height*h,24),x*w,y*h,z*d,color);
    }
    function oval(x,y,z,width,height,depth,color) {
      const mesh = solid(model,new THREE.SphereGeometry(1,20,12),x*w,y*h,z*d,color);
      mesh.scale.set(width*w/2,height*h/2,depth*d/2);
      return mesh;
    }
    function legs(height, width, depth, front=-.36) {
      for (const x of [-.39,.39]) {
        for (const z of [front,.36]) part(x,height/2,z,width,height,depth,walnut,.009);
      }
    }

    if (['sofa','sectional','armchair','recliner'].includes(kind)) {
      const seats = kind==='sofa' || kind==='sectional' ? 3 : 1;
      const mainDepth = kind==='sectional' ? .62 : 1;
      const back = .49;
      legs(.17,.055,.07,back-mainDepth*.85);
      if (kind==='sectional') part(-.26,.085,-.39,.055,.17,.07,walnut,.009);
      part(0,.25,back-mainDepth*.5,.96,.22,mainDepth,item.body,.065,weave);
      for (let i=0; i<seats; i++) {
        const x = -.37+(i+.5)*.74/seats;
        const depth = kind==='sectional' && i===0 ? 1 : mainDepth;
        if (depth>mainDepth) part(x,.25,-.21,.74/seats,.22,.55,item.body,.045,weave);
        part(x,.43,back-depth*.57,.72/seats,.23,depth*.83,linen,.075,weave);
        part(x,.72,back-mainDepth*.11,.73/seats,.53,mainDepth*.23,item.body,.075,weave).rotation.x = .08;
      }
      for (const side of [-1,1]) part(side*.438,.47,back-mainDepth*.50,.12,.44,mainDepth*.95,item.body,.055,weave);
      const cushion = part(-.23,.68,back-mainDepth*.32,seats>1 ? .17 : .38,.39,.16,sage,.075,weave);
      cushion.rotation.set(.23,0,-.19);
      if (seats>1) part(.24,.64,back-mainDepth*.31,.16,.31,.17,0xbf8c70,.065,weave).rotation.set(.26,0,.16);
    } else if (kind==='singleBed' || kind==='doubleBed') {
      const double = kind==='doubleBed', quilt = double ? 0x97a697 : 0xa9bbc2;
      part(0,.25,0,.96,.46,.97,timber,.035);
      part(0,.79,-.465,1,1.48,.075,walnut,.045,grain);
      part(0,.95,-.43,.95,1.02,.05,item.body,.048,weave);
      part(0,.63,0,.97,.44,.91,linen,.09);
      part(0,.83,.14,.99,.28,.67,quilt,.068,weave);
      part(0,.96,-.135,.98,.12,.11,0xdbded0,.027);
      part(0,.975,.30,.96,.045,.15,double?0xb69a79:0x7c9195,.012,weave);
      for (const z of [.25,.265]) part(0,1.0,z,.94,.009,.005,0xd8c9b4);
      const pillowCenters = double ? [-.23,.23] : [0];
      for (const x of pillowCenters) part(x,.98,-.305,double ? .41 : .65,.25,.18,porcelain,.07);
    } else if (['desk','dining','coffeeTable','liftDesk'].includes(kind)) {
      const coffee = kind==='coffeeTable';
      legs(.89,coffee ? .07 : .052,.078);
      part(0,.87,0,.86,.10,.77,timber,.012);
      part(0,.954,0,1,.092,1,item.body,coffee ? .06 : .028,grain);
      if (coffee) part(0,.25,0,.86,.075,.78,walnut,.023);
      if (kind==='desk') {
        part(.21,.75,-.03,.39,.24,.72,item.body,.015);
        part(.21,.76,.34,.13,.025,.025,walnut,.005);
      }
    } else if (kind==='chair' || kind==='barstool') {
      const seat = kind==='chair' ? .51 : .86;
      legs(seat,.095,.095);
      part(0,seat+.04,0,.98,.11,.94,item.body,.04);
      if (kind==='chair') {
        for (const side of [-1,1]) part(side*.37,.72,-.39,.085,.49,.085,timber);
        part(0,.86,-.395,.96,.26,.12,item.body,.034);
      }
    } else if (kind==='bookshelf') {
      for (const side of [-1,1]) part(side*.47,.5,0,.06,1,1,timber);
      for (let i=0;i<=4;i++) part(0,.03+i*.235,0,.90,.044,.98,item.body);
      const spines = [0x728982,0xb58065,0xe1d3ae,0x64777d,0xa79a80];
      for (let shelf=0;shelf<4;shelf++) {
        for (let i=0;i<4;i++) {
          const height=.125+((i+shelf)%3)*.025, x=(shelf%2 ? .04 : -.38)+i*.095;
          part(x,.052+shelf*.235+height/2,.025,.081,height,.71,spines[(i+shelf)%5],.004);
        }
      }
    } else if (['cabinet','island','sideboard','nightstand','mediaConsole','wardrobe','shoeCabinet','vanity'].includes(kind)) {
      part(0,.065,0,.88,.13,.84,walnut);
      part(0,.53,0,.96,.87,.91,item.body,.022);
      const bays = kind==='cabinet' || kind==='mediaConsole' ? 3 : 2;
      for (let i=0;i<bays;i++) {
        const x=(i+.5)/bays-.5;
        part(x,.53,.455,.92/bays,.77,.055,kind==='vanity'?sage:item.body,.012,grain);
        part(x,.79,.49,.24/bays,.025,.036,metal,.006);
      }
      const stone = ['vanity','island','cabinet'].includes(kind);
      part(0,.968,0,1,.064,1,stone?porcelain:timber,.018);
      if (kind==='vanity' || kind==='island') {
        const x = kind==='island' ? -.22 : 0;
        oval(x,1,0,.68,.19,.67,porcelain);
        oval(x,1.07,.02,.52,.045,.49,0xaebcb4);
        oval(x,1.09,.04,.08,.008,.08,metal);
        round(x,1.1,-.32,.07,.07,.21,metal);
        part(x,1.20,-.23,.045,.036,.23,metal,.009);
      }
    } else if (kind==='fridge') {
      part(0,.5,-.02,.98,.99,.93,0x87948e,.039);
      for (const [y,height] of [[.19,.35],[.69,.60]]) {
        part(0,y,.44,.965,height,.12,item.body,.026);
        part(-.34,y,.507,.043,height*.45,.035,metal,.007);
      }
      part(.17,.79,.505,.29,.075,.012,0x4d6058,.008);
    } else if (item.automation==='ventilation') {
      part(0,.37,0,1,.71,1,item.body,.025);
      round(0,.74,0,.88,.88,.09,metal);
      for(let i=0;i<5;i++) {
        const angle=i*Math.PI*2/5;
        oval(Math.sin(angle)*.215,.80,Math.cos(angle)*.215,.23,.13,.42,0xabb9ac).rotation.y=angle+.4;
      }
      round(0,.84,0,.25,.25,.12,porcelain);
    } else if (kind==='airConditioner' || kind==='purifier') {
      part(0,.49,0,.94,.95,.90,item.body,.095);
      part(0,.048,0,.97,.085,.96,metal,.025);
      part(0,.78,.435,.68,.25,.066,metal,.022);
      for (let i=0;i<5;i++) part(0,.70+i*.038,.47,.59,.013,.04,0xbac9bf,.004);
      part(0,.59,.455,.26,.047,.035,0x546960,.01);
      round(0,.968,0,.59,.59,.018,metal);
    } else if (kind==='riceCooker') {
      round(0,.43,0,.92,.79,.76,item.body);
      oval(0,.81,0,.92,.25,.82,walnut);
      part(0,.955,0,.42,.085,.13,metal,.014);
      part(0,.51,.427,.51,.21,.06,0x65736d,.016);
    } else if (kind==='lamp' || kind==='night' || kind==='floorLamp') {
      const ceiling = kind==='lamp';
      if (ceiling) {
        model.position.y=1.36;
        const rim=round(0,.45,0,1,1,.45,0xae9675);
        rim.castShadow=false;
        const diffuser=oval(0,.65,0,.94,.48,.94,porcelain);
        diffuser.userData.bulb=true;
        diffuser.castShadow=false;
        const underside=round(0,.23,0,.95,.9,.16,linen);
        underside.userData.bulb=true;
        underside.castShadow=false;
      } else {
        round(0,.05,0,.72,.84,.1,metal);
        round(0,.44,0,.075,.10,.79,walnut);
        round(0,.84,0,.60,1,.30,linen).userData.bulb=true;
        round(0,.992,0,.54,.54,.015,0xcebea6);
      }
    } else if (item.mount==='window') {
      const span = opening ? opening.width*meters : w;
      box(model,0,.99,0,span*1.04,.032,.045,walnut,.01);
      for (const layer of ['sheer','curtain']) for (const side of [-1,1]) {
        const sheer=layer==='sheer';
        const fold = new THREE.PlaneGeometry(1,sheer ? .79 : .86,32,1);
        const vertices = fold.attributes.position;
        for (let i=0;i<vertices.count;i++) vertices.setZ(i,Math.cos(vertices.getX(i)*Math.PI*12)*.035);
        fold.computeVertexNormals();
        const fabric = solid(model,fold,0,.54,sheer?-.06:.025,sheer?porcelain:item.body,
          {side:THREE.DoubleSide,map:weave,transparent:sheer,opacity:sheer ? .58 : 1,depthWrite:!sheer});
        fabric.userData.curtainSide=side;
        fabric.userData.layer=layer;
        fabric.userData.span=span;
      }
    } else if (kind==='smartLock') {
      if (door) {
        door.add(model);
        model.position.set(opening.width*meters*.80,0,.045);
        model.rotation.y=0;
      }
      part(0,2.2,0,1,1,1,item.body,.015);
      part(0,2.43,.52,.62,.31,.13,0x343e39,.007);
      part(.4,2.15,.58,1.3,.11,.48,timber,.007);
    } else if (kind==='tv') {
      part(0,.565,0,1,.85,.27,0x484d49,.018);
      part(0,.57,.139,.966,.78,.028,0x2b383d,.011);
      part(0,.112,0,.078,.16,.26,metal,.009);
      part(0,.043,0,.55,.078,.87,metal,.014);
    } else if (kind==='plant') {
      round(0,.18,0,.66,.46,.36,0xb68368);
      round(0,.36,0,.62,.62,.025,walnut);
      for (let i=0;i<9;i++) {
        const angle=i*2.4;
        const leaf=oval(Math.sin(angle)*.22,.57+i%3*.10,Math.cos(angle)*.22,.22,.47,.17,i%2?sage:0x68846f);
        leaf.rotation.set(Math.cos(angle)*.6,0,-Math.sin(angle)*.6);
      }
    } else if (kind==='washer' || kind==='microwave') {
      part(0,.5,0,1,1,.96,item.body,.03);
      if (kind==='washer') {
        oval(0,.44,.458,.78,.59,.16,metal);
        oval(0,.44,.515,.60,.44,.09,0x62777a);
      } else part(-.08,.5,.48,.70,.72,.054,0x435452,.012);
      part(.29,.86,.482,.27,.095,.03,metal,.008);
    } else if (kind==='robotVacuum' || kind==='speaker') {
      round(0,.5,0,.97,1,.93,item.body);
      round(0,.96,0,.74,.74,.045,metal);
    } else if (kind==='bathtub') {
      part(0,.23,0,.76,.44,.69,porcelain,.10);
      oval(0,.53,0,.99,.87,1,porcelain);
      oval(0,.91,0,.76,.10,.79,0xc8d5d0);
    } else if (kind==='toilet') {
      part(0,.23,0,.64,.44,.69,porcelain,.10);
      oval(0,.45,.10,.99,.49,.76,porcelain);
      oval(0,.64,.13,.76,.10,.55,0xc8d5d0);
      part(0,.73,-.36,.91,.53,.28,porcelain,.046);
    } else if (kind==='feeder') {
      part(0,.1,0,.94,.19,.99,item.body,.04);
      part(0,.54,-.17,.85,.90,.58,item.body,.055);
      oval(0,.20,.24,.71,.20,.41,metal);
      oval(0,.27,.24,.54,.07,.28,walnut);
    } else if (kind==='rug') {
      part(0,.46,0,1,.92,1,item.body,.006,weave);
      for (const z of [-.43,.43]) part(0,.96,z,.97,.07,.019,walnut);
    } else {
      part(0,.5,0,1,1,1,item.body,.025);
    }
  }

  function clear() {
    plan.traverse(function(node) {
      if (!node.isMesh) return;
      node.geometry.dispose();
      const map=node.material.map;
      if (map && map!==grain && map!==weave) map.dispose();
      node.material.dispose();
    });
    plan.clear();itemModels.clear();doors.clear();
  }

  function update(model, rooms, catalog, itemId, showLights) {
    const items = model.furniture.filter(item=>item.placed!==false && (showLights || (catalog[item.type].art || item.type)!=='lamp'));
    const key = JSON.stringify([model.walls,model.openings,model.roomNames,model.templates,
      items.map(f=>[f.id,f.name,f.type,f.x,f.y,f.angle,f.hostId,f.openingId])]);
    if (key !== geometry) {
      geometry = key;clear();
      for (const [i, room] of rooms.entries()) floor(room,model.roomNames[room.key] || '房间 '+(i+1));
      const openings = new Map(), byWall = new Map();
      for (const opening of model.openings) {
        openings.set(opening.id,opening);
        if (!byWall.has(opening.wallId)) byWall.set(opening.wallId,[]);
        byWall.get(opening.wallId).push(opening);
      }
      for (const wall of model.walls) wallMesh(wall,(byWall.get(wall.id) || []).sort((a,b)=>a.t-b.t));
      const byId = new Map(items.map(item=>[item.id,item]));
      for (const f of items) furnitureMesh(f,catalog[f.type],byId,catalog,openings.get(f.openingId));
      const points = model.walls.flatMap(wall=>[wall.a,wall.b]);
      for (const f of items) {
        const [wide,deep] = catalog[f.type].size;
        const radius = Math.hypot(wide,deep)/(meters*2);
        points.push({x:f.x-radius,y:f.y-radius},{x:f.x+radius,y:f.y+radius});
      }
      const xs=points.map(point=>point.x), zs=points.map(point=>point.y);
      if (!points.length) {center.set(0,0,0);size=6;}
      else {
        const left=Math.min(...xs),right=Math.max(...xs),top=Math.min(...zs),bottom=Math.max(...zs);
        center.set((left+right)*meters/2,.62,(top+bottom)*meters/2);
        size=Math.max(1.6,Math.hypot(right-left,bottom-top)*meters*.49);
      }
      ground.position.set(center.x,-.174,center.z);
      ground.scale.setScalar(size*6);
      light.position.set(center.x-size*.70, size*1.9+4, center.z+size*.85);
      light.target.position.copy(center);
      const extent = size*1.32+2;
      Object.assign(light.shadow.camera,{left:-extent,right:extent,top:extent,bottom:-extent,far:size*5+15});
      light.shadow.camera.updateProjectionMatrix();
      renderer.shadowMap.needsUpdate=true;
    }
    for (const f of items) {
      const active = f.id === itemId;
      const visible = canControl(f);
      const door = doors.get(f.openingId);
      if (door) {
        const opened = !visible || f.state.open===true;
        const angle = door.userData.closedAngle-(opened ? .95 : 0);
        if (door.rotation.y!==angle) {
          door.rotation.y=angle;
          renderer.shadowMap.needsUpdate=true;
        }
      }
      itemModels.get(f.id).traverse(function(node) {
        if (!node.isMesh) return;
        const bulb = node.userData.bulb;
        if (node.userData.curtainSide) {
          const span=node.userData.span;
          const open=visible ? f.state[node.userData.layer] : 100;
          const gathered=node.userData.layer==='sheer' ? .33 : .38;
          const width=span*(.5-gathered*open/100);
          const x=node.userData.curtainSide*(span-width)/2;
          if (node.scale.x!==width || node.position.x!==x) {
            node.scale.x=width;
            node.position.x=x;
            renderer.shadowMap.needsUpdate=true;
          }
        }
        const lit = bulb && visible && f.state.power;
        if (bulb) node.material.color.setHex(lit ? 0xfff2d7 : 0xd7d1c5);
        node.material.emissive.setHex(active ? 0xb44b29 : 0xffbc6a);
        node.material.emissiveIntensity = active ? .47 : (lit ? .25+.58*f.state.brightness/100 : 0);
      });
    }
    draw();
  }

  function draw() {
    const w = container.clientWidth, h = container.clientHeight;
    if (!w || !h) return;
    if (width!==w || height!==h) {width=w;height=h;renderer.setSize(w,h,false);}
    const ratio = w/h, edge = size/zoom;
    camera.left=-edge*Math.max(1,ratio);camera.right=-camera.left;
    camera.top=edge/Math.min(1,ratio);camera.bottom=-camera.top;
    const distance = size*2+3;
    camera.position.set(center.x+Math.sin(yaw)*Math.cos(pitch)*distance,center.y+Math.sin(pitch)*distance,center.z+Math.cos(yaw)*Math.cos(pitch)*distance);
    camera.far=distance+size*3;
    camera.lookAt(center);camera.updateProjectionMatrix();
    renderer.render(scene,camera);
    showZoom(Math.round(zoom*100));
  }

  function pick(event) {
    const rect = canvas.getBoundingClientRect();
    pointer.set((event.clientX-rect.left)/rect.width*2-1,1-(event.clientY-rect.top)/rect.height*2);
    ray.setFromCamera(pointer,camera);
    const hit = ray.intersectObjects([...itemModels.values()],true)[0];
    return hit?.object.parent.userData;
  }

  function magnify(factor) {zoom=Math.max(.55,Math.min(3.5,zoom*factor));draw();}
  function reset() {yaw=.56;pitch=.91;zoom=1;draw();}
  canvas.addEventListener('pointerdown', function(event) {
    if (event.button !== 0 || drag) return;
    drag={id:event.pointerId,x:event.clientX,y:event.clientY,yaw,pitch,moved:false};
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener('pointermove', function(event) {
    if (!drag) {
      const item = pick(event);
      canvas.toggleAttribute('data-picking',Boolean(item));
      canvas.title=item?.label || '';
      return;
    }
    if (event.pointerId !== drag.id) return;
    const dx=event.clientX-drag.x,dy=event.clientY-drag.y;
    if (Math.hypot(dx,dy)>4) drag.moved=true;
    if (!drag.moved) return;
    yaw=drag.yaw-dx*.009;pitch=Math.max(.25,Math.min(1.48,drag.pitch+dy*.009));draw();
  });
  canvas.addEventListener('pointerup', function(event) {
    if (event.pointerId !== drag?.id) return;
    const moved=drag.moved;drag=null;
    if (!moved) {const hit=pick(event);if (hit) select(hit.id);}
  });
  canvas.addEventListener('lostpointercapture', function(){drag=null;});
  canvas.addEventListener('wheel', function(event){event.preventDefault();magnify(event.deltaY<0?1.12:1/1.12);},{passive:false});
  canvas.addEventListener('keydown', function(event) {
    if (event.key === '+' || event.key === '=') magnify(1.2);
    else if (event.key === '-') magnify(1/1.2);
    else if (event.key === 'ArrowLeft') yaw+=.15;
    else if (event.key === 'ArrowRight') yaw-=.15;
    else if (event.key === 'ArrowUp') pitch=Math.min(1.48,pitch+.11);
    else if (event.key === 'ArrowDown') pitch=Math.max(.25,pitch-.11);
    else return;
    event.preventDefault();draw();
  });
  return {update,magnify,reset};
}
