import assert from 'node:assert/strict';
import {test,beforeEach,afterEach} from 'node:test';
import {state,toast,refresh,upload} from '../web/ui.js';

let renderProfile,root,form,calls,server,respond,load=0;
const originalFormData=globalThis.FormData;

// Browser controls expose mutable values and listeners without requiring a DOM dependency.
function control(value='') {
  return {value,checked:false,disabled:false,textContent:'',innerHTML:'',tagName:'INPUT',
    addEventListener(){},setCustomValidity(){},classList:{toggle(){}},focus(){}};
}

// These facts independently describe old and new fields expected in the saved profile.
function sampleProfile() {
  return {identity:{legal_name:'Test Applicant',given_name:'Preserved hidden name',email:'test@example.invalid',
    phone:'',phone_country_code:'',street_address:'Saved street',postal_code:'00501'},confirmed:true,revision:4,transcript_id:'transcript',
    education:[],experiences:[{title:'Design intern',company:'Example employer',job_type:'Internship',
      start:'2025-06',end:'2025-08',location:'Remote',details:'Designed an accessible form.'}],
    projects:[{name:'Course tracker',start:'2024',end:'Present',details:'Saved project facts',url:'https://example.invalid'}],
    languages:[{name:'French',proficiency:''},{name:'English',proficiency:'Native or bilingual proficiency'}],
    industries:[{name:'Hardware',years:'0',levels:['Internship']}],websites:[],authorizations:[{country:'US',sponsorship_required:'no',status:'authorized_no_sponsor',immigration_status:'',restrictions:'',clearances:[]}],
    skills:['Python','Writing'],preferences:{levels:['Internship'],relative_companies:['Example & Co.'],disciplinary_action:'yes',disability:'decline',veteran:'no',veteran_service:'no',gender:'Male'}};
}

// FormData reads named controls exactly as profile.js does, including unchecked confirmation.
class FormValues {
  constructor(source){this.source=source;}
  has(name){return this.source.fields.has(name)&&(name!=='confirmed'||this.source.fields.get(name).checked);}
  get(name){return this.has(name)?this.source.fields.get(name).value:null;}
  getAll(name){return this.source.fields.get(name)?.value||[];}
}

// Build only the public form surface needed to dispatch real profile event handlers.
function profileForm(profile) {
  const fields=new Map(),rows={};
  for(const [key,value] of Object.entries(profile.identity))if(key!=='given_name')fields.set('identity.'+key,control(value));
  for(const section of ['education','experiences','languages','websites','authorizations']){
    rows[section]=(profile[section]||[]).map((record,index)=>{
      for(const [key,value] of Object.entries(record))fields.set(`${section}.${index}.${key}`,control(value));
      const duration=control();
      return {querySelector:selector=>selector.includes('.start')?fields.get(`${section}.${index}.start`):
        selector.includes('.end')?fields.get(`${section}.${index}.end`):duration};
    });
  }
  for(const [name,value] of Object.entries({skills:profile.skills.join(', '),disability:profile.preferences.disability,
    relative_companies:profile.preferences.relative_companies,disciplinary_action:profile.preferences.disciplinary_action,
    veteran:profile.preferences.veteran,veteran_service:profile.preferences.veteran_service,gender:profile.preferences.gender,
    minimum_salary:profile.preferences.minimum_salary||'',minimum_salary_currency:profile.preferences.minimum_salary_currency||'USD',confirmed:'on'}))fields.set(name,control(value));
  fields.get('confirmed').checked=profile.confirmed;
  fields.get('experiences.0.start').value='Jun 2025';fields.get('experiences.0.end').value='Aug 2025';
  const submit={...control(),tagName:'BUTTON',textContent:'Save profile'},tags=control();
  const files={...control(),querySelector:()=>({...control(),dataset:{}}),querySelectorAll:()=>[]};
  return {fields,handlers:{},isConnected:true,
    elements:{namedItem:name=>fields.get(name),confirmed:fields.get('confirmed')},
    addEventListener(type,handler){(this.handlers[type]??=[]).push(handler);},
    emit(type,event){this.handlers[type]?.forEach(handler=>handler(event));},
    querySelector:selector=>selector==='[type=submit]'?submit:selector.startsWith('[data-files')?files:tags,
    querySelectorAll:selector=>selector.startsWith('[data-row=')?rows[selector.slice(11,-2)]||[]:[]};
}

// Each test loads an independent draft module while retaining the real shared API functions.
beforeEach(async()=>{
  state.data={profile:sampleProfile(),jobs:[]};state.view='profile';
  server=structuredClone(state.data);calls=[];form=profileForm(state.data.profile);
  const elements=Object.fromEntries(['#job-count','#profile-indicator','#toast'].map(id=>[id,control()]));
  globalThis.window={addEventListener(){},dispatchEvent(){}};
  globalThis.document={querySelector:selector=>elements[selector]};
  globalThis.FormData=FormValues;
  root={isConnected:true,markup:'',querySelector:()=>form,querySelectorAll:()=>[],
    set innerHTML(value){this.markup=value;form.handlers={};},get innerHTML(){return this.markup;}};
  respond=async(path,payload)=>{
    if(path==='/api/profile')server.profile={...structuredClone(payload),revision:5};
    return {ok:true,data:structuredClone(path==='/api/state'?server:server.profile)};
  };
  globalThis.fetch=async(path,options={})=>{
    const payload=options.body?JSON.parse(options.body):undefined;calls.push({path,payload});
    const result=await respond(path,payload);
    return {ok:result.ok,json:async()=>result.data};
  };
  ({renderProfile}=await import(`../web/profile.js?test=${++load}`));
  renderProfile(root);
});

afterEach(()=>{clearTimeout(toast.timer);globalThis.FormData=originalFormData;});

// Native form submission must carry new fields and preserve facts not currently rendered.
test('save preserves new profile fields, canonical months, and hidden identity facts',async()=>{
  const original=sampleProfile();
  form.emit('submit',{preventDefault(){}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(calls.map(call=>call.path),['/api/profile','/api/state']);
  const saved=calls[0].payload;
  for(const section of ['experiences','projects','languages','skills','authorizations'])assert.deepEqual(saved[section],original[section]);
  assert.equal(saved.identity.given_name,'Preserved hidden name');
  assert.equal(saved.identity.postal_code,'00501');
  assert.match(root.innerHTML,/>Postal code<input /);
  assert.match(root.innerHTML,/name="identity.postal_code" type="text" value="00501"/);
  assert.equal(saved.transcript_id,'transcript');
  assert.equal(saved.confirmed,true);
  assert.equal(saved.preferences.gender,'Male');
  assert.equal(saved.preferences.veteran_service,'no');
  assert.deepEqual(saved.preferences.relative_companies,['Example & Co.']);
  assert.equal(saved.preferences.disciplinary_action,'yes');
  assert.match(root.innerHTML,/name="gender" type="text" value="Male"/);
  assert.deepEqual(saved.industries,original.industries);
  assert.doesNotMatch(root.innerHTML,/>Projects<|name="projects\./);
  assert.ok(root.innerHTML.indexOf('name="skills"')<root.innerHTML.indexOf('name="languages.0.name"'));
  assert.match(root.innerHTML,/name="languages\.0\.proficiency"><option value="">Select proficiency/);
});

// A save rebuilds the preferences from the controls on the page, so regrouping may not drop or repeat one.
test('personal details holds contact, address and disclosures before websites and resumes',()=>{
  const names=(prefix,keys)=>keys.map(key=>`name="${prefix}${key}"`);
  const order=['<h2>Personal details</h2>','<h3 class="group-title">Contact</h3>',
    ...names('identity.',['legal_name','family_name','preferred_name','email','phone_country_code','phone','phone_type']),
    '<h3 class="group-title">Address</h3>',...names('identity.',['street_address','city','region','postal_code','country']),
    '<h3>Optional information</h3>',...names('',['age_18_or_older','drivers_license','drivers_license_state','minimum_salary_currency','minimum_salary','willing_to_relocate']),'<h3>Optional disclosures</h3>',...names('',['disability','hispanic','race','ethnicity','gender','pronouns','disciplinary_action','disciplinary_kind','veteran_service','veteran']),
    '<h3>Websites</h3>','data-files="resumes"','<h2>Education</h2>','<h2>Professional experience</h2>','<h2>Work authorization</h2>',
    '<h2>Skills and preferences</h2>','name="skills"','<legend>Languages</legend>','<h3>Relatives’ company affiliations</h3>',
    '<h3>Company referrals</h3>','<h3>Writing style · optional</h3>','class="form-footer"'];
  const html=root.innerHTML,count=text=>html.split(text).length-1,positions=order.map(text=>html.indexOf(text));
  assert.deepEqual(order.filter(text=>count(text)!==1),[]);
  assert.deepEqual(positions,positions.toSorted((a,b)=>a-b));
  assert.equal(count('data-profile-confirmation'),5);
  assert.equal(count('Optional disclosures'),1);
  assert.doesNotMatch(html,/Postal code · optional/);
});

// The button beside Email names the state of the Google sign-in, with the address escaped in its tooltip.
test('the email button reads Connect, Connected or Reconnect',()=>{
  const google={google_ready:true,expired:false};
  for(const [mailbox,label,title] of [[undefined,'Connect','Let your agent read the emails that arrive while it works on a job'],
    [{...google,connected:false,address:''},'Connect','Let your agent read the emails that arrive while it works on a job'],
    [{...google,connected:true,address:'a<b>@example.invalid'},'Connected','Connected to a&lt;b&gt;@example.invalid'],
    [{...google,connected:true,address:'a@example.invalid',expired:true},'Reconnect','Your Google sign-in has expired']]){
    state.data.mailbox=mailbox;
    renderProfile(root);
    assert.ok(root.innerHTML.includes(`<button type="button" class="quiet" data-mailbox title="${title}">${label}</button>`),label);
  }
});

// A refused import says why in the service's own words.
test('a refused resume import shows the reason given',async t=>{
  t.mock.timers.enable({apis:['setTimeout']});
  globalThis.FileReader=class {readAsDataURL() {this.result='data:application/pdf;base64,QUJD';queueMicrotask(()=>this.onload());}};
  t.after(()=>{delete globalThis.FileReader;});
  const refusal='Choose an active uploaded resume.';
  respond=async path=>({ok:true,data:path==='/api/import'?{task:'import'}:{...server,tasks:[{id:'import',status:'error',message:refusal}]}});
  const outcome=assert.rejects(upload({name:'Resume.pdf',size:3},'resume',{replace:'earlier'}),{message:refusal});
  await new Promise(resolve=>setImmediate(resolve));
  t.mock.timers.tick(700);
  await outcome;
  assert.deepEqual(calls[0],{path:'/api/import',payload:{replace:'earlier',filename:'Resume.pdf',kind:'resume',data:'QUJD'}});
});

// Every import is the service's one task, so a second file waits until the page has read the result of the first.
test('a second file is refused until the first one has its own result',async t=>{
  t.mock.timers.enable({apis:['setTimeout']});
  globalThis.FileReader=class {readAsDataURL() {this.result='data:application/pdf;base64,QUJD';queueMicrotask(()=>this.onload());}};
  t.after(()=>{delete globalThis.FileReader;});
  let imports=0;
  respond=async path=>path!=='/api/import'?{ok:true,data:{...server,tasks:[{id:'import',status:'done',result:{id:'one'}}]}}:
    ++imports===2?{ok:false,data:{error:'Two files at once.'}}:{ok:true,data:{task:'import'}};
  const file={name:'Transcript.pdf',size:3},first=upload(file,'transcript',{school_id:'a'});
  await assert.rejects(upload(file,'transcript',{school_id:'b'}),/Another task is running/);
  assert.equal(imports,1);
  await new Promise(resolve=>setImmediate(resolve));
  t.mock.timers.tick(700);
  assert.deepEqual(await first,{id:'one'});
  await assert.rejects(upload(file,'transcript',{school_id:'b'}),/Two files at once/);  // The page lets it through again.
});

// A failed save cannot erase the local draft or turn an edit into a confirmed fact.
test('rejected save retains edited values when the profile renders again',async()=>{
  form.fields.get('experiences.0.title').value='New unsaved title';
  form.fields.get('experiences.0.start').value='Spring 2024';
  form.emit('input',{target:{name:'experiences.0.title'}});
  respond=async()=>({ok:false,data:{error:'Rejected field'}});
  form.emit('submit',{preventDefault(){}});
  await new Promise(resolve=>setImmediate(resolve));
  renderProfile(root);
  assert.match(root.innerHTML,/value="New unsaved title"/);
  assert.match(root.innerHTML,/value="Spring 2024"/);
  assert.equal(calls[0].payload.confirmed,false);
  assert.equal(document.querySelector('#toast').textContent,'Rejected field');
});

// Input during an outstanding request belongs to the next save, not to the completed snapshot.
test('edits made during a save remain unsaved and survive rerendering',async()=>{
  let acknowledge;
  respond=(path,payload)=>path==='/api/profile'?new Promise(resolve=>{acknowledge=()=>{
    server.profile={...payload,revision:5};resolve({ok:true,data:structuredClone(server.profile)});
  };}):Promise.resolve({ok:true,data:server});
  form.emit('submit',{preventDefault(){}});
  form.fields.get('experiences.0.location').value='New location typed while saving';
  form.fields.get('languages.0.proficiency').value='Professional working proficiency';
  form.emit('input',{target:{name:'experiences.0.location'}});
  acknowledge();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(calls[0].payload.experiences[0].location,'Remote');
  assert.equal(calls[0].payload.languages[0].proficiency,'');
  assert.equal(server.profile.confirmed,true);
  renderProfile(root);
  assert.match(root.innerHTML,/value="New location typed while saving"/);
  assert.match(root.innerHTML,/value="Professional working proficiency" selected/);
  assert.match(root.innerHTML,/>Draft<\/span>/);
  assert.equal(document.querySelector('#toast').textContent,'Profile saved. Your newer edits are still unsaved.');
});

// Rebuilding rows after Add must not discard other fields the user has not saved yet.
test('adding a language retains unsaved experience edits',()=>{
  form.fields.get('experiences.0.job_type').value='Part-time';
  form.fields.get('experiences.0.details').value='Changed experience details';
  const button={dataset:{add:'languages'}};
  form.emit('click',{target:{closest:selector=>selector==='button'?button:null}});
  assert.match(root.innerHTML,/value="Part-time"/);
  assert.match(root.innerHTML,/>Changed experience details<\/textarea>/);
  assert.match(root.innerHTML,/name="languages\.2\.name"/);
  assert.deepEqual(calls,[]);
});

// Real save handlers and an independently delayed poll must retain the canonical saved profile.
test('a late poll cannot erase the canonical save response after the draft clears',async()=>{
  const stale=structuredClone(server);let finishPoll,stateRequests=0;
  respond=async(path,payload)=>{
    if(path==='/api/profile'){
      server.profile={...structuredClone(payload),revision:5};
      return {ok:true,data:structuredClone(server.profile)};
    }
    if(++stateRequests===1)return new Promise(resolve=>{finishPoll=()=>resolve({ok:true,data:stale});});
    return {ok:true,data:structuredClone(server)};
  };
  form.fields.get('languages.0.name').value='German';
  form.emit('input',{target:{name:'languages.0.name'}});
  const poll=refresh();
  form.emit('submit',{preventDefault(){}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(state.data.profile.revision,5);
  finishPoll();await poll;
  renderProfile(root);
  assert.equal(state.data.profile.languages[0].name,'German');
  assert.match(root.innerHTML,/value="German"/);
  assert.match(document.querySelector('#toast').textContent,/Changes saved/);
});
