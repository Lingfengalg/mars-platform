const $ = id => document.getElementById(id);
const canvas = $('screen'), ctx = canvas.getContext('2d');
const bytes = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
const colors = ['#dbe2e6','#1b4756','#a1cee0','#23977f','#9671ad','#cf4947','#e5ad57'];
const names = {front:'正面', front_left:'左前', front_right:'右前', right:'右侧', rear:'背面', rear_left:'左后', left:'左侧', high:'上方'};
const name = f => names[f.view] || f.view;
const key = n => '#'+String(n).padStart(2,'0');
const pc = (x,n) => n ? (100*x/n).toFixed(1)+'%' : '—';
const batchId=new URLSearchParams(location.search).get('batch');
let data, index=0, selected=0, mode='id', hits;
function add(parent, tag, text, onClick) {
  const el=document.createElement(tag);
  el.textContent=text;
  if(onClick) el.onclick=onClick;
  parent.append(el);
  return el;
}
function select(id) {selected=id; draw();}
function change(i) {index=i; draw();}
function note(text) {
  $('status').textContent=text;
  $('status').hidden=!text;
}
function pin(x,y,id,ghost=false) {
  const label=key(id);
  const active=selected===id;
  ctx.font='bold 10px system-ui';
  const w=ctx.measureText(label).width+10;
  x=Math.min(Math.max(w/2,x),data.width-w/2);
  y=Math.max(10,Math.min(data.height-10,y));
  ctx.fillStyle=ghost?'#933e16':active?'#006675':'#0b2c39d9';
  ctx.beginPath(); ctx.roundRect(x-w/2,y-8,w,16,4); ctx.fill();
  ctx.fillStyle='white'; ctx.textAlign='center'; ctx.fillText(label,x,y+3.5);
  hits.push({x,y,id});
}
function photo(f) {
  const w=data.width,h=data.height;
  canvas.width=w*2; canvas.height=h*2;
  ctx.scale(2,2);
  ctx.drawImage(f.img,0,0,w,h);
  hits=[];
  if(mode==='raw') return;
  const overlay=document.createElement('canvas');
  overlay.width=w; overlay.height=h;
  const pen=overlay.getContext('2d'), image=pen.createImageData(w,h);
  const totals=new Map();
  for(let i=0;i<f.ids.length;i++) {
    const id=f.ids[i];
    if(!id)continue;
    if(!totals.has(id)) totals.set(id,[0,0,0]);
    const t=totals.get(id);
    t[0]+=i%w; t[1]+=Math.floor(i/w); t[2]++;
    const edge=f.ids[i-1]!==id||f.ids[i+1]!==id||f.ids[i-w]!==id||f.ids[i+w]!==id;
    if(edge) image.data.set(id===selected?[3,250,237,255]:[255,255,255,160],4*i);
    else if(id===selected)image.data.set([0,238,227,48],4*i);
  }
  let hidden;
  if($('ghost').checked && f.ghosts[selected]) {
    const ix=new Uint32Array(bytes(f.ghosts[selected]).buffer);
    let x=0,y=0;
    for(const i of ix) {
      x+=i%w; y+=Math.floor(i/w);
      image.data.set((i%w+Math.floor(i/w))%5<2?[255,240,191,250]:[229,99,31,212],4*i);
    }
    hidden=[x/ix.length,y/ix.length];
  }
  pen.putImageData(image,0,0);
  ctx.drawImage(overlay,0,0);
  for(const [id,[x,y,n]] of totals) if(n>=100 && id!==selected) pin(x/n,y/n,id);
  if(totals.has(selected)){
    const [x,y,n]=totals.get(selected);
    pin(x/n,y/n,selected);
  } else if(hidden) pin(...hidden,selected,true);
}
let azimuth=-.38, elevation=.53, dragging;
function orbit(){
  const points=data.samples,[w,d,h]=data.calibration.extent_mm;
  canvas.width=960;canvas.height=640;
  const c=Math.cos(azimuth),s=Math.sin(azimuth),a=Math.cos(elevation),b=Math.sin(elevation);
  const scale=Math.min(880/Math.hypot(w,d),580/(h*a+Math.hypot(w,d)*b));
  const buffer=ctx.createImageData(960,640),z=new Float32Array(960*640).fill(-Infinity);
  for(let i=0;i<points.byteLength;i+=9){
    const x=points.getUint16(i,true)-w/2,y=points.getUint16(i+2,true)-d/2,t=points.getUint16(i+4,true)-h*.43;
    const forward=x*s+y*c;
    const px=Math.round(480+(x*c-y*s)*scale),py=Math.round(320-(forward*b+t*a)*scale);
    if(px<0||px>=957||py<0||py>=637)continue;
    const depth=t*b-forward*a;
    for(let j=0;j<3;j++)for(let k=0;k<3;k++){
      const p=(py+j)*960+px+k;
      if(depth<=z[p])continue;
      z[p]=depth;
      for(let channel=0;channel<3;channel++)buffer.data[4*p+channel]=points.getUint8(i+6+channel);
      buffer.data[4*p+3]=255;
    }
  }
  const pixels=new Uint32Array(buffer.data.buffer);
  for(let i=0;i<z.length;i++)if(z[i]===-Infinity)pixels[i]=0xff1f2311;
  ctx.putImageData(buffer,0,0);
}
canvas.onpointerdown=e=>{
  if(mode!=='cloud')return;
  canvas.setPointerCapture(e.pointerId);dragging=[e.clientX,e.clientY];
};
canvas.onpointermove=e=>{
  if(!dragging||mode!=='cloud')return;
  azimuth+=(e.clientX-dragging[0])*.008;
  elevation=Math.max(.01,Math.min(1.56,elevation+(e.clientY-dragging[1])*.008));
  dragging=[e.clientX,e.clientY];orbit();
};
canvas.onlostpointercapture=()=>{dragging=null;};
function slice(f){
  const [w,h]=data.shape,z=Number($('height').value);
  const scale=Math.max(1,Math.floor(1100/Math.max(w,h)));
  canvas.width=w*scale;canvas.height=h*scale;
  const cells=$('single').checked?f.one:data.grid;
  $('z').textContent=`${+((z+.5)*data.cell_mm).toFixed(2)} mm`;
  for(let y=0;y<h;y++)for(let x=0;x<w;x++){
    const i=(z*h+y)*w+x;
    ctx.fillStyle=colors[cells[i]];
    ctx.fillRect(x*scale,(h-y-1)*scale,scale,scale);
    if(selected && f.shadowAt[i]===selected){
      ctx.fillStyle='#fff';ctx.fillRect(x*scale+scale*.4,(h-y-.6)*scale,Math.max(1,scale*.22),Math.max(1,scale*.22));
    }
  }
}
function sidebar(f) {
  for(const b of $('choices').children){
    const n=Number(b.dataset.id);
    b.setAttribute('aria-pressed',n===selected);
    b.classList.toggle('faint',!f.visible.includes(n));
  }
  const a=$('target'), b=$('relations'), c=$('space');
  a.replaceChildren(); b.replaceChildren(); c.replaceChildren();
  const t=data.tracks.find(r=>r.id===selected);
  if(t){
    const title=add(a,'h2',key(t.id)+' · '+(t.category||t.hint));
    add(title,'em',t.observations[index]?'本视角可见':f.ghosts[t.id]?'本视角被遮挡':'本视角无证据');
    add(a,'p',`${t.views} 个视角 · ${t.points.toLocaleString()} 个核心采样点。观测跨度约 ${t.observed_span_mm.join(' × ')} mm，不是完整尺寸。`);
    if(t.category)add(a,'p','类别推测来自 '+t.category_views+' 个机位 · '+t.hint+'，需核实名称。');
    if(t.category_conflict)add(a,'p','不同机位的识别类别不一致。');
    if(t.flags.length)add(a,'p','视角不足、片段太小或掩码冲突，需人工核对身份。');
    if(index!==t.best)add(a,'button','切到可见面积最大的视角 · '+name(data.frames[t.best])+' ›',()=>change(t.best)).className='link';
    const show=(label,ids)=>{
      if(!ids.length)return;
      add(b,'h3',label); for(const id of ids)add(b,'button',key(id),()=>select(id));
    };
    const fronts=f.edges.filter(e=>e.back===selected);
    const backs=f.edges.filter(e=>e.front===selected);
    show('挡住它的物品',fronts.map(e=>e.front));
    show('被它挡住的物品',backs.map(e=>e.back));
    if(!fronts.length&&!backs.length)add(b,'p','这个角度没有足够证据确认前后关系。');
    if(fronts.length)add(b,'p',`与 ${key(fronts[0].front)} 的观测面沿光轴相差约 ${fronts[0].surface_delta_mm} mm，不能当作可用间隙。`);
    for(const pair of data.levels)if([pair.top,pair.base].includes(selected))add(b,'p',`${key(pair.top)} 可能叠在 ${key(pair.base)} 上，交界高度约 ${pair.level_mm} mm。承重待核对。`);
  } else add(a,'p','没有可靠的分件线索。请核对采集边界、置信与视角。');
  add(c,'h3','这个机位看不到的后方');
  const counts=f.behind,n=counts.reduce((x,y)=>x+y,0);
  if(n){
    const meter=add(c,'div',''); meter.className='meter';
    for(const k of [3,1,2,4,6,5]){
      const el=add(meter,'span',''); el.style.width=pc(counts[k],n);el.style.background=colors[k];
      el.title=`${data.states[k]} ${pc(counts[k],n)}`;
    }
    add(c,'p',`共 ${n.toLocaleString()} 格。合并视角后，${pc(counts[3],n)} 有多向通视证据，${pc(counts[1],n)} 测到表面，余下 ${pc(n-counts[3]-counts[1],n)} 不确定。`);
    if(f.other!=null)add(c,'button','交叉核对 · '+name(data.frames[f.other])+' ›',()=>change(f.other)).className='link';
  }else add(c,'p','没有测到可分析的遮挡范围。');
}
function draw(){
  if(!data)return;
  const f=data.frames[index],map=mode==='map';
  for(const b of $('modes').children)b.setAttribute('aria-pressed',b.dataset.mode===mode);
  [...$('views').children].forEach((b,i)=>b.setAttribute('aria-pressed',i===index));
  $('slice').hidden=$('singleControl').hidden=!map;
  $('ghostControl').hidden=mode!=='id';
  $('viewTitle').textContent=map?`俯视 · 每格 ${data.cell_mm} mm`:`${name(f)} · 可见 ${f.visible.length} 件`;
  $('caption').textContent=map?'白点标出当前选中物品背后的区域。切片不是可放置区域。':
    mode==='raw'?'拍摄输入，不叠加身份或推断轮廓。':'点击物品或右侧编号。青色是选中轮廓，橙色纹理是从其他视角观测后投回的点，虚线编号表示本机位未分出。';
  const cloud=mode==='cloud';
  canvas.style.touchAction=cloud?'none':'auto';
  canvas.style.cursor=cloud?'grab':'crosshair';
  if(cloud){
    $('viewTitle').textContent='融合点云 · '+(data.samples.byteLength/9).toLocaleString()+' 个采样点';
    $('caption').textContent='拖动旋转。点仅表示估计的可见表面，缺点不代表空位。右侧遮挡关系按所选照片显示。';
    orbit();
  }else if(map)slice(f);else photo(f);
  sidebar(f);
}
function init(d,example){
  data=d;index=0;mode='id';
  const f=d.frames[0];
  selected=f.edges.find(e=>!f.visible.includes(e.back))?.back||d.tracks[0]?.id||0;
  $('source').textContent=`${example?'合成混叠示例':'本机采集包'} · ${d.frames.length} 个视角 · ${d.input==='rgbd'?'RGB-D 自动分件':'使用局部掩码'}`;
  $('orbit').hidden=!d.cloud;
  if(d.cloud)d.samples=new DataView(bytes(d.cloud).buffer);
  if(d.calibration){
    $('source').textContent=d.method+' · '+d.frames.length+' 个机位';
    $('help').querySelector('summary').textContent='本次自动标定与判读方法';
    const q=d.calibration;
    $('help').querySelector('p').textContent='A4 参照机位：'+q.views.join('、')+'。纸中心最大离散 '+q.center_spread_mm+' mm，分析窗口 '+q.extent_mm.join(' × ')+' mm。深度来自模型估计，高度未经独立验证，背面可能缺失。';
  }
  $('total').textContent=d.tracks.length+' 个候选';
  $('height').max=d.shape[2]-1;$('height').value=Math.floor(d.shape[2]*.22);
  $('reset').hidden=example;
  $('views').replaceChildren();$('choices').replaceChildren();$('legend').replaceChildren();
  d.frames.forEach((frame,i)=>{
    const el=add($('views'),'button',name(frame),()=>change(i));
    el.prepend(frame.img);el.title=name(frame);
  });
  for(const t of d.tracks){
    const el=add($('choices'),'button',key(t.id)+(t.category?' '+t.category:''),()=>select(t.id));
    el.dataset.id=t.id;el.title=t.hint;
    const chip=document.createElement('i');chip.style.background=`rgb(${t.rgb.join(',')})`;el.prepend(chip);
  }
  d.states.forEach((s,i)=>{
    const el=add($('legend'),'span',s),chip=document.createElement('i');
    chip.style.background=colors[i];el.prepend(chip);
  });
  document.querySelector('main').hidden=false;
  note(d.alignment_warning?'跨视角观测矛盾过多，已停用多向通视判定，请复核位姿或是否有物品移动。':d.calibration?'A4 平面标定 · 高度未经独立验算。缺失的背面仍未知，识别结果需复核。':'');
  draw();
}
async function load(file){
  if(batchId){$('back').textContent='‹ 返回采集';document.querySelector('nav').hidden=true;}
  $('open').disabled=$('reset').disabled=true;
  note('正在逐视角分件，核对遮挡与通视范围…');
  try {
    if(file && file.size>36*1024*1024) throw new Error('采集包不能超过 36 MiB。');
    const res=batchId?await fetch('/api/result/'+encodeURIComponent(batchId)+'/report',{
      headers:{Authorization:'Bearer '+sessionStorage.getItem('mars-pair')}
    }):await fetch('/api/occlusion/'+(file?'inspect':'example'),file?
      {method:'POST',body:file,headers:{'Content-Type':'application/octet-stream'}}:{});
    if(!res.ok)throw new Error((await res.json()).detail);
    const d=await res.json();d.grid=bytes(d.cells);
    await Promise.all(d.frames.map(async f=>{
      f.ids=bytes(f.labels);f.one=bytes(f.single);f.shadowAt=bytes(f.shadow);
      f.img=new Image();f.img.src='data:image/jpeg;base64,'+f.photo;f.img.alt='';
      await f.img.decode();
    }));
    init(d,!file&&!batchId);
  } catch(err){note('未能分析：'+err.message);}
  finally {$('open').disabled=$('reset').disabled=false;}
}
canvas.onclick=e=>{
  if(mode==='map'||mode==='cloud'||!data)return;
  const r=canvas.getBoundingClientRect(),scale=Math.min(r.width/data.width,r.height/data.height);
  const x=(e.clientX-r.left-r.width/2)/scale+data.width/2,y=(e.clientY-r.top-r.height/2)/scale+data.height/2;
  if(x<0||y<0||x>=data.width||y>=data.height)return;
  const id=hits.findLast(p=>Math.abs(p.x-x)<14&&Math.abs(p.y-y)<9)?.id||data.frames[index].ids[Math.floor(y)*data.width+Math.floor(x)];
  if(id){mode='id';select(id);}
};
for(const b of $('modes').children)b.onclick=()=>{mode=b.dataset.mode;draw();};
$('ghost').onchange=$('single').onchange=$('height').oninput=draw;
$('file').onchange=e=>{const file=e.target.files[0];if(file)load(file);e.target.value='';};
$('open').onclick=()=>$('file').click();
$('reset').onclick=()=>load();
if(!batchId && document.referrer.startsWith(location.origin+'/') && history.length>1)$('back').onclick=e=>{e.preventDefault();history.back();};
load();
