import {state,h,api,refresh,busy,toast,optionTags} from './ui.js';
import {profileListRow,bindProfileControls,phoneFields,salaryFields,languageRow,countryOptions} from './profile-controls.js';
import {raceFields} from './race-fields.js';
import {bindFiles} from './documents.js';
import {mailboxButton,writingStyleSection,bindConnections} from './profile-connections.js';
import {timelineRow,educationMarkup,storedDate,readEducationDate,updateEntryDurations} from './profile-timeline.js';

// Degrees share the school name, ID and transcript stored on the surrounding school.
const degreeFields=['degree','field','gpa','gpa_scale','start','end','coursework'];
const sections={
  education:['Education',degreeFields],
  experiences:['Professional experience',['title','company','job_type','start','end','location','details']],
  languages:['Languages',['name','proficiency']],
  websites:['Websites',['type','url']],
  authorizations:['Work authorization',['country','sponsorship_required','immigration_status','restrictions','clearances']],
  referrals:['Company referrals',['company','referrer','email']]
};
const testScores={sat:'SAT',act:'ACT',gre:'GRE'};
const labels={legal_name:'Legal name',family_name:'Family name',preferred_name:'Preferred name · optional',email:'Email',street_address:'Street address',phone_type:'Phone type',city:'City',region:'State or region',postal_code:'Postal code',country:'Country or area'};
const identityGroups=[['Contact',['legal_name','family_name','preferred_name','email','phone','phone_type']],['Address',['street_address','city','region','postal_code','country']]];
const phoneTypes=[['','Not specified'],['mobile','Mobile'],['home','Home / landline']];
const addLabels={education:'education',experiences:'experience',relative_companies:'company',websites:'website',authorizations:'work authorization',referrals:'referral'};
const confirmationTag='<span class="badge" data-profile-confirmation>Draft</span>';
const yesNo=[['unknown','Not answered'],['yes','Yes'],['no','No']];
const disclosures=[...yesNo,['decline','Prefer not to disclose']];
const disciplinaryKinds=[['','Not specified'],['academic','Academic'],['workplace','Workplace'],['both','Both']];
const usStates=['Alabama', 'Alaska', 'Arizona', 'Arkansas', 'California', 'Colorado', 'Connecticut', 'Delaware', 'District of Columbia', 'Florida', 'Georgia', 'Hawaii', 'Idaho', 'Illinois', 'Indiana', 'Iowa', 'Kansas', 'Kentucky', 'Louisiana', 'Maine', 'Maryland', 'Massachusetts', 'Michigan', 'Minnesota', 'Mississippi', 'Missouri', 'Montana', 'Nebraska', 'Nevada', 'New Hampshire', 'New Jersey', 'New Mexico', 'New York', 'North Carolina', 'North Dakota', 'Ohio', 'Oklahoma', 'Oregon', 'Pennsylvania', 'Rhode Island', 'South Carolina', 'South Dakota', 'Tennessee', 'Texas', 'Utah', 'Vermont', 'Virginia', 'Washington', 'West Virginia', 'Wisconsin', 'Wyoming'];
let draft=null;
// The veteran answer as this page last knew it to be saved; it is the one answer here that the agent can record.
let savedService;
const serviceAnswer=()=>state.data.profile.preferences.veteran_service||'unknown';

// Native labeled controls keep the canonical profile editable without hidden guesses.
function field(name,key,value,options=null) {
  const label=h(labels[key]||key), id='profile-'+name.replaceAll('.','-');
  if(options)return `<label for="${id}">${label}<select id="${id}" name="${h(name)}">${optionTags(options,value)}</select></label>`;
  const type=key==='email'?'email':'text';
  const control=`<label for="${id}">${label}<input id="${id}" name="${h(name)}" type="${type}" value="${h(value)}" maxlength="10000"></label>`;
  return key==='email'?`<div class="email-field">${control}${mailboxButton()}</div>`:control;
}

// Contact and Address are plain groups of identity facts under a small heading each.
function identityGroup([title,keys],identity) {
  const cells=keys.map(key=>key==='phone'?phoneFields(identity):field('identity.'+key,key,identity[key]||'',key==='country'?countryOptions:key==='phone_type'?phoneTypes:null)).join('');
  return `<div class="profile-group"><h3 class="group-title">${title}</h3><div class="form-grid three">${cells}</div></div>`;
}

// Practical answers many forms ask for. The state of a licence is asked only of someone whose address is in the US.
function informationMarkup(preferences,identity) {
  const state=preferences.drivers_license_state||'',states=state&&!usStates.includes(state)?[...usStates,state]:usStates;
  const licensed=preferences.drivers_license==='yes'&&identity.country==='US';
  return `<section class="profile-detail-list"><div class="panel-heading"><div><h3>Optional information</h3></div></div>
    <div class="form-grid three">${field('age_18_or_older','Are you 18 or older?',preferences.age_18_or_older||'unknown',yesNo)}
    <div class="follow-up-fields">${field('drivers_license','Valid driver’s license',preferences.drivers_license||'unknown',yesNo)}
      <div data-license-state ${licensed?'':'hidden'}>${field('drivers_license_state','State of issue',state,[['','Select state'],...states])}</div>
    </div>
    ${salaryFields(preferences)}
    ${field('willing_to_relocate','Willing to relocate',preferences.willing_to_relocate||'unknown',yesNo)}
    </div></section>`;
}

// Sensitive answers are optional and excluded from document and eligibility prompts.
function disclosuresMarkup(preferences) {
  return `<section class="profile-detail-list"><div class="panel-heading"><div><h3>Optional disclosures</h3></div></div>
    <div class="form-grid three">${field('disability','Disability',preferences.disability,disclosures)}
    ${field('hispanic','Hispanic / Latino',preferences.hispanic||'unknown',disclosures)}${raceFields(preferences)}${field('gender','Gender',preferences.gender||'')}
    <label for="profile-pronouns">Pronouns<input id="profile-pronouns" name="pronouns" type="text" value="${h(preferences.pronouns||'')}" maxlength="200" autocomplete="off"></label>
    <div class="veteran-fields discipline-fields">${field('disciplinary_action','Disciplinary action',preferences.disciplinary_action||'unknown',yesNo)}
      <div data-disciplinary-kind ${preferences.disciplinary_action==='yes'?'':'hidden'}>${field('disciplinary_kind','Academic or workplace',preferences.disciplinary_kind||'',disciplinaryKinds)}</div>
    </div>
    <div class="veteran-fields">${field('veteran_service','Are you a veteran?',preferences.veteran_service||'unknown',disclosures)}
      <div data-protected-veteran ${preferences.veteran_service==='no'?'hidden':''}>${field('veteran','Protected veteran status',preferences.veteran,disclosures)}</div>
    </div></div></section>`;
}

// Repeated sections retain their labels and empty-state status.
function sectionMarkup(section,profile,embedded=false) {
  const companies=section==='relative_companies';
  const title=companies?'Relatives’ company affiliations':sections[section][0];
  const rows=(companies?profile.preferences[section]:profile[section])||[];
  const renderRow=section==='experiences'?timelineRow:profileListRow;
  const entries=section==='education'?educationMarkup(rows):rows.map((row,index)=>renderRow(section,row,index,addLabels[section])).join('');
  const heading=embedded?'h3':'h2';
  return `<section class="${embedded?'profile-detail-list':'panel'}"><div class="panel-heading"><div><${heading}>${title}</${heading}></div>${embedded?'':confirmationTag}</div><div>${entries||'<p class="muted small">No entries.</p>'}</div><button type="button" class="quiet profile-add" data-add="${section}">Add ${addLabels[section]}</button>${section==='education'?testScoreFields(profile.test_scores):''}</section>`;
}

// Scores save with the profile, so they stay outside the transcript area, which saves at once.
function testScoreFields(scores={}) {
  return `<div class="profile-detail-list" data-test-scores><div class="panel-heading"><h3>SAT / ACT / GRE scores · optional</h3></div><div class="form-grid three">${Object.entries(testScores).map(([key,label])=>
    `<label for="profile-test-${key}">${label}<input id="profile-test-${key}" name="test_scores.${key}" value="${h(scores[key]||'')}" placeholder="Did not take" maxlength="50" autocomplete="off"></label>`).join('')}</div></div>`;
}

// Preserve nonrendered identity facts while reading explicit choices from the form.
function readForm(form) {
  const source=draft||state.data.profile,result={...source},values=new FormData(form);
  result.identity={...result.identity};
  for(const key of Object.keys(result.identity))if(values.has('identity.'+key))result.identity[key]=values.get('identity.'+key).trim();
  for(const [section,[,fields]] of Object.entries(sections)) {
    const rows=[...form.querySelectorAll(`[data-row="${section}"]`)];
    if(section==='education')rows.sort((a,b)=>a.dataset.index-b.dataset.index);
    result[section]=rows.map((node,index)=>readRow(form,values,section,index,fields,node));
  }
  result.authorizations.forEach((row,index)=>{
    const previous=source.authorizations[index];
    row.status=previous?.country===row.country?(previous.status||'unknown'):'unknown';
  });
  result.test_scores=Object.fromEntries(Object.keys(testScores).map(key=>[key,String(values.get('test_scores.'+key)||'').trim()]));
  result.skills=String(values.get('skills')||'').split(/[,\n]/).map(item=>item.trim()).filter(Boolean);
  result.preferences={disability:values.get('disability'),
    age_18_or_older:values.get('age_18_or_older')||'unknown',
    relative_companies:values.getAll('relative_companies').map(name=>name.trim()),
    disciplinary_action:values.get('disciplinary_action')||'unknown',
    disciplinary_kind:values.get('disciplinary_action')==='yes'?String(values.get('disciplinary_kind')||''):'',
    pronouns:String(values.get('pronouns')||'').trim(),
    drivers_license:values.get('drivers_license')||'unknown',willing_to_relocate:values.get('willing_to_relocate')||'unknown',
    drivers_license_state:values.get('drivers_license')==='yes'&&values.get('identity.country')==='US'?String(values.get('drivers_license_state')||''):'',
    minimum_salary_currency:values.get('minimum_salary_currency')||'USD',veteran:values.get('veteran'),veteran_service:values.get('veteran_service')||'unknown',
    race:String(values.get('race')||'').trim(),ethnicity:String(values.get('ethnicity')||'').trim(),hispanic:values.get('hispanic'),gender:String(values.get('gender')||'').trim(),
    minimum_salary:String(values.get('minimum_salary')||'').replace(/[,\s$]/g,'').replace(/^0+/,'')};
  result.confirmed=values.has('confirmed');
  return result;
}

// Read every visible row field while preserving the existing education date controls.
function readRow(form,values,section,index,fields,node) {
  const row={};
  for(const key of fields) {
    const name=`${section}.${index}.${key}`,date=key==='start'||key==='end';
    if(section==='education'&&date){
      row[key]=readEducationDate(form,name);
      continue;
    }
    const value=String(values.get(name)||'').trim();
    if(key==='clearances')row[key]=value.split(',').filter(Boolean);
    else row[key]=date?storedDate(value):value;
  }
  if(section==='education'){
    const school=node.closest('[data-school]');
    row.institution=school.querySelector('.entry-title input').value.trim();
    row.school_id=school.dataset.school;
    row.transcript_id=school.dataset.transcript;
  }
  return row;
}

// Confirmation is reset by edits, so a previous confirmation cannot approve new facts.
export function renderProfile(root) {
  const profile=draft||state.data.profile;
  savedService=serviceAnswer();
  root.innerHTML=`<div class="page-head"><h1>Profile</h1><a class="small" href="/api/profile/export" download="applydesk-profile.json">Export JSON</a></div>
    <form id="profile-form"><section class="panel"><div class="panel-heading"><div><h2>Personal details</h2></div>${confirmationTag}</div>
    ${identityGroups.map(group=>identityGroup(group,profile.identity)).join('')}${informationMarkup(profile.preferences,profile.identity)}${disclosuresMarkup(profile.preferences)}${sectionMarkup('websites',profile,true)}
    <div class="profile-detail-list" data-files="resumes"></div></section>
    ${Object.keys(sections).filter(section=>!['languages','websites','referrals'].includes(section)).map(section=>sectionMarkup(section,profile)).join('')}
    ${preferencesMarkup(profile)}<div class="form-footer"><label class="check-label"><input type="checkbox" name="confirmed" ${profile.confirmed?'checked':''}>I reviewed these facts and confirm they are accurate.</label><button class="primary" type="submit">Save profile</button></div></form>`;
  const form=root.querySelector('#profile-form');
  bindProfileControls(form);bindConnections(form);
  bindFiles(form,pending=>{
    if(pending||draft)draft=readForm(form);
    if(pending)updateProfileBadges(form,false);
  });
  updateProfileBadges(form,profile.confirmed&&!draft);
  form.addEventListener('input',event=>captureProfileEdit(event,form));
  form.addEventListener('change',event=>captureProfileEdit(event,form));
  form.addEventListener('submit',event=>{event.preventDefault();saveProfile(form,root);});
  form.addEventListener('click',event=>handleProfileClick(event,form,root));
}

// Show an answer the agent recorded meanwhile, unless the user changed it here, so that the next save keeps it.
export function syncProfile() {
  const earlier=savedService,answer=serviceAnswer();savedService=answer;
  if(earlier===undefined||earlier===answer)return;
  if(draft?.preferences.veteran_service===earlier)draft.preferences.veteran_service=answer;
  const form=document.querySelector('#profile-form'),select=form?.elements.namedItem('veteran_service');
  if(select?.value!==earlier)return;
  select.value=answer;
  form.querySelector('[data-protected-veteran]').hidden=answer==='no';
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
  // Ask for the state of issue only for a licensed driver with a US address.
  if(['drivers_license','identity.country'].includes(event.target.name)){
    const followUp=form.querySelector('[data-license-state]');
    followUp.hidden=!(form.elements.namedItem('drivers_license').value==='yes'&&form.elements.namedItem('identity.country').value==='US');
    if(followUp.hidden)form.elements.namedItem('drivers_license_state').value='';
  }
  // A Yes opens the follow-up beside it; any other answer closes it and drops its choice.
  if(event.target.name==='disciplinary_action'){
    const followUp=form.querySelector('[data-disciplinary-kind]');
    followUp.hidden=event.target.value!=='yes';
    if(followUp.hidden)form.elements.namedItem('disciplinary_kind').value='';
  }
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

// The last section holds the lists that fit no other one; its writing guide saves apart from the profile.
function preferencesMarkup(profile) {
  const languages=(profile.languages||[]).map(languageRow).join('')||'<p class="muted small">No languages added.</p>';
  return `<section class="panel"><div class="panel-heading"><div><h2>Skills and preferences</h2></div>${confirmationTag}</div>
    <div class="form-grid"><label class="wide">Skills<textarea name="skills" rows="3" placeholder="Python, project management, financial modeling">${h((profile.skills||[]).join(', '))}</textarea></label></div><fieldset class="profile-languages"><legend>Languages</legend>${languages}<button type="button" class="quiet profile-add" data-add="languages">Add language</button></fieldset>${sectionMarkup('relative_companies',profile,true)}${sectionMarkup('referrals',profile,true)}${writingStyleSection()}</section>`;
}

// Removing and adding rows preserve every other unsaved form value.
function handleProfileClick(event,form,root) {
  const button=event.target.closest('button');
  const {add,remove,addDegree,removeSchool,index}=button?.dataset||{};
  if(!add&&!remove&&!addDegree&&!removeSchool)return;
  draft=readForm(form);draft.confirmed=false;
  let focus;
  if(addDegree){
    const rows=draft.education;
    const last=rows.findLastIndex(row=>row.school_id===addDegree);
    const {school_id,institution,transcript_id}=rows[last];
    rows.splice(last+1,0,{school_id,institution,transcript_id});
    focus=`education.${last+1}.degree`;
  }else if(removeSchool){
    draft.education=draft.education.filter(row=>row.school_id!==removeSchool);
  }else if(add==='education'){
    focus=`education.${draft.education.length}.institution`;
    draft.education.push({school_id:crypto.randomUUID()});
  }else{
    const section=add||remove;
    const rows=section==='relative_companies'?draft.preferences[section]:draft[section];
    if(add)rows.push(section==='relative_companies'?'':{});
    else rows.splice(Number(index),1);
  }
  renderProfile(root);
  if(focus)root.querySelector(`[name="${focus}"]`).focus();
}

// Empty degree placeholders do not create extra education records.
function filledRows(section,rows) {
  if(section!=='education')return rows.filter(row=>Object.entries(row).some(([key,value])=>key!=='status'&&(Array.isArray(value)?value.length:value)));
  const hasDetails=row=>degreeFields.some(key=>row[key]);
  const occupied=new Set(rows.filter(hasDetails).map(row=>row.school_id));
  return rows.filter(row=>{
    if(hasDetails(row))return true;
    if(occupied.has(row.school_id)||(!row.institution&&!row.transcript_id))return false;
    occupied.add(row.school_id);
    return true;
  });
}

// Profile saves are explicit and retain a draft if the local API rejects a field.
async function saveProfile(form,root) {
  await busy(form.querySelector('[type=submit]'),async()=>{
    const submitted=readForm(form),payload={...submitted};draft=submitted;
    payload.preferences={...submitted.preferences,relative_companies:[...new Set(submitted.preferences.relative_companies.filter(Boolean))]};
    for(const section of Object.keys(sections))payload[section]=filledRows(section,payload[section]);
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

// The service answers with the profile as saved; a poll answered earlier must not put an older one back.
async function persistProfile(payload) {
  const saved=await api('profile',payload);
  if(saved.revision>=(state.data.profile?.revision??0))state.data.profile=saved;
  return saved;
}
