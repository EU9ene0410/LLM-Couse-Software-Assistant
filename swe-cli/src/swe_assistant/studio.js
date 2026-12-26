
const $ = id => document.getElementById(id);
const text = (id,value) => { $(id).textContent = value };
const buttons = group => document.querySelectorAll('[data-'+group+']');
const names = {
  completed:'已完成', interrupted:'已停止', failed_tests:'测试未通过', sandbox_error:'沙箱不可用',
  api_error:'模型请求失败', no_change:'未修复', invalid_output:'输出无效', limit_reached:'达到上限',
  invalid_task:'任务无效', timeout:'已超时', running:'运行中', stopping:'停止中'
};
const tools = {read_file:'读取文件',list_files:'列出文件',write_file:'写入文件',apply_patch:'应用补丁',
  search_files:'搜索文件',check_syntax:'检查语法',run_tests:'执行开发测试'};
const labels = {verified:'回归测试已通过',reproduced:'原始错误已复现',pending:'等待复现缺陷'};
const formatTime = value => value ? new Date(value).toLocaleString('zh-CN',
  {month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}) : '';
let options, kind='generate', chosen=[], busy=false, ready=false, jobId='', current;
let checkId=0, resultId=0, timer;
const drafts={generate:'',fix:''};
const placeholder=$('requirement').placeholder;

async function api(path, body){
  if(desktop){
    await connected;
    const reply=await window.pywebview.api.request(token,path,body??null);
    if(reply.error)throw Error(reply.error);
    return reply.data;
  }
  if(path.startsWith('history')){
    const response=await fetch('/'+path,{cache:'no-store'});
    if(!response.ok)throw Error('无法显示运行轨迹。');
    return response.text();
  }
  const headers={'X-Studio-Token':token};
  const init={headers,cache:'no-store'};
  if(body){
    headers['Content-Type']='application/json';
    init.method='POST'; init.body=JSON.stringify(body);
  }
  let response;
  try{ response=await fetch('/api/'+path,init) }
  catch{ throw Error('与本机服务的连接中断，请检查启动终端。重新连接后先查看最近任务，避免重复提交。') }
  const data=await response.json();
  if(!response.ok) throw Error(data.error||'请求失败，请重试');
  return data;
}
function error(message=''){
  text('formError',message); $('formError').hidden=!message;
}
function panel(id,title,style=''){
  for(const pane of ['empty','live','result','jobError']) $(pane).hidden=pane!==id;
  text('status',title); $('status').className='tag '+style;
}
function showProblem(message){
  $('reviewModel').hidden=!/API_KEY|密钥|预算/.test(message);
  text('message',message); panel('jobError','未完成','bad');
}
function lock(value){
  busy=value; $('fields').disabled=busy||!options; $('clear').disabled=busy;
  $('recent').hidden=busy||!$('recentList').childElementCount;
  actionState();$('busyTask').hidden=!busy||view==='tasks';
  text('action',busy?'任务运行中…':kind==='demo'?'运行离线示例':'运行任务');
}
function scrollToPanel(){
  if(matchMedia('(max-width:800px)').matches) $('right').scrollIntoView({block:'start'});
}
function updateModel(){
  const model=options.models[$('provider').value];
  const budget=model.budget;
  text('footerModel',kind==='demo'?'离线回放 · 免费':model.model);
  text('budget',budget==null?'未配置人民币预算':'单次预算 ¥'+Number(budget).toFixed(2));
  $('confirm').checked=false;
}
const desktop = __STUDIO_DESKTOP__;
const token = '__STUDIO_TOKEN__';
document.documentElement.classList.toggle('desktop',desktop);
const connected = new Promise(resolve=>{
  if(!desktop||window.pywebview?.api?.request)resolve();
  else window.addEventListener('pywebviewready',resolve,{once:true});
});
let view='tasks', operation=false, envState, settings, toastTimer, modelRequest=0, reportRequest=0;
const titles={generate:'生成代码',fix:'修复项目',demo:'离线示例',models:'模型设置',
              environment:'环境管理',analysis:'实验分析',records:'历史记录'};
function notice(message,bad=false){
  clearTimeout(toastTimer);
  text('alert',message); $('alert').hidden=false;
  $('alert').className=bad?'danger':'';
  toastTimer=setTimeout(()=>$('alert').hidden=true,bad?6500:3200);
}
function page(id){
  if(view==='models'&&id!=='models')$('newKey').value='';
  view=id;
  for(const item of ['tasks','models','environment','analysis','records'])$(item).hidden=item!==id;
  for(const b of buttons('page'))b.setAttribute('aria-pressed',String(b.dataset.page===id));
  for(const b of buttons('kind'))b.setAttribute('aria-pressed',String(id==='tasks'&&b.dataset.kind===kind));
  text('title',titles[id==='tasks'?kind:id]);
  $('busyTask').hidden=!busy||id==='tasks';
  window.scrollTo(0,0);
}
function actionState(){
  const blocked=busy||operation;
  $('fields').disabled=busy||!options;
  $('run').disabled=blocked||!ready;
  $('clear').disabled=busy;
  $('quickAction').disabled=blocked;
  $('startEngine').disabled=blocked||!envState?.installed||envState?.running;
  $('stopEngine').disabled=blocked||!envState?.running;
  $('buildImage').disabled=blocked||!envState?.running||ready;
  $('refreshEnv').disabled=$('retry').disabled=operation;
  $('modelChoice').disabled=operation;
  $('storeKey').disabled=blocked||!settings?.can_save;
  $('deleteKey').disabled=blocked||!settings?.saved;
  $('probe').disabled=blocked||!(settings?.saved||settings?.external);
  $('applyLimits').disabled=blocked||!settings;
  $('newKey').disabled=blocked||!settings?.can_save;
  for(const id of ['budgetInput','callInput','repairInput'])$(id).disabled=blocked||!settings;
}
function badge(id,caption,ok){
  text(id,caption); $(id).className='tag '+(ok?'ok':'');
}
function provider(){return kind==='demo'?'demo':$('provider').value}
function displayEnv(state){
  envState=state;
  ready=state.ready;
  $('notice').hidden=ready;
  text('noticeText',state.message); text('envDetail',state.message);
  $('check').className='flex '+(ready?'ready':'warn');
  text('docker',ready?'Docker 已就绪':state.running?'缺少测试镜像':'Docker 未就绪');
  text('engine',state.engine||'Docker');
  text('engineDetail',state.version?'Docker '+state.version:'本机容器服务');
  text('imageName',state.image||'swe-assistant-sandbox:local');
  const running=state.running||ready;
  badge('engineState',running?'运行中':state.installed?'未启动':'未就绪',running);
  badge('imageState',ready?'已就绪':running?'未就绪':'等待检测',ready);
  $('quickAction').hidden=ready||!state.installed;
  text('quickAction',state.running?'构建镜像':'启动 Docker');
  actionState();
}
async function checkDocker(){
  if(operation||!options)return;
  const id=++checkId;
  ready=false; $('run').disabled=true;
  $('retry').disabled=$('refreshEnv').disabled=true;
  text('docker','检测 Docker…'); $('check').className='flex';
  try{
    const state=await api('docker?provider='+provider());
    if(id===checkId)displayEnv(state);
  }catch(e){if(id===checkId)displayEnv({ready:false,message:e.message})}
}
async function changeEnvironment(action){
  if(busy||operation)return;
  if(action==='stop'&&!confirm('停止 '+envState.engine+' 会中断这个实例中的所有容器。确定停止吗？'))return;
  if(action==='build'&&!confirm('构建测试镜像可能联网下载基础镜像和 Python 依赖。确定开始吗？'))return;
  const label={start:'正在启动 Docker',stop:'正在停止 Docker',build:'正在构建沙箱镜像'}[action];
  operation=true; ++checkId; actionState();
  for(const target of ['docker','noticeText','envDetail'])text(target,label+'…');
  let failure='';
  try{
    const state=await api('environment',{action,provider:provider(),confirm:true});
    displayEnv(state);
    if(action==='stop'&&state.running)failure='Docker 尚未停止，请稍后重新检测。';
    if(action==='start'&&!state.running)failure='Docker 仍在启动，请稍后重新检测。';
    if(action==='build'&&!state.ready)failure=state.message;
  }catch(e){failure=e.message}
  finally{operation=false;actionState()}
  if(failure){
    await checkDocker();
    text('envDetail',failure); text('noticeText',failure);notice(failure,true);
  }else notice(action==='stop'?'Docker 已停止':envState.message);
}
function presentSettings(info){
  settings=info;
  $('newKey').value='';
  badge('keyState',info.external?'已使用环境变量':info.saved?'已保存':'未配置',info.external||info.saved);
  text('keySource',info.external?info.key_env+' 已设置，优先于本地保存的密钥。':
    info.can_save?'仅保存到当前虚拟环境的私有凭证文件，不会在界面回显。':'当前未使用虚拟环境，无法保存凭证。');
  text('defaultModel',info.default===info.provider?'当前默认模型':'');
  text('connection','尚未测试');
  $('budgetInput').value=info.budget_cny;
  $('callInput').value=info.max_calls;
  $('repairInput').value=info.max_repairs;
  actionState();
  if(info.warning)notice(info.warning,true);
}
async function loadSettings(){
  const id=++modelRequest;
  settings=null;
  $('newKey').value='';actionState();text('keyState','读取中');
  text('connection','尚未测试');
  try{
    const info=await api('settings/'+$('modelChoice').value);
    if(id===modelRequest)presentSettings(info);
  }catch(e){if(id===modelRequest){text('keyState','无法读取');notice(e.message,true)}}
}
async function manageModel(route,body){
  if(operation||busy||!settings)return;
  const selected=settings.provider;
  operation=true;actionState();
  if(route==='probe')text('connection','连接中…');
  try{
    const result=await api(route,{provider:selected,...body});
    if(route==='probe'){text('connection','连接成功');return}
    if(route==='preferences'){
      options.models[selected].budget=result.budget_cny;
      options.default=selected;
      $('provider').value=selected;updateModel();
      presentSettings(result);
      notice(result.can_save?'已保存设置，下次任务使用新限额':'本次会话已更新设置');
    }else{
      settings=result; $('confirm').checked=false;
      badge('keyState',result.external?'已使用环境变量':result.saved?'已保存':'未配置',result.external||result.saved);
      text('connection','尚未测试');
      notice(body.action==='save'?'密钥已保存':'已删除本地密钥');
    }
  }catch(e){
    if(route==='probe')text('connection','连接失败');
    notice(e.message,true);
  }finally{
    operation=false;actionState();
    if(route==='preferences')checkDocker();
  }
}
function modelPage(){
  if(operation)return;
  page('models');$('modelChoice').value=$('provider').value;loadSettings();
}
$('modelChoice').onchange=loadSettings;
$('reviewModel').onclick=$('configureModel').onclick=modelPage;
$('storeKey').onclick=()=>{
  const key=$('newKey').value.trim();
  if(!key){notice('请先输入 API Key',true);return}
  if(settings.saved&&!confirm('确认替换该模型在本地保存的密钥吗？'))return;
  $('newKey').value='';
  manageModel('key',{key,action:'save',confirm:true});
};
$('deleteKey').onclick=()=>{
  if(confirm('仅删除该模型在虚拟环境中保存的密钥。确认删除吗？'))manageModel('key',{action:'delete',confirm:true});
};
$('probe').onclick=()=>{
  if($('newKey').value){notice('请先保存新密钥再测试',true);return}
  if(confirm('向 '+settings.model+' 发送一次可能收费的测试请求，确认继续吗？'))manageModel('probe',{confirm:true});
};
$('limitsForm').onsubmit=e=>{
  e.preventDefault();
  manageModel('preferences',{values:{budget_cny:$('budgetInput').valueAsNumber,
    max_calls:$('callInput').valueAsNumber,max_repairs:$('repairInput').valueAsNumber}});
};
$('startEngine').onclick=()=>changeEnvironment('start');
$('stopEngine').onclick=()=>changeEnvironment('stop');
$('buildImage').onclick=()=>changeEnvironment('build');
$('quickAction').onclick=()=>changeEnvironment(envState.running?'build':'start');
$('refreshEnv').onclick=$('retry').onclick=checkDocker;
function environmentPage(){page('environment');checkDocker()}
$('check').onclick=environmentPage;
function choose(next){
  if(!options)return;
  if(busy){page('tasks');return}
  if(kind!=='demo') drafts[kind]=$('requirement').value;
  kind=next;page('tasks');
  text('composerTitle',kind==='demo'?'离线演示':'新建任务');
  for(const b of buttons('kind')) b.setAttribute('aria-pressed',String(b.dataset.kind===kind));
  const demo=kind==='demo',fix=kind==='fix';
  $('entryField').hidden=kind!=='generate'; $('uploads').hidden=!fix;
  $('prompt').hidden=$('consent').hidden=$('online').hidden=demo;
  $('demoOptions').hidden=!demo;
  text('description',options.examples[$('example').value].trim());
  text('promptLabel',fix?'修复需求与报错':'任务需求');
  $('requirement').placeholder=fix?'描述出现错误的情况和预期行为，可在此粘贴报错信息。':placeholder;
  $('requirement').value=drafts[kind]||'';
  text('count',$('requirement').value.length+' 字');
  updateModel(); error(); lock(false); checkDocker();
}
function selectFiles(files){
  $('confirm').checked=false;
  chosen=files;
  $('remove').hidden=!files.length;
  const note=$('selection');
  note.replaceChildren();
  if(!files.length){
    note.textContent='支持 .py、.txt、.md、.json，最多 100 个，共 2 MB。跳过隐藏文件和受限配置，仅修改副本。';
    return;
  }
  const list=document.createElement('details');
  const summary=document.createElement('summary');
  summary.textContent='已选 '+files.length+' 个文件，点击核对将提交的清单';
  list.append(summary); list.open=true;
  for(const {path} of files){
    const p=document.createElement('div'); p.textContent=path; list.append(p);
  }
  note.append(list);
}
function collect(input){
  const files=[], seen=new Set(), limits=options.limits;
  let size=0;
  const all=Array.from(input.files);
  input.value='';
  if(!all.length)return;
  const ignored=all.filter(f=>f.name==='pyvenv.cfg').map(f=>f.webkitRelativePath.slice(0,-f.name.length));
  try{
    for(const file of all){
      const rel=file.webkitRelativePath;
      const parts=(rel||file.name).split('/');
      if(parts.some(p=>p.startsWith('.')||['__pycache__','node_modules','venv'].includes(p.toLowerCase()))
          ||ignored.some(prefix=>rel.startsWith(prefix))
          ||options.blocked.includes(file.name.toLowerCase())||!/\.(py|txt|json|md)$/.test(file.name)) continue;
      const path=rel?parts.slice(1).join('/'):file.name;
      const key=path.normalize('NFC').toLowerCase();
      if(seen.has(key))throw Error('检测到同名文件，请改用「选择文件夹」保留子目录结构。');
      if(file.size>limits.single)throw Error(path+' 超过单文件 128 KB 限制。');
      size+=file.size;
      if(files.length>=limits.count||size>limits.total)throw Error('项目超过 100 个文件或 2 MB，请只选择需要修复的部分。');
      seen.add(key); files.push({file,path});
    }
    if(!files.some(f=>f.path.endsWith('.py')))throw Error('所选内容没有可导入的 Python 文件。');
    selectFiles(files);
    error(files.length===all.length?'':'已跳过 '+(all.length-files.length)+' 个隐藏、配置、依赖或不支持的文件。请核对清单。');
  }catch(e){selectFiles([]);error(e.message)}
}
async function submission(){
  if(kind==='demo')return {kind,case:$('example').value};
  const requirement=$('requirement').value.trim();
  if(!requirement)throw Error('请先填写任务需求。');
  if(kind==='fix'&&!chosen.length)throw Error('请选择需要修复的 Python 文件或项目文件夹。');
  if(!$('confirm').checked)throw Error('请先确认本次云端调用。若想免密钥试用，请选择「离线示例」。');
  const data={kind,requirement,provider:$('provider').value,confirm:true};
  if(kind==='fix'){
    data.tdd=$('tdd').checked;
    data.files=Object.create(null);
    const decoder=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true});
    for(const {file,path,content} of chosen){
      if(content!==undefined){data.files[path]=content;continue}
      try{data.files[path]=decoder.decode(await file.arrayBuffer())}
      catch{throw Error('无法读取 '+path+'，请选择 UTF-8 纯文本文件。')}
    }
  }else data.entry_point=$('entry').value.trim();
  return data;
}

function showCode(){
  const patch=$('filename').hidden;
  const source=patch?current.patch:current.files[$('filename').value];
  const box=$('code');
  text('copy','复制');
  $('copy').disabled=$('save').disabled=!source;
  if(patch&&current.warnings.some(w=>w.includes('补丁'))) $('save').disabled=true;
  if(!source)box.textContent=patch?'尚无代码变更。':'暂无可预览的内容。';
  else if(!patch)box.textContent=source;
  else{
    box.replaceChildren();
    for(const line of source.split('\n')){
      const span=document.createElement('span');
      span.className=line.startsWith('+')?'add':line.startsWith('-')?'remove':line.startsWith('@@')?'hunk':'';
      span.textContent=line; box.append(span);
    }
  }
  box.scrollTop=box.scrollLeft=0;
}
function tab(name){
  for(const b of buttons('tab')) b.setAttribute('aria-pressed',String(b.dataset.tab===name));
  const code=name==='code', patch=name==='patch';
  $('editor').hidden=!(code||patch); $('events').hidden=code||patch;
  if(code||patch){
    $('filename').hidden=patch; $('patchName').hidden=code;
    showCode(); return;
  }
  const list=$('events');
  list.replaceChildren();
  let runs=0;
  for(const ev of current.events){
    let message, ok=ev.ok;
    if(ev.event==='test'){
      message='第 '+(++runs)+' 次测试 · '+(ev.passed??0)+' / '+(ev.collected??0)+' 通过';
      if(!ok)message+=' · '+(ev.failure||ev.error_kind||'测试失败');
    }else if(ev.event==='regression_check'){
      message=labels[ev.state]||('回归测试 · '+ev.state);
    }else if(name==='tests')continue;
    else if(ev.event==='tool_call')message=(tools[ev.name]||ev.name)+' '+(ev.path||'');
    else if(ev.event==='reflection')message='分析 · '+(ev.summary||[ev.phenomenon,ev.root_cause,ev.hypothesis].filter(Boolean).join(' / '));
    else if(ev.event==='stagnation_detected')message='检测到连续相同的失败';
    else if(ev.event==='finished')message=names[ev.status]||ev.status;
    else continue;
    const li=document.createElement('li');
    li.className=ok===true?'pass':ok===false?'fail':'';
    li.textContent=message; list.append(li);
  }
  if(!list.childElementCount)list.textContent=name==='tests'?'没有开发测试记录。':'没有执行记录。';
}
function render(row){
  current=row;
  const tokens=row.input_tokens==null||row.output_tokens==null?'':' · '+(row.input_tokens+row.output_tokens)+' Tokens';
  text('footerInfo','最近查看 · '+(names[row.status]||row.status)+' · '+(row.calls??0)+' 次调用'+tokens);
  const ok=row.status==='completed';
  panel('result',names[row.status]||row.status,ok?'ok':'bad');
  text('meta',[row.simulated?'离线示例':row.model,formatTime(row.started_at),labels[row.regression]].filter(Boolean).join(' · '));
  $('trace').href='/history?run_id='+encodeURIComponent(row.run_id);
  text('request',row.requirement||'任务 '+row.run_id.slice(0,8));
  text('reason',row.stop_reason||''); $('reason').className=ok?'':'failed';
  text('passed',row.dev.collected==null?'—':(row.dev.passed??0)+' / '+row.dev.collected);
  text('rounds',row.test_runs??'—');
  text('elapsed',row.duration==null?'—':Number(row.duration).toFixed(1)+' 秒');
  text('cost',row.simulated?'免费':row.estimated_cost_cny==null?'未知':'¥'+Number(row.estimated_cost_cny).toFixed(6));
  const files=Object.keys(row.files);
  $('filename').replaceChildren(...files.map(path=>new Option(path,path)));
  $('filename').value=files.find(f=>f.endsWith('.py')&&!/(^|\/)(tests\/|test_)|_test\.py$/.test(f))||files[0]||'';
  text('warnings',row.warnings.join(' · ')); $('warnings').hidden=!row.warnings.length;
  text('location','本机目录 '+row.folder);
  tab(files.length?'code':'events');
}
async function openRun(id){
  const seq=++resultId;
  try{
    const row=await api('runs/'+encodeURIComponent(id));
    if(seq===resultId&&!busy)render(row);
  }catch(e){if(seq===resultId&&!busy)showProblem(e.message)}
}

let historyRows=[];
function runLink(row){
  const button=document.createElement('button');
  button.className='flex';
  const title=document.createElement('span');
  title.textContent=(row.simulated?'离线 · ':'')+(row.title||row.task_id);
  button.title=row.task_id+' · '+row.run_id;
  const time=document.createElement('time');time.textContent=formatTime(row.started_at);
  const state=document.createElement('em'); state.textContent=names[row.status]||row.status;
  state.className=row.status==='completed'?'ok':'bad';
  button.append(title,time,state);
  button.onclick=()=>{
    if(busy)return analysis(row.run_id);
    page('tasks');openRun(row.run_id);scrollToPanel();
  };
  return button;
}
async function recent(){
  try{
    const rows=await api('runs');
    $('recentList').replaceChildren(...rows.map(runLink));
    $('recent').hidden=busy||!rows.length;
  }catch(e){error(e.message)}
}
function filterHistory(){
  const query=$('search').value.toLowerCase().trim();
  const rows=historyRows.filter(row=>[row.title,row.task_id,row.run_id].join(' ').toLowerCase().includes(query));
  $('historyList').replaceChildren(...rows.map(runLink));
  if(!rows.length)text('historyList',query?'没有匹配的任务。':'暂无单次任务记录。');
}
async function records(){
  page('records');text('historyList','正在读取…');
  try{historyRows=await api('records');filterHistory()}
  catch(e){text('historyList',e.message)}
}
async function analysis(id){
  const seq=++reportRequest;
  page('analysis');$('reportFrame').hidden=true;
  text('loadingAnalysis','正在读取实验记录…');
  const route='history'+(id?'?run_id='+encodeURIComponent(id):'');
  try{
    const html=await api(route);
    if(seq!==reportRequest)return;
    $('reportFrame').srcdoc=html;
    $('reportFrame').hidden=false;text('loadingAnalysis','');
  }catch(e){text('loadingAnalysis',e.message)}
}
$('trace').onclick=e=>{e.preventDefault();analysis(current.run_id)};
$('allAnalysis').onclick=()=>analysis();
$('search').oninput=filterHistory;
$('refreshRuns').onclick=records;
for(const b of buttons('page')){
  b.onclick=({models:modelPage,environment:environmentPage,records,analysis:()=>analysis()})[b.dataset.page];
}
for(const b of document.querySelectorAll('.returnToTask,#busyTask'))b.onclick=()=>page('tasks');
async function handle(job){
  clearTimeout(timer); jobId=job.id;
  const stopping=job.state==='stopping';
  if(job.state==='running'||stopping){
    lock(true); text('footerInfo','当前任务 · '+names[job.state]);
    panel('live',names[job.state],'busy'); $('stop').disabled=stopping;
    const steps=job.log.map(line=>tools[line]||line);
    text('phase',stopping?'等待当前操作结束…':steps.at(-1));
    text('runningTask',(job.provider==='mock'?'离线示例':job.provider)+' · '+job.requirement.slice(0,180));
    const log=$('steps');
    if(log.childElementCount!==steps.length||log.dataset.job!==jobId){
      log.dataset.job=jobId;
      log.replaceChildren(...steps.map(line=>{
        const li=document.createElement('li');li.textContent=line;return li;
      }));
      log.scrollTop=log.scrollHeight;
    }
    timer=setTimeout(poll,650);
    return;
  }
  lock(false);
  if(job.state==='finished')await openRun(job.run_id);
  if(job.state==='error'){text('footerInfo','任务未完成');showProblem(job.error);checkDocker()}
  recent();
}
async function poll(){
  try{await handle(await api('job'))}
  catch(e){
    showProblem(e.message);
    if(busy)timer=setTimeout(poll,2200);
  }
}
$('form').onsubmit=async event=>{
  event.preventDefault();
  if(busy||operation||!ready)return;
  lock(true);error();++resultId;
  try{
    const body=await submission();
    $('confirm').checked=false;
    const job=await api('tasks',body);
    await handle(job);scrollToPanel();
  }catch(e){lock(false);error(e.message)}
};
$('stop').onclick=async()=>{
  $('stop').disabled=true;
  try{await handle(await api('stop',{id:jobId}))}
  catch(e){error(e.message);await poll()}
};
$('clear').onclick=()=>{
  if(busy||!options)return;
  $('form').reset();drafts.generate=drafts.fix='';$('requirement').value='';
  $('provider').value=options.default||'deepseek';selectFiles([]);choose('generate');
};
$('form').oninput=event=>{
  if(event.target!==$('confirm'))$('confirm').checked=false;
  text('count',$('requirement').value.length+' 字');error();
};
$('provider').onchange=()=>{updateModel();checkDocker()};
$('example').onchange=()=>text('description',options.examples[$('example').value].trim());

$('try').onclick=()=>{
  choose('demo');
  if(matchMedia('(max-width:800px)').matches)$('form').scrollIntoView();
  $('example').focus();
};
$('pickFiles').onclick=()=>$('files').click();
$('pickDir').onclick=async()=>{
  if(!desktop)return $('directory').click();
  try{
    const files=await api('folder');
    if(files){selectFiles(Object.entries(files).map(([path,content])=>({path,content})));error()}
  }catch(e){selectFiles([]);error(e.message)}
};
$('files').onchange=$('directory').onchange=e=>collect(e.target);
$('remove').onclick=()=>{selectFiles([]);error()};
$('filename').onchange=showCode;
const displayed=()=>$('filename').hidden?current.patch:current.files[$('filename').value];
$('copy').onclick=async()=>{
  try{await navigator.clipboard.writeText(displayed());text('copy','已复制')}
  catch{const range=document.createRange();range.selectNodeContents($('code'));const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);text('copy',document.execCommand('copy')?'已复制':'请手动复制')}
};
$('save').onclick=()=>{
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([displayed()],{type:'text/plain;charset=utf-8'}));
  a.download=$('filename').hidden?'changes.patch':$('filename').value.split('/').pop();
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
};
for(const b of buttons('kind')) b.onclick=()=>choose(b.dataset.kind);
for(const b of buttons('tab')) b.onclick=()=>tab(b.dataset.tab);
try{
  options=await api('options');
  text('platform',desktop?'桌面工作台':'浏览器工作台');
  for(const [key,model] of Object.entries(options.models)){
    $('provider').add(new Option(model.model,key));
    $('modelChoice').add(new Option(model.model,key));
  }
  $('provider').value=options.default||'deepseek';
  if(options.warning)notice(options.warning,true);
  selectFiles([]);choose('generate');await poll();
}catch(e){showProblem(e.message)}
