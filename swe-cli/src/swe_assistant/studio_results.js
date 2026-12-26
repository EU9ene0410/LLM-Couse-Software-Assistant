// Shared presentation for the active job and saved runs. All task text stays text.
function element(tag,caption='',style=''){
  const node=document.createElement(tag);
  node.textContent=caption;
  if(style)node.className=style;
  return node;
}
const tokenPair=(input,output)=>(input??'—')+' / '+(output??'—');
const price=row=>row.simulated||row.provider==='mock'?'免费':
  row.estimated_cost_cny==null?'未知':'¥'+Number(row.estimated_cost_cny).toFixed(6);
const failureNames={failed_tests:'用例未通过',timeout:'测试超时',sandbox_error:'沙箱运行失败',
  invalid_tool:'工具参数或文件无效',policy:'操作受限',syntax_error:'语法错误',zero_tests:'未收集到用例',
  interrupted:'任务结束，操作未完成'};
function passBar(test){
  const track=element('div','','progress'+(test.ok?'':' partial'));
  const pct=Math.max(0,Math.min(100,100*(test.passed||0)/test.collected));
  track.title='通过率 '+pct.toFixed(1)+'%';
  const fill=element('div');
  fill.style.width=pct+'%';
  track.append(fill);
  return track;
}
function timeline(list,events,testsOnly=false){
  const rows=document.createDocumentFragment();
  let round=0;
  for(const ev of events){
    const li=element('li'), body=element('div','','step');
    const line=element('div','','between'), title=element('span'), note=element('small');
    line.append(title,note);body.append(line);li.append(body);
    const pending=ev.ok==null;
    li.className=pending?'':ev.ok?'pass':'fail';
    if(ev.event==='test'){
      title.textContent='第 '+(++round)+' 次开发测试';
      if(pending)note.textContent='执行中';
      else{
        const count=ev.collected||0,passed=ev.passed||0;
        note.textContent=count?passed+' / '+count+' 通过 · '+Number(100*passed/count).toFixed(1)+'%':'无通过率';
        if(count)body.append(passBar(ev));
        if(!ev.ok)body.append(element('div',ev.failure||failureNames[ev.error_kind]||ev.error_kind||'测试未通过','diagnostic'));
      }
    }else if(ev.event==='regression_check'){
      title.textContent=labels[ev.state]||'回归测试 · '+ev.state;
      if(ev.state==='verified')li.className='pass';
    }else if(testsOnly)continue;
    else if(ev.event==='model'){
      title.textContent='模型请求 '+ev.call;
      note.textContent=pending?'等待响应':!ev.ok?'请求未完成':
        ev.input==null&&ev.output==null?'已响应':tokenPair(ev.input,ev.output)+' Token';
    }else if(ev.event==='tool_call'){
      title.textContent=(tools[ev.name]||ev.name)+' '+(ev.path||'');
      if(ev.ok===false)note.textContent=failureNames[ev.error_kind]||ev.error_kind||'未完成';
      if(ev.before!=null){
        body.append(element('code','− '+ev.before,'old'),element('code','+ '+ev.after,'new'));
      }
    }else if(ev.event==='reflection'){
      title.textContent='失败分析';
      li.className='reflection';
      for(const [key,name] of [['phenomenon','现象'],['root_cause','根因'],['hypothesis','修复假设']]){
        if(ev[key])body.append(element('div',name+' · '+ev[key],'finding'));
      }
      if(!ev.phenomenon&&ev.summary)body.append(element('div',ev.summary,'finding'));
    }else if(ev.event==='repair'){
      title.textContent='第 '+ev.count+' 轮修复 · '+(ev.kind==='test'?'更新测试':'修改实现');
      note.textContent=ev.path;
    }else if(ev.event==='stagnation_detected')title.textContent='检测到连续相同的失败';
    else if(ev.event==='finished'){
      title.textContent=names[ev.status]||ev.status;
      li.className=ev.status==='completed'?'pass':'fail';
    }else continue;
    rows.append(li);
  }
  list.replaceChildren(rows);
  if(!list.childElementCount)list.textContent=testsOnly?'没有开发测试记录。':'等待执行记录…';
}

function highlight(box,source){
  // A lightweight lexer for Python previews. Never evaluate source or use HTML.
  const tokens=/("""|''')[\s\S]*?\1|#[^\n]*|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|\b(?:0[xX][\da-fA-F]+|\d[\d_]*(?:\.\d+)?)\b|[a-zA-Z_]\w*/g;
  const keywords=new Set('and as assert async await break case class continue def del elif else except False finally for from global if import in is lambda match None nonlocal not or pass raise return True try while with yield'.split(' '));
  const nodes=document.createDocumentFragment();
  let start=0,seen=0;
  for(const {0:value,index} of source.matchAll(tokens)){
    let style;
    if(value.startsWith('#'))style='comment';
    else if(/^['"]/.test(value))style='string';
    else if(keywords.has(value))style='keyword';
    else if(/^\d/.test(value))style='number';
    else if(source[index+value.length]==='(')style='function';
    else continue;
    if(++seen>6000)break;
    nodes.append(source.slice(start,index),element('span',value,style));
    start=index+value.length;
  }
  nodes.append(source.slice(start));
  box.replaceChildren(nodes);
}

function fileTree(files,changes,select){
  const root=$('tree'), folders=new Map([['',root]]);
  root.replaceChildren();
  for(const path of files){
    const parts=path.split('/'), name=parts.pop();
    let parent='', container=root;
    for(const part of parts){
      parent+=part+'/';
      if(!folders.has(parent)){
        const folder=element('details');
        folder.open=true;
        folder.append(element('summary',part));
        container.append(folder);
        folders.set(parent,folder);
      }
      container=folders.get(parent);
    }
    const button=element('button',name);
    button.dataset.path=path;
    button.title=path;
    if(changes[path])button.className='changed';
    button.onclick=()=>select(path);
    container.append(button);
  }
}

function compareFile(path){
  const {kind,before,blocks}=current.changes[path];
  const after=current.files[path]??'';
  const box=$('compare');
  const heading=element('div','','pair diffHeading');
  heading.append(element('b',kind==='added'?'原始版本 · 无此文件':'原始版本'),
                 element('b',kind==='deleted'?'当前版本 · 已删除':'当前版本'));
  box.replaceChildren(heading);
  if(!blocks){
    const row=element('div','','pair plain');
    row.append(element('code',before),element('code',after));
    box.append(element('small','大文件仅并排显示全文，可切换到统一补丁。'),row);
  }else{
    const left=before.split('\n'),right=after.split('\n');
    const rows=document.createDocumentFragment();
    function cell(lines,i,end,style){
      if(i>=end)return element('code','','gap');
      const node=element('code',lines[i]||'',style);
      node.dataset.line=i+1;
      return node;
    }
    for(const [type,a,b,c,d] of blocks){
      const same=type==='equal';
      for(let i=0;i<Math.max(b-a,d-c);i++){
        const row=element('div','','pair');
        row.append(cell(left,a+i,b,same?'':'old'),cell(right,c+i,d,same?'':'new'));
        rows.append(row);
      }
    }
    box.append(rows);
  }
  box.scrollTop=0;
}
