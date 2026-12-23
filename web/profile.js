import {state,h,api,refresh,busy,toast,optionTags} from './ui.js';
import {profileListRow,bindProfileControls,phoneFields,languageRow,countryOptions} from './profile-controls.js';
import {raceFields} from './race-fields.js';
import {fileArea,bindFiles} from './documents.js';
import {mailboxButton,writingStyleSection,bindConnections} from './profile-connections.js';
import {entryFields,timelineRow,storedDate,readEducationDate,updateEntryDurations} from './profile-timeline.js';

const sections={education:['Education',entryFields.education],experiences:['Professional experience',entryFields.experiences],languages:['Languages',['name','proficiency']],websites:['Websites',['type','url']],authorizations:['Work authorization',['country','sponsorship_required','immigration_status','restrictions','clearances']],referrals:['Company referrals',['company','referrer','email']]};
const testScores={sat:'SAT',act:'ACT',gre:'GRE'};
const labels={legal_name:'Legal name',family_name:'Family name',preferred_name:'Preferred name · optional',email:'Email',street_address:'Street address',phone_type:'Phone type',city:'City',region:'State or region',postal_code:'Postal code · optional',country:'Country or area'};
const addLabels={education:'education',experiences:'experience',languages:'language',relative_companies:'company',websites:'website',authorizations:'work authorization',referrals:'referral'};
const confirmationTag='<span class="badge" data-profile-confirmation>Draft</span>';
const yesNo=[['unknown','Not answered'],['yes','Yes'],['no','No']];
const disclosures=[...yesNo,['decline','Prefer not to disclose']];
let draft=null;

// Native labeled controls keep the canonical profile editable without hidden guesses.
function field(name,key,value,options=null) {
  const label=h(labels[key]||key), id='profile-'+name.replaceAll('.','-');
  if(options)return `<label for="${id}">${label}<select id="${id}" name="${h(name)}">${optionTags(options,value)}</select></label>`;
  const type=key==='email'?'email':'text';
  const control=`<label for="${id}">${label}<input id="${id}" name="${h(name)}" type="${type}" value="${h(value)}" maxlength="10000"></label>`;
  return key==='email'?`<div class="email-field">${control}${mailboxButton()}</div>`:control;
}

// Repeated sections retain their labels and empty-state status.
function sectionMarkup(section,profile,embedded=false) {
  const companies=section==='relative_companies';
  const title=companies?'Relatives’ company affiliations':sections[section][0];
  const rows=(companies?profile.preferences[section]:profile[section])||[];
  const renderRow=entryFields[section]?timelineRow:profileListRow;
  const heading=embedded?'h3':'h2';
  return `<section class="${embedded?'profile-detail-list':'panel'}"><div class="panel-heading"><div><${heading}>${title}</${heading}></div>${embedded?'':confirmationTag}</div><div>${rows.map((row,index)=>renderRow(section,row,index,addLabels[section])).join('')||'<p class="muted small">No entries.</p>'}</div><button type="button" class="quiet profile-add" data-add="${section}">Add ${addLabels[section]}</button>${section==='education'?fileArea('transcript')+testScoreFields(profile.test_scores):''}</section>`;
}

// Yearly pay is stored as digits and shown with separators.
const salaryText=value=>/^\d+$/.test(value||'')?Number(value).toLocaleString('en-US'):value||'';

// Scores save with the profile, so they stay outside the transcript area, which saves at once.
function testScoreFields(scores={}) {
  return `<div class="profile-detail-list" data-test-scores><div class="panel-heading"><h3>SAT / ACT / GRE scores · optional</h3></div><div class="form-grid three">${Object.entries(testScores).map(([key,label])=>
    `<label for="profile-test-${key}">${label}<input id="profile-test-${key}" name="test_scores.${key}" value="${h(scores[key]||'')}" placeholder="Did not take" maxlength="50" autocomplete="off"></label>`).join('')}</div></div>`;
}

// Preserve nonrendered identity facts while reading explicit choices from the form.
function readForm(form) {
  const source=draft||state.data.profile,result={...source},values=new FormData(form);
  result.identity={street_address:'',postal_code:'',phone_country_code:'',...result.identity};
  for(const key of Object.keys(result.identity))if(values.has('identity.'+key))result.identity[key]=values.get('identity.'+key).trim();
  for(const [section,[,fields]] of Object.entries(sections)) {
    result[section]=[...form.querySelectorAll(`[data-row="${section}"]`)].map((_,index)=>readRow(form,values,section,index,fields));
  }
  result.authorizations.forEach((row,index)=>{
    const previous=source.authorizations[index];
    row.status=previous?.country===row.country?(previous.status||'unknown'):'unknown';
  });
  result.test_scores=Object.fromEntries(Object.keys(testScores).map(key=>[key,String(values.get('test_scores.'+key)||'').trim()]));
  result.skills=String(values.get('skills')||'').split(/[,\n]/).map(item=>item.trim()).filter(Boolean);
  result.preferences={levels:source.preferences.levels||[],disability:values.get('disability'),
    age_18_or_older:values.get('age_18_or_older')||'unknown',
    relative_companies:values.getAll('relative_companies').map(name=>name.trim()),
    disciplinary_action:values.get('disciplinary_action')||'unknown',veteran:values.get('veteran'),veteran_service:values.get('veteran_service')||'unknown',
    race:String(values.get('race')||'').trim(),ethnicity:String(values.get('ethnicity')||'').trim(),hispanic:values.get('hispanic'),gender:String(values.get('gender')||'').trim(),
    minimum_salary:String(values.get('minimum_salary')||'').replace(/[,\s$]/g,'').replace(/^0+/,'')};
  result.confirmed=values.has('confirmed');
  return result;
}

// Read every visible row field while preserving the existing education date controls.
function readRow(form,values,section,index,fields) {
  const row={};
  for(const key of fields) {
    const name=`${section}.${index}.${key}`,value=String(values.get(name)||'').trim();
    const date=['start','end'].includes(key);
    row[key]=key==='clearances'?value.split(',').filter(Boolean):section==='education'&&date?readEducationDate(form,name):entryFields[section]&&date?storedDate(value):value;
  }
  return row;
}

// Confirmation is reset by edits, so a previous confirmation cannot approve new facts.
export function renderProfile(root) {
  const profile={...(draft||state.data.profile)};
  const identity=['legal_name','family_name','preferred_name','email','phone','phone_type','street_address','city','region','postal_code','country'].map(key=>key==='phone'?phoneFields(profile.identity):field('identity.'+key,key,profile.identity[key]||'',key==='country'?countryOptions:key==='phone_type'?[['','Not specified'],['mobile','Mobile'],['home','Home / landline']]:null)).join('');
  root.innerHTML=`<div class="page-head"><h1>Profile</h1><a class="small" href="/api/profile/export" download="applydesk-profile.json">Export JSON</a></div>
    <form id="profile-form"><section class="panel"><div class="panel-heading"><div><h2>Personal details</h2></div>${confirmationTag}</div>
    <div class="form-grid three">${identity}${field('age_18_or_older','Are you 18 or older?',profile.preferences.age_18_or_older||'unknown',yesNo)}</div>${sectionMarkup('websites',profile,true)}${fileArea('resumes')}</section>${Object.keys(sections).filter(section=>!['languages','websites','referrals'].includes(section)).map(section=>sectionMarkup(section,profile)).join('')}${preferencesMarkup(profile)}<div class="form-footer"><label class="check-label"><input type="checkbox" name="confirmed" ${profile.confirmed?'checked':''}>I reviewed these facts and confirm they are accurate.</label><button class="primary" type="submit">Save profile</button></div></form>`;
  const form=root.querySelector('#profile-form');
  bindProfileControls(form);bindFiles(form);bindConnections(form);
  updateProfileBadges(form,profile.confirmed&&!draft);
  form.addEventListener('input',event=>captureProfileEdit(event,form));
  form.addEventListener('change',event=>captureProfileEdit(event,form));
  form.addEventListener('submit',event=>{event.preventDefault();saveProfile(form,root);});
  form.addEventListener('click',event=>handleProfileClick(event,form,root));
}

// Every major section shows saved confirmation; unsaved edits remain drafts until saved.
function updateProfileBadges(form,confirmed) {
  for(const badge of form.querySelectorAll('[data-profile-confirmation]')){
    badge.textContent=confirmed?'Confirmed':'Draft';
    badge.classList.toggle('ready',confirmed);
  }
}

// Capture changes once and update the visible controls without replacing focused fields.
function captureProfileEdit(event,form) {
  if(event.target.name==='veteran_service')updateVeteranFollowUp(form,event.target.value);
  if(event.target.name!=='confirmed')form.elements.confirmed.checked=false;
  draft=readForm(form);
  if(/^experiences\.\d+\.(start|end)$/.test(event.target.name))updateEntryDurations(form);
  updateProfileBadges(form,false);
}

// A non-veteran can answer once. Reopening the follow-up requires a fresh protected-status choice.
function updateVeteranFollowUp(form,service) {
  const followUp=form.querySelector('[data-protected-veteran]');
  const select=form.elements.namedItem('veteran');
  if(service==='no'&&select.value!=='decline')select.value='no';
  if(service!=='no'&&followUp.hidden&&select.value==='no')select.value='unknown';
  followUp.hidden=service==='no';
}

// Sensitive answers are optional and excluded from document and eligibility prompts.
function preferencesMarkup(profile) {
  const languages=(profile.languages||[]).map(languageRow).join('')||'<p class="muted small">No languages added.</p>';
  return `<section class="panel"><div class="panel-heading"><div><h2>Skills and preferences</h2></div>${confirmationTag}</div>
    <div class="form-grid"><label class="wide">Skills<textarea name="skills" rows="3" placeholder="Python, project management, financial modeling">${h((profile.skills||[]).join(', '))}</textarea></label></div><fieldset class="profile-languages"><legend>Languages</legend>${languages}<button type="button" class="quiet profile-add" data-add="languages">Add language</button></fieldset>${sectionMarkup('relative_companies',profile,true)}${sectionMarkup('referrals',profile,true)}${writingStyleSection()}</section>
    <section class="panel"><div class="panel-heading"><div><h2>Optional disclosures</h2></div>${confirmationTag}</div>
    <div class="form-grid">${field('disability','Disability',profile.preferences.disability,disclosures)}
    ${field('disciplinary_action','Disciplinary action',profile.preferences.disciplinary_action||'unknown',yesNo)}
    ${field('veteran_service','Are you a veteran?',profile.preferences.veteran_service||'unknown',disclosures)}
    <div data-protected-veteran ${profile.preferences.veteran_service==='no'?'hidden':''}>${field('veteran','Protected veteran status',profile.preferences.veteran,disclosures)}</div>${raceFields(profile.preferences)}${field('hispanic','Hispanic / Latino',profile.preferences.hispanic||'unknown',disclosures)}${field('gender','Gender',profile.preferences.gender||'')}${field('minimum_salary','Minimum desired salary · US dollars per year',salaryText(profile.preferences.minimum_salary))}</div></section>`;
}

// Removing and adding rows preserve every other unsaved form value.
function handleProfileClick(event,form,root) {
  const button=event.target.closest('button');
  if(!button?.dataset.add&&!button?.dataset.remove)return;
  draft=readForm(form);draft.confirmed=false;
  const section=button.dataset.add||button.dataset.remove;
  const rows=section==='relative_companies'?draft.preferences[section]:draft[section];
  if(button.dataset.add)rows.push(section==='relative_companies'?'':{});
  else rows.splice(Number(button.dataset.index),1);
  renderProfile(root);
}

// Profile saves are explicit and retain a draft if the local API rejects a field.
async function saveProfile(form,root) {
  await busy(form.querySelector('[type=submit]'),async()=>{
    const submitted=readForm(form),payload={...submitted};draft=submitted;
    payload.preferences={...submitted.preferences,relative_companies:[...new Set(submitted.preferences.relative_companies.filter(Boolean))]};
    for(const section of Object.keys(sections))payload[section]=payload[section].filter(row=>Object.entries(row).some(([key,value])=>key!=='status'&&(Array.isArray(value)?value.length:value)));
    const saved=await persistProfile(payload);await refresh();
    const current=form.isConnected?readForm(form):draft;
    if(JSON.stringify(current)!==JSON.stringify(submitted)){
      draft=current;toast('Profile saved. Your newer edits are still unsaved.');return;
    }
    draft=null;
    if(root.isConnected&&state.view==='profile')renderProfile(root);
    toast(saved.confirmed?'Profile confirmed and saved.':'Changes saved. Confirm your profile when ready to prepare applications.');
  });
}

// An older running server must never receive fields it would silently discard.
async function persistProfile(payload) {
  if(!Number.isInteger(state.data.profile_schema)||state.data.profile_schema<15){
    throw new Error('ApplyDesk needs a full restart to save these fields. Your edits are still on this page; keep a copy before quitting.');
  }
  const saved=await api('profile',payload);
  const complete=saved&&saved.confirmed===payload.confirmed&&Array.isArray(saved.skills)&&
    saved.identity&&typeof saved.identity==='object'&&!Array.isArray(saved.identity)&&
    saved.preferences&&typeof saved.preferences==='object'&&!Array.isArray(saved.preferences);
  if(!complete||!Number.isInteger(saved.revision)||saved.revision<=payload.revision){
    throw new Error('The profile save could not be verified. Your edits are still on this page.');
  }
  if(payload.identity.phone_type!==undefined&&saved.identity.phone_type!==payload.identity.phone_type)throw new Error('The phone type was not saved. Restart ApplyDesk and try again.');
  if(payload.identity.postal_code!==undefined&&saved.identity.postal_code!==payload.identity.postal_code)throw new Error('The postal code was not saved. Your edits are still on this page. Restart ApplyDesk and try again.');
  for(const key of ['disability','veteran','veteran_service','race','ethnicity','hispanic','gender','disciplinary_action','minimum_salary']){
    if(saved.preferences[key]!==payload.preferences[key])throw new Error('ApplyDesk did not retain your disclosures or minimum salary. Your edits are still on this page.');
  }
  if(Object.entries(payload.test_scores).some(([key,value])=>String(saved.test_scores?.[key]??'').toLowerCase()!==value.toLowerCase())){
    throw new Error('ApplyDesk did not retain your test scores. Your edits are still on this page. Restart ApplyDesk and try again.');
  }
  if(saved.preferences.age_18_or_older!==payload.preferences.age_18_or_older||
     JSON.stringify(saved.preferences.relative_companies)!==JSON.stringify(payload.preferences.relative_companies)){
    throw new Error('ApplyDesk did not retain your profile preferences. Your edits are still on this page.');
  }
  for(const [section,[,fields]] of Object.entries(sections)){
    const expected=payload[section],actual=saved[section];
    const retained=Array.isArray(actual)&&actual.length===expected.length&&expected.every((row,index)=>
      fields.every(key=>JSON.stringify(actual[index]?.[key])===JSON.stringify(row[key])));
    if(!retained)throw new Error('ApplyDesk did not retain every profile field. Your edits are still on this page. Restart ApplyDesk before retrying.');
  }
  if(saved.revision>=(state.data.profile?.revision??0))state.data.profile=saved;
  return saved;
}
