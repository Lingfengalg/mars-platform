const $ = id => document.getElementById(id);
let token, current, busy=false, queue=[], timer, version=0;
const desktop=location.hostname==='127.0.0.1';
const steps = ['upload','decode','reconstruct','calibrate','segment','occlusion','done'];
const titles = ['传输原图','检查方向和重复照片','正在重建三维场景','核对 A4 和工作平面','识别物品与跨视角编号','推算遮挡和未知空间','分析完成'];
function error(text){ $('error').textContent=text; }

async function api(path,method='GET',body) {
  const response=await fetch('/api/'+path,{method,body,headers:{Authorization:'Bearer '+token}});
  if(!response.ok){
    const problem=await response.json().catch(()=>({}));
    throw new Error(problem.detail||'连接异常，请检查 Wi-Fi 后重试。');
  }
  return response;
}
function display(b) {
  current=b;
  const idle=b.stage==='idle', done=b.stage==='done', failed=b.stage==='failed';
  $('capture').hidden=!idle;
  $('progress').hidden=idle;
  if(idle)return;
  const i=steps.indexOf(b.stage);
  $('title').textContent=failed?'本批需要复核':titles[i];
  $('meter').hidden=failed;
  $('meter').value=i===0?b.received/b.count:i;
  $('tip').textContent=failed?b.message:done?'已处理 '+b.count+' 张照片。查看分件、三维点云和空间切片。':
    i===0?'已接收 '+b.received+' / '+b.count+' 张。上传时请保持页面打开。':'远端节点正在处理，请稍候。可在本页或配对电脑查看结果。';
  $('download').hidden=$('review').hidden=!done;
  $('review').href='/static/occlusion.html?batch='+b.id;
  $('clear').hidden=busy||!(failed||done||i===0);
}
async function poll(){
  if(busy)return;
  const serial=version;
  try{
    const b=await (await api('status')).json();
    if(serial===version)display(b);
  }catch(e){error(e.message);}
  finally{if(serial===version)timer=setTimeout(poll,2000);}
}
function render(){
  const box=$('thumbs');box.replaceChildren();
  queue.forEach(({url},i)=>{
    const b=document.createElement('button'),image=new Image(),badge=document.createElement('span');
    image.src=url;image.alt='照片 '+(i+1);
    image.onerror=()=>image.hidden=true;
    b.title='移除第 '+(i+1)+' 张';badge.textContent=(i+1)+' ×';
    b.append(image,badge);
    b.onclick=()=>{URL.revokeObjectURL(url);queue.splice(i,1);render();};
    box.append(b);
  });
  $('summary').textContent='已选 '+queue.length+' 张 · '+(queue.length<4?'至少 4 张':'点缩略图可移除');
  $('start').disabled=busy||queue.length<4;
}
function pick(input){
  error('');
  let total=queue.reduce((n,q)=>n+q.file.size,0);
  for(const file of input.files){
    if(queue.length>=12||!file.size||file.size>24*1024**2||total+file.size>144*1024**2){
      error('部分照片未加入：最多 12 张，单张不超过 24 MiB，整批不超过 144 MiB。');break;
    }
    queue.push({file,url:URL.createObjectURL(file)});total+=file.size;
  }
  input.value=''; render();
}
$('camera').onclick=()=>$('shot').click();
$('gallery').onclick=()=>$('files').click();
for(const input of [$('shot'),$('files')])input.onchange=()=>pick(input);
$('start').onclick=async()=>{
  if(busy||queue.length<4)return;
  busy=true;version++;clearTimeout(timer);error('');render();
  try{
    let b=await (await api('batches/'+$('area').value+'/'+queue.length,'POST')).json();
    display(b);
    for(const [i,q] of queue.entries()){
      b=await (await api('batches/'+b.id+'/'+i,'PUT',q.file)).json();
      display(b);
    }
    for(const q of queue)URL.revokeObjectURL(q.url);
    queue=[];
  }catch(e){error(e.message);}
  finally{busy=false;render();poll();}
};
$('clear').onclick=async()=>{
  if(!confirm('确认删除电脑上的本批照片和结果？'))return;
  try{
    await api('batches/'+current.id,'DELETE');error('');version++;clearTimeout(timer);poll();
  }catch(e){error(e.message);}
};
$('download').onclick=async()=>{
  try{
    const res=await api('result/'+current.id+'/capture');
    const a=document.createElement('a');
    a.href=URL.createObjectURL(await res.blob());a.download='MARS-'+current.id.slice(0,8)+'.npz';
    a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }catch(e){error(e.message);}
};
async function connect(){
  if(desktop){
    const response=await fetch('/api/pair',{method:'POST',headers:{'X-MARS':'pair'}});
    if(!response.ok)throw new Error('请在配对电脑打开本机地址。');
    const pairing=await response.json();
    token=pairing.token;
    if(pairing.qr){
      $('pair').hidden=false;$('code').src='data:image/png;base64,'+pairing.qr;
      $('address').textContent=pairing.url;
    }
  }else{
    token=location.hash.slice(1)||sessionStorage.getItem('mars-pair');
    history.replaceState(null,'','/');
    if(!token)throw new Error('请用手机扫描电脑页面上的配对码。');
  }
  const state=await (await api('status')).json();
  sessionStorage.setItem('mars-pair',token);
  $('connection').textContent=desktop?'本机接收端':'已连接电脑';
  $('camera').disabled=$('gallery').disabled=false;
  display(state);timer=setTimeout(poll,2000);
}
connect().catch(e=>{$('connection').textContent='未配对';error(e.message);});
