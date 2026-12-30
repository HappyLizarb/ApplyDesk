// Drives the Google Chrome that is already installed, over its DevTools protocol, with nothing to install.
// It offers the small part of a browser-automation library that the interface tests use: pages, served routes,
// locators that wait for their element, and real mouse and keyboard input.
const {spawn}=require('node:child_process');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');

const CHROME=process.env.APPLYDESK_CHROME||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const KEYS={Enter:{code:'Enter',keyCode:13,text:'\r'},Escape:{code:'Escape',keyCode:27},Space:{key:' ',code:'Space',keyCode:32,text:' '},
  Tab:{code:'Tab',keyCode:9},Backspace:{code:'Backspace',keyCode:8}};

// Runs in every page: finds elements for a locator's steps and answers questions about them.
function engine() {
  if(window.__drive)return;
  const clean=text=>(text||'').replace(/\s+/g,' ').trim();
  const shown=node=>{
    if(!node.isConnected)return false;
    if(getComputedStyle(node).visibility!=='visible')return false;
    const box=node.getBoundingClientRect();
    return box.width>0&&box.height>0;
  };
  // Left out of the accessibility tree: not rendered, or hidden from assistive technology.
  const hidden=node=>{
    for(let item=node;item&&item.nodeType===1;item=item.parentElement){
      if(item.getAttribute('aria-hidden')==='true')return true;
      const style=getComputedStyle(item);
      if(style.display==='none')return true;
    }
    return getComputedStyle(node).visibility!=='visible';
  };
  const matches=(text,wanted,exact)=>{
    if(wanted&&wanted.re!==undefined)return new RegExp(wanted.re,wanted.flags).test(text);
    return exact?clean(text)===clean(wanted):clean(text).toLowerCase().includes(clean(wanted).toLowerCase());
  };
  // The words a screen reader would say for the content of a node, leaving out one subtree.
  const spoken=(node,skip)=>{
    if(node===skip)return '';
    if(node.nodeType===3)return node.nodeValue;
    if(node.nodeType!==1||['SCRIPT','STYLE'].includes(node.tagName)||hidden(node))return '';
    if(node.hasAttribute('aria-label'))return ' '+node.getAttribute('aria-label')+' ';
    if(node.tagName==='IMG')return ' '+(node.alt||'')+' ';
    if(node.tagName==='SELECT')return ' '+[...node.selectedOptions].map(option=>option.textContent).join(' ')+' ';
    if(node.tagName==='INPUT')return ['button','submit','reset'].includes(node.type)?' '+node.value+' ':'';
    const block=getComputedStyle(node).display!=='inline'?' ':'';
    return block+[...node.childNodes].map(child=>spoken(child,skip)).join('')+block;
  };
  const labelled=node=>{
    const ids=(node.getAttribute('aria-labelledby')||'').split(/\s+/).filter(Boolean);
    if(ids.length)return clean(ids.map(id=>{const named=document.getElementById(id);return named?spoken(named):'';}).join(' '));
    if(node.getAttribute('aria-label'))return clean(node.getAttribute('aria-label'));
    if(node.labels&&node.labels.length)return clean([...node.labels].map(label=>spoken(label,node)).join(' '));
    return null;
  };
  const name=node=>{
    const given=labelled(node);
    if(given)return given;
    if(['INPUT','SELECT','TEXTAREA'].includes(node.tagName)&&!['button','submit','reset'].includes(node.type))
      return clean(node.getAttribute('title')||node.getAttribute('placeholder')||'');
    return clean(spoken(node))||clean(node.getAttribute('title')||'');
  };
  const TEXT=['','text','email','tel','url','search','password','number'];
  const role=node=>{
    const given=(node.getAttribute('role')||'').trim().split(/\s+/)[0];
    if(given)return given;
    const tag=node.tagName,type=(node.getAttribute('type')||'').toLowerCase();
    if(tag==='BUTTON'||tag==='SUMMARY'||(tag==='INPUT'&&['button','submit','reset'].includes(type)))return 'button';
    if(tag==='INPUT'&&type==='checkbox')return 'checkbox';
    if(tag==='INPUT'&&type==='radio')return 'radio';
    if(tag==='SELECT')return node.multiple||node.size>1?'listbox':'combobox';
    if(/^H[1-6]$/.test(tag))return 'heading';
    if(tag==='A'&&node.hasAttribute('href'))return 'link';
    if(tag==='TEXTAREA'||(tag==='INPUT'&&TEXT.includes(type)))return 'textbox';
    if(tag==='DIALOG')return 'dialog';
    return '';
  };
  // A locator's own element counts too, as well as everything inside it.
  const within=root=>[...(root.nodeType===1?[root]:[]),...root.querySelectorAll('*')];
  const own=node=>clean(node.tagName==='INPUT'&&['button','submit','reset'].includes(node.type)?node.value:node.textContent);
  const find={
    // '..' is the element's parent, as in Playwright.
    css:(root,step)=>step.css==='..'?[root.parentElement].filter(Boolean):[...root.querySelectorAll(step.css)],
    role:(root,step)=>within(root).filter(node=>role(node)===step.role&&!hidden(node)&&(step.name===undefined||matches(name(node),step.name,step.exact))),
    // The innermost elements whose text matches.
    text:(root,step)=>within(root).filter(node=>!['SCRIPT','STYLE','HEAD','HTML','BODY'].includes(node.tagName)&&matches(own(node),step.text,step.exact)
      &&![...node.children].some(child=>matches(own(child),step.text,step.exact))),
    label:(root,step)=>within(root).filter(node=>{const given=labelled(node);return given!==null&&matches(given,step.text,step.exact);}),
    placeholder:(root,step)=>within(root).filter(node=>node.hasAttribute('placeholder')&&matches(node.getAttribute('placeholder'),step.text,step.exact)),
  };
  const query=(steps,roots=[document])=>{
    for(const step of steps){
      if(step.nth!==undefined){roots=roots.slice(step.nth).slice(0,1);continue;}
      if(step.filter){
        roots=roots.filter(node=>(!step.filter.has||query(step.filter.has,[node]).length)
          &&(step.filter.hasText===undefined||matches(node.textContent,step.filter.hasText,false)));
        continue;
      }
      const found=new Set();
      for(const root of roots)for(const node of find[step.by](root,step))found.add(node);
      roots=[...found].sort((first,second)=>first.compareDocumentPosition(second)&Node.DOCUMENT_POSITION_FOLLOWING?-1:1);
    }
    return roots;
  };
  const frame=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
  const off=node=>node.disabled===true||!!node.closest('fieldset:disabled')||node.getAttribute('aria-disabled')==='true';
  const one=steps=>{
    const nodes=query(steps);
    if(nodes.length>1)return {fatal:`The locator matches ${nodes.length} elements; an action needs exactly one.`};
    return nodes.length?{node:nodes[0]}:{retry:'no element matches'};
  };
  const actions={
    count:steps=>({value:query(steps).length}),
    texts:steps=>({value:query(steps).map(node=>node.textContent)}),
    visible:steps=>({value:query(steps).some(shown)}),
    state:(steps,wanted)=>{
      const nodes=query(steps),seen=nodes.some(shown);
      const met={attached:nodes.length>0,detached:!nodes.length,visible:seen,hidden:!seen}[wanted];
      return met?{value:true}:{retry:`waiting for the element to be ${wanted}`};
    },
    // Where to click: the element must be shown, enabled, still, and the thing actually under that point.
    point:async steps=>{
      const {node,...problem}=one(steps);
      if(!node)return problem;
      if(!shown(node))return {retry:'the element is not visible'};
      if(off(node))return {retry:'the element is disabled'};
      node.scrollIntoView({block:'center',inline:'center',behavior:'instant'});
      const before=node.getBoundingClientRect();
      await frame();
      const box=node.getBoundingClientRect();
      if(before.x!==box.x||before.y!==box.y||before.width!==box.width||before.height!==box.height)return {retry:'the element is moving'};
      const x=box.x+box.width/2,y=box.y+box.height/2,hit=document.elementFromPoint(x,y);
      if(!hit||!(node.contains(hit)||(hit.closest('label')&&hit.closest('label').control===node)))
        return {retry:'another element covers it: '+(hit?hit.outerHTML.slice(0,120):'nothing there')};
      return {value:{x,y}};
    },
    focus:steps=>{
      const {node,...problem}=one(steps);
      if(!node)return problem;
      if(!shown(node))return {retry:'the element is not visible'};
      if(off(node))return {retry:'the element is disabled'};
      node.focus();
      if(typeof node.select==='function')node.select();
      return {value:true};
    },
    select:(steps,wanted)=>{
      const {node,...problem}=one(steps);
      if(!node)return problem;
      if(!shown(node)||off(node))return {retry:'the list is not ready'};
      const option=[...node.options].find(item=>item.value===wanted)||[...node.options].find(item=>clean(item.textContent)===wanted);
      if(!option)return {retry:'the list has no option '+wanted};
      node.focus();node.value=option.value;
      node.dispatchEvent(new Event('input',{bubbles:true}));node.dispatchEvent(new Event('change',{bubbles:true}));
      return {value:true};
    },
    read:(steps,what)=>{
      const {node,...problem}=one(steps);
      if(!node)return problem;
      if(what.attribute!==undefined)return {value:node.getAttribute(what.attribute)};
      if(what.is==='text')return {value:node.textContent};
      if(what.is==='value')return {value:node.value};
      if(what.is==='disabled')return {value:off(node)};
      if(what.is==='checked')return {value:node.checked===true};
      if(what.is==='box'){
        const box=node.getBoundingClientRect();
        return {value:shown(node)?{x:box.x,y:box.y,width:box.width,height:box.height}:null};
      }
      if(what.is==='blur'){node.blur();return {value:true};}
      if(what.is==='scroll'){node.scrollIntoView({block:'center',inline:'center',behavior:'instant'});return {value:true};}
      if(what.event){
        node.dispatchEvent(what.event==='click'?new MouseEvent('click',{bubbles:true,cancelable:true,composed:true}):new Event(what.event,{bubbles:true,cancelable:true}));
        return {value:true};
      }
      return {fatal:'unknown read'};
    },
    call:async(steps,{source,argument,all})=>{
      const run=(0,eval)('('+source+')');
      if(all)return {value:await run(query(steps),argument)};
      const {node,...problem}=one(steps);
      return node?{value:await run(node,argument)}:problem;
    },
  };
  Object.defineProperty(window,'__drive',{value:(action,steps,argument)=>actions[action](steps,argument)});
}

class Connection {
  constructor(socket) {
    this.socket=socket;this.next=0;this.waiting=new Map();this.listeners=new Map();
    socket.addEventListener('message',event=>{
      const message=JSON.parse(event.data);
      if(message.id!==undefined){
        const {resolve,reject}=this.waiting.get(message.id);this.waiting.delete(message.id);
        return message.error?reject(new Error(message.error.message)):resolve(message.result);
      }
      for(const listener of this.listeners.get(message.sessionId)||[])listener(message.method,message.params);
    });
    socket.addEventListener('close',()=>{for(const {reject} of this.waiting.values())reject(new Error('Chrome closed.'));});
  }
  send(method,params={},sessionId) {
    const id=++this.next;
    return new Promise((resolve,reject)=>{
      if(this.socket.readyState!==WebSocket.OPEN)return reject(new Error('Chrome closed.'));  // No answer can come any more.
      this.waiting.set(id,{resolve,reject});
      this.socket.send(JSON.stringify({id,method,params,sessionId}));
    });
  }
}

const literal=value=>value===undefined?'undefined':JSON.stringify(value);
const pattern=value=>value instanceof RegExp?{re:value.source,flags:value.flags}:value;
const pause=milliseconds=>new Promise(resolve=>setTimeout(resolve,milliseconds));

class Locator {
  constructor(page,steps) {this.page=page;this.steps=steps;}
  then_(step) {return new Locator(this.page,[...this.steps,step]);}
  locator(css) {return this.then_({by:'css',css});}
  getByRole(role,{name,exact=false}={}) {return this.then_({by:'role',role,name:pattern(name),exact});}
  getByText(text,{exact=false}={}) {return this.then_({by:'text',text:pattern(text),exact});}
  getByLabel(text,{exact=false}={}) {return this.then_({by:'label',text:pattern(text),exact});}
  getByPlaceholder(text,{exact=false}={}) {return this.then_({by:'placeholder',text:pattern(text),exact});}
  first() {return this.then_({nth:0});}
  last() {return this.then_({nth:-1});}
  nth(index) {return this.then_({nth:index});}
  filter({has,hasText}={}) {return this.then_({filter:{has:has&&has.steps,hasText:pattern(hasText)}});}
  ask(action,argument,wait=true) {return this.page.ask(action,this.steps,argument,wait);}
  count() {return this.ask('count',undefined,false);}
  allTextContents() {return this.ask('texts',undefined,false);}
  isVisible() {return this.ask('visible',undefined,false);}
  waitFor({state='visible'}={}) {return this.ask('state',state);}
  textContent() {return this.ask('read',{is:'text'});}
  inputValue() {return this.ask('read',{is:'value'});}
  getAttribute(attribute) {return this.ask('read',{attribute});}
  isDisabled() {return this.ask('read',{is:'disabled'});}
  async isEnabled() {return !await this.isDisabled();}
  isChecked() {return this.ask('read',{is:'checked'});}
  boundingBox() {return this.ask('read',{is:'box'});}
  blur() {return this.ask('read',{is:'blur'});}
  scrollIntoViewIfNeeded() {return this.ask('read',{is:'scroll'});}
  dispatchEvent(event) {return this.ask('read',{event});}
  focus() {return this.ask('focus');}
  evaluate(run,argument) {return this.ask('call',{source:run.toString(),argument});}
  evaluateAll(run,argument) {return this.ask('call',{source:run.toString(),argument,all:true},false);}
  selectOption(value) {return this.ask('select',value);}
  async click() {
    const {x,y}=await this.ask('point');
    const mouse=type=>this.page.send('Input.dispatchMouseEvent',{type,x,y,button:type==='mouseMoved'?'none':'left',buttons:type==='mousePressed'?1:0,clickCount:type==='mouseMoved'?0:1});
    await mouse('mouseMoved');await mouse('mousePressed');await mouse('mouseReleased');
  }
  async fill(text) {
    await this.focus();
    if(text)await this.page.send('Input.insertText',{text});
    else await this.page.keyboard.press('Backspace');
  }
  async press(key) {await this.focus();await this.page.keyboard.press(key);}
  async check(wanted=true) {
    if(await this.isChecked()===wanted)return;
    await this.click();
    if(await this.isChecked()!==wanted)throw new Error('The click did not change the checkbox.');
  }
  uncheck() {return this.check(false);}
  async screenshot(options) {
    await this.scrollIntoViewIfNeeded();
    const box=await this.boundingBox();
    return this.page.screenshot({...options,clip:{...box,scale:1}});
  }
}

class Page {
  constructor(connection,sessionId,targetId) {
    Object.assign(this,{connection,sessionId,targetId,timeout:30000,handlers:{},routes:[],responses:[],choosers:[],loads:[],pending:0});
    this.root=new Locator(this,[]);
    for(const name of ['locator','getByRole','getByText','getByLabel','getByPlaceholder'])this[name]=(...details)=>this.root[name](...details);
    this.keyboard={press:async name=>{
      const key={key:name,...(KEYS[name]||{text:name})};
      await this.send('Input.dispatchKeyEvent',{type:key.text?'keyDown':'rawKeyDown',key:key.key,code:key.code,windowsVirtualKeyCode:key.keyCode,text:key.text});
      await this.send('Input.dispatchKeyEvent',{type:'keyUp',key:key.key,code:key.code,windowsVirtualKeyCode:key.keyCode});
    }};
    connection.listeners.set(sessionId,[(method,params)=>this.event(method,params)]);
  }
  send(method,params) {return this.connection.send(method,params,this.sessionId);}
  on(name,handler) {(this.handlers[name]??=[]).push(handler);}
  emit(name,value) {for(const handler of this.handlers[name]||[])handler(value);}
  setDefaultTimeout(milliseconds) {this.timeout=milliseconds;}
  async start(viewport) {
    await this.send('Page.enable');await this.send('Runtime.enable');
    await this.send('Fetch.enable',{patterns:[{urlPattern:'*'}]});
    await this.send('Page.setInterceptFileChooserDialog',{enabled:true});
    await this.send('Page.addScriptToEvaluateOnNewDocument',{source:`(${engine})()`});
    if(viewport)await this.setViewportSize(viewport);
  }
  event(method,params) {
    if(method==='Fetch.requestPaused')this.serve(params);
    if(method==='Runtime.exceptionThrown'){
      const details=params.exceptionDetails;
      this.emit('pageerror',new Error(details.exception?.description||details.text));
    }
    if(method==='Page.loadEventFired')for(const done of this.loads.splice(0))done();
    if(method==='Page.fileChooserOpened'){
      const done=this.choosers.shift();
      if(done)done({setFiles:files=>this.attach(params.backendNodeId,[].concat(files))});
    }
  }
  // Each request is answered by the newest route; nothing reaches the network.
  async serve({requestId,request}) {
    const fail=()=>this.send('Fetch.failRequest',{requestId,errorReason:'Failed'}).catch(()=>{});
    const handler=this.routes.at(-1);
    // Chrome asks for a site icon by itself; the page never did, so no route has to know it.
    if(!handler||new URL(request.url).pathname==='/favicon.ico')return fail();
    let answered=false;
    this.pending++;
    const asked={url:()=>request.url,method:()=>request.method,postDataJSON:()=>JSON.parse(request.postData)};
    const route={request:()=>asked,
      fulfill:async({status=200,json,body='',headers={},contentType}={})=>{
        answered=true;
        const content=json!==undefined?Buffer.from(JSON.stringify(json)):Buffer.from(body);
        const all={'content-type':contentType||(json!==undefined?'application/json':'text/plain'),...headers};
        await this.send('Fetch.fulfillRequest',{requestId,responseCode:status,body:content.toString('base64'),
          responseHeaders:Object.entries(all).map(([name,value])=>({name,value:String(value)}))}).catch(()=>{});
        const response={url:()=>request.url};
        this.responses=this.responses.filter(({test,done})=>!(test(response)&&(done(response),true)));
      }};
    try {
      await handler(route);
      if(!answered)throw new Error('No answer was given for '+request.url);
    } catch(error) {
      this.emit('pageerror',error);
      if(!answered)await fail();
    } finally {this.pending--;}
  }
  async attach(backendNodeId,files) {
    const folder=fs.mkdtempSync(path.join(this.browser.folder,'files-'));
    const paths=files.map(file=>{
      const target=path.join(folder,file.name.replaceAll('/','-'));
      fs.writeFileSync(target,file.buffer);
      return target;
    });
    await this.send('DOM.setFileInputFiles',{files:paths,backendNodeId});
  }
  route(_,handler) {this.routes.push(handler);}
  waitForEvent(name) {
    if(name!=='filechooser')throw new Error('Only the file chooser can be waited for.');
    return this.expect(done=>this.choosers.push(done),'a file chooser');
  }
  waitForResponse(test) {return this.expect(done=>this.responses.push({test,done}),'a response');}
  expect(register,what) {
    return new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(new Error(`Timed out waiting for ${what}.`)),this.timeout);
      register(value=>{clearTimeout(timer);resolve(value);});
    });
  }
  async loaded(begin) {
    const fired=this.expect(done=>this.loads.push(done),'the page to load');
    fired.catch(()=>{});
    if(await begin()!==false)await fired;
    else for(const done of this.loads.splice(0))done();  // Nothing will load: end the wait, so that its timer is not left running.
    // The page asks for its data right after loading; it has settled once nothing has been asked for a moment.
    for(let quiet=0,end=Date.now()+this.timeout;quiet<3&&Date.now()<end;quiet=this.pending?0:quiet+1)await pause(25);
  }
  // A change of only the part after # stays in the same document and loads nothing.
  goto(url) {return this.loaded(async()=>{const {loaderId,errorText}=await this.send('Page.navigate',{url});if(errorText)throw new Error(errorText);return !!loaderId;});}
  reload() {return this.loaded(()=>this.send('Page.reload'));}
  async run(expression) {
    const {result,exceptionDetails}=await this.send('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true,userGesture:true});
    if(exceptionDetails)throw new Error(exceptionDetails.exception?.description||exceptionDetails.text);
    return result.value;
  }
  evaluate(run,argument) {return this.run(typeof run==='string'?run:`(${run})(${literal(argument)})`);}
  addInitScript(run) {return this.send('Page.addScriptToEvaluateOnNewDocument',{source:`(${run})()`});}
  // Ask until the page gives an answer; a page that is just loading is asked again.
  async until(expression,what) {
    const end=Date.now()+this.timeout;
    let reason='no answer';
    for(;;){
      try {
        const answer=await this.run(expression);
        if(answer&&answer.done)return answer.value;
        if(answer&&answer.fatal)throw Object.assign(new Error(answer.fatal),{fatal:true});
        reason=answer?.retry||reason;
      } catch(error) {
        if(error.fatal||!/context|navigat|__drive|Cannot find|Inspected target/i.test(error.message))throw error;
        reason=error.message;
      }
      if(Date.now()>end)throw new Error(`Timed out after ${this.timeout} ms waiting for ${what}: ${reason}.`);
      await pause(40);
    }
  }
  ask(action,steps,argument,wait) {
    const call=`__drive(${literal(action)},${literal(steps)},${literal(argument)})`;
    const expression=`Promise.resolve(${call}).then(answer=>'value' in answer?{done:true,value:answer.value}:${wait?'answer':'({fatal:answer.retry||answer.fatal})'})`;
    return this.until(expression,`${action} on ${JSON.stringify(steps)}`);
  }
  waitForFunction(test,argument) {
    return this.until(`Promise.resolve((${test})(${literal(argument)})).then(value=>value?{done:true,value}:{retry:'the condition is not met'})`,'a condition');
  }
  waitForSelector(css,options) {return this.locator(css).waitFor(options);}
  waitForTimeout(milliseconds) {return pause(milliseconds);}
  click(css) {return this.locator(css).click();}
  setViewportSize({width,height}) {return this.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});}
  emulateMedia({colorScheme}) {return this.send('Emulation.setEmulatedMedia',{features:[{name:'prefers-color-scheme',value:colorScheme}]});}
  async screenshot({path:target,fullPage=false,clip}={}) {
    const {data}=await this.send('Page.captureScreenshot',{format:'png',captureBeyondViewport:fullPage,clip});
    if(target)fs.writeFileSync(target,Buffer.from(data,'base64'));
  }
  close() {return this.connection.send('Target.closeTarget',{targetId:this.targetId});}
}

class Browser {
  constructor(process_,connection,folder) {Object.assign(this,{process:process_,connection,folder});}
  async newPage({viewport}={}) {
    const {targetId}=await this.connection.send('Target.createTarget',{url:'about:blank'});
    const {sessionId}=await this.connection.send('Target.attachToTarget',{targetId,flatten:true});
    const page=new Page(this.connection,sessionId,targetId);
    page.browser=this;
    await page.start(viewport);
    return page;
  }
  async close() {
    if(this.process.exitCode===null&&this.process.signalCode===null){  // Otherwise Chrome is gone, and its exit was already told.
      const gone=new Promise(resolve=>this.process.once('exit',resolve));
      const timer=setTimeout(()=>this.process.kill('SIGKILL'),5000);
      this.connection.send('Browser.close').catch(()=>this.process.kill());
      await gone;
      clearTimeout(timer);
    }
    // The pipe that Chrome's helper processes still hold would keep the test's own process alive.
    this.process.stderr.destroy();
    fs.rmSync(this.folder,{recursive:true,force:true,maxRetries:5});
  }
}

// A headless Chrome with a profile of its own, which is deleted when the browser closes.
async function launch() {
  if(!fs.existsSync(CHROME))throw new Error('Google Chrome is not installed at '+CHROME+'. Set APPLYDESK_CHROME to its program.');
  const folder=fs.mkdtempSync(path.join(os.tmpdir(),'applydesk-chrome-'));
  const chrome=spawn(CHROME,['--headless=new','--remote-debugging-port=0','--user-data-dir='+folder,'--no-first-run','--no-default-browser-check',
    '--disable-extensions','--disable-sync','--disable-background-networking','--hide-scrollbars','--window-size=1440,950','about:blank'],
    {stdio:['ignore','ignore','pipe']});
  const address=await new Promise((resolve,reject)=>{
    let output='';
    const timer=setTimeout(()=>reject(new Error('Chrome did not start: '+output.slice(-500))),30000);
    chrome.stderr.on('data',chunk=>{
      output+=chunk;
      const found=/DevTools listening on (ws:\/\/\S+)/.exec(output);
      if(found){clearTimeout(timer);resolve(found[1]);}
    });
    chrome.once('exit',code=>{clearTimeout(timer);reject(new Error(`Chrome ended with code ${code}: ${output.slice(-500)}`));});
  });
  const socket=new WebSocket(address);
  await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve);socket.addEventListener('error',()=>reject(new Error('Could not reach Chrome.')));});
  return new Browser(chrome,new Connection(socket),folder);
}

module.exports={chromium:{launch}};
