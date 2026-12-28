import {h,modal,optionTags} from './ui.js';
import {callingRegions} from './calling-regions.js';
import {bindRace} from './race-fields.js';

const countries='AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW'.split(' ');
const regionNames=new Intl.DisplayNames(['en'],{type:'region'});
export const countryOptions=[['','Select country or area'],...countries.map(code=>[code,regionNames.of(code)]).sort((a,b)=>a[1].localeCompare(b[1]))];
const jobLevels=['Internship','Entry level','Associate','Mid level','Senior','Lead','Manager','Director','Executive'];

const sponsorshipChoices=[['','Choose sponsorship'],['no','No sponsorship needed'],['yes','Sponsorship needed']];
const websiteTypes=[['','Choose website type'],'LinkedIn',['Portfolio','Personal / portfolio'],'GitHub','Handshake','Indeed'];

// Compact profile lists share the same editing layout and removal control.
export function profileListRow(section,row,index,entryLabel) {
  const prefix=`profile-${section}-${index}`,name=`${section}.${index}`;
  const control=(key,label,id=key)=>`id="${prefix}-${id}" name="${name}.${key}" aria-label="${label}"`;
  let primary,secondary,extra='',rowClass='';
  if(section==='relative_companies'){
    primary=`<input name="relative_companies" aria-label="Company name" value="${h(row)}" placeholder="Company name" maxlength="10000">`;
  }else if(section==='websites'){
    rowClass=' website-list-row';
    primary=`<select ${control('type','Website type')}>${optionTags(websiteTypes,row.type)}</select>`;
    secondary=`<input ${control('url','Website URL')} type="url" value="${h(row.url)}" placeholder="https://" maxlength="10000">`;
  }else if(section==='referrals'){
    rowClass=' referral-list-row';
    primary=`<input ${control('company','Company that you were referred to')} value="${h(row.company)}" placeholder="Company name" maxlength="500">`;
    secondary=`<input ${control('referrer','Referrer’s name')} value="${h(row.referrer)}" placeholder="Referrer’s name" maxlength="500"><span aria-hidden="true">·</span><input ${control('email','Referrer’s work email')} type="email" value="${h(row.email)}" placeholder="Their work email · optional" maxlength="500">`;
  }else{
    const sponsorship=row.sponsorship_required||'';
    primary=`<select ${control('country','Country or area')}>${optionTags(countryOptions,row.country)}</select>`;
    secondary=`<select ${control('sponsorship_required','If sponsorship is needed','sponsorship')}>${optionTags(sponsorshipChoices,sponsorship)}</select>`;
    extra=authorizationControls(row,index,row.country==='US'&&sponsorship==='no');
  }
  const secondaryField=secondary?`<span aria-hidden="true">·</span><div class="list-secondary">${secondary}</div>`:'';
  return `<div class="profile-list-row${rowClass}" data-row="${section}"><div class="list-primary">${primary}</div>${secondaryField}${extra}
    <button type="button" class="list-remove quiet danger" data-remove="${section}" data-index="${index}" aria-label="Remove ${entryLabel} entry ${index+1}">Remove</button></div>`;
}

// Native disclosure and checkboxes provide a keyboard-accessible multiple-selection dropdown.
export function levelPicker(selected) {
  const selectedNames=new Set(selected.map(level=>level.toLowerCase()));
  const levels=[...jobLevels,...selected.filter(level=>!jobLevels.some(item=>item.toLowerCase()===level.toLowerCase()))];
  return `<details class="level-picker"><summary aria-label="Choose job levels sought"><span class="level-tags"></span><span aria-hidden="true">⌄</span></summary>
    <div class="level-menu">${levels.map(level=>`<label class="check-label"><input type="checkbox" value="${h(level)}" ${selectedNames.has(level.toLowerCase())?'checked':''}>${h(level)}</label>`).join('')}</div></details>`;
}

// Proficiency stays optional and user-supplied; an import can retain its original wording.
export function languageRow(row,index) {
  const choices=['Elementary proficiency','Limited working proficiency','Professional working proficiency','Full professional proficiency','Native or bilingual proficiency'];
  if(row.proficiency&&!choices.includes(row.proficiency))choices.push(row.proficiency);
  return `<div class="language-row" data-row="languages"><label class="sr-only" for="language-${index}">Language</label><input id="language-${index}" name="languages.${index}.name" value="${h(row.name||'')}" placeholder="Language" maxlength="500"><span aria-hidden="true">·</span><label class="sr-only" for="proficiency-${index}">Proficiency</label><select id="proficiency-${index}" name="languages.${index}.proficiency"><option value="">Select proficiency</option>${optionTags(choices,row.proficiency)}</select><button type="button" class="row-remove quiet danger" data-remove="languages" data-index="${index}" aria-label="Remove language entry ${index+1}">Remove</button></div>`;
}

const statuses=[['','Choose status'],['us_citizen','US citizen'],['us_national','US national'],
  ['permanent_resident','Permanent resident'],['f1_opt','F-1 OPT'],['f1_stem_opt','F-1 STEM OPT'],
  ['f1_cpt','F-1 CPT'],['other_work_authorized','Other work-authorized status'],['other_unsure','Other / unsure']];

// Values match the server's list. A No answer cannot stand beside an active clearance.
const noClearance=['No - eligible and willing to get one','No - not seeking one'],pastClearance='Previously held - now inactive';
const clearances=[...noClearance,'Public Trust','Confidential','Secret','Top Secret','Top Secret/SCI','DOE L','DOE Q',pastClearance];
const allowsClearance=status=>['us_citizen','us_national'].includes(status);
const showsRestrictions=status=>['other_work_authorized','other_unsure'].includes(status);

// Hidden fields retain the user's explicit choices in the same unsaved profile draft.
function authorizationControls(row,index,active) {
  const status=active?row.immigration_status||'':'',restrictions=active?row.restrictions||'':'';
  const label=statuses.find(([value])=>value===status)?.[1]||'',held=allowsClearance(status)?(row.clearances||[]).join(','):'';
  return `<input type="hidden" name="authorizations.${index}.immigration_status" value="${h(status)}">
    <input type="hidden" name="authorizations.${index}.restrictions" value="${h(restrictions)}">
    <input type="hidden" name="authorizations.${index}.clearances" value="${h(held)}">
    <button type="button" class="quiet authorization-status" data-us-status aria-haspopup="dialog" ${active?'':'hidden'}>${h(status?label:'Add US status')}</button>`;
}

// Only the edited picker needs its selected tags refreshed.
export function updateLevelTags(picker) {
  const selected=[...picker.querySelectorAll('input:checked')];
  picker.querySelector('.level-tags').innerHTML=selected.map(input=>`<span class="level-tag">${h(input.value)}</span>`).join('')||'Job levels sought';
}

// Country and sponsorship changes clear inactive details before the form reads its draft.
export function bindProfileControls(form) {
  bindPhone(form);bindRace(form);
  form.addEventListener('keydown',event=>{
    const picker=event.target.closest?.('.level-picker');
    if(event.key==='Escape'&&picker?.open){picker.open=false;picker.querySelector('summary').focus();event.preventDefault();}
  });
  form.addEventListener('change',event=>{
    if(!/^authorizations\.\d+\.(country|sponsorship_required)$/.test(event.target.name||''))return;
    const row=event.target.closest('[data-row="authorizations"]');
    const active=row.querySelector('[name$=".country"]').value==='US'&&row.querySelector('[name$=".sponsorship_required"]').value==='no';
    const button=row.querySelector('[data-us-status]');button.hidden=!active;
    if(active){showStatus(row);return;}
    row.querySelector('[name$=".immigration_status"]').value='';
    row.querySelector('[name$=".restrictions"]').value='';
    button.textContent='Add US status';
    row.querySelector('[name$=".clearances"]').value='';
  });
  form.addEventListener('click',event=>{
    for(const picker of form.querySelectorAll('.level-picker'))if(!picker.contains(event.target))picker.open=false;
    const button=event.target.closest('[data-us-status]');
    if(button)showStatus(button.closest('[data-row="authorizations"]'));
  });
}

// Both dialogs edit a temporary selection until the user accepts the parent status.
function showStatus(row) {
  const status=row.querySelector('[name$=".immigration_status"]'),restrictions=row.querySelector('[name$=".restrictions"]');
  const held=row.querySelector('[name$=".clearances"]');
  const body=`<div class="modal-body authorization-details">
    <label for="us-immigration-status">US immigration status<select id="us-immigration-status">${optionTags(statuses,status.value)}</select></label>
    <label for="us-work-restrictions" data-restrictions hidden>Status details and work restrictions (optional)
      <textarea id="us-work-restrictions" rows="3" maxlength="10000" placeholder="For example, employer, authorized dates or hours">${showsRestrictions(status.value)?h(restrictions.value):''}</textarea></label>
    <div data-clearance-entry hidden><span>Security clearances</span>
      <button type="button" class="quiet authorization-status" data-clearances aria-haspopup="dialog"></button>
    </div></div>`;
  const dialog=modal('US work authorization',body,'<button type="button" data-cancel-status>Cancel</button><button type="button" class="primary" data-use-status>Use status</button>','authorization-dialog');
  const choice=dialog.querySelector('#us-immigration-status'),apply=dialog.querySelector('[data-use-status]');
  const edit=dialog.querySelector('[data-clearances]');
  const update=()=>{
    apply.disabled=!choice.value;
    dialog.querySelector('[data-restrictions]').hidden=!showsRestrictions(choice.value);
    dialog.querySelector('[data-clearance-entry]').hidden=!allowsClearance(choice.value);
  };
  setClearances(edit,held.value);
  update();
  edit.onclick=()=>showClearances(dialog,edit);
  choice.onchange=()=>{update();if(allowsClearance(choice.value))showClearances(dialog,edit);};
  dialog.querySelector('[data-cancel-status]').onclick=()=>dialog.close();
  apply.onclick=()=>{
    restrictions.value=showsRestrictions(choice.value)?dialog.querySelector('#us-work-restrictions').value.trim():'';
    held.value=allowsClearance(choice.value)?edit.value:'';
    status.value=choice.value;
    row.querySelector('[data-us-status]').textContent=choice.selectedOptions[0].textContent;
    dialog.close();status.dispatchEvent(new Event('change',{bubbles:true}));
  };
}

// The summary is a subentry of the US status dialog, separate from the profile's saved value.
function setClearances(button,value) {
  button.value=value;
  button.textContent=value?value.split(',').join(', '):'Add security clearances';
  button.setAttribute('aria-label',value?'Edit security clearances, '+button.textContent:button.textContent);
}

// A nested native dialog leaves the status selection in place on Cancel or Escape.
function showClearances(parent,button) {
  const selected=button.value.split(',');
  const dialog=document.createElement('dialog');
  dialog.className='authorization-dialog';
  dialog.setAttribute('aria-labelledby','clearance-title');
  dialog.innerHTML=`<div class="modal-head"><h2 id="clearance-title">Security clearances</h2><button type="button" class="close" aria-label="Close security clearances">×</button></div>
    <div class="modal-body authorization-details">
      <div class="clearance-options" role="group" aria-label="Security clearances">${clearances.map(name=>
        `<label class="check-label"><input type="checkbox" value="${h(name)}" ${selected.includes(name)?'checked':''}>${h(name)}</label>`).join('')}</div>
    </div>
    <div class="modal-foot"><button type="button" data-cancel-clearances>Cancel</button>
      <button type="button" class="primary" data-use-clearances>Use selection</button></div>`;
  const boxes=[...dialog.querySelectorAll('.clearance-options input')];
  dialog.querySelector('.clearance-options').onchange=({target})=>{
    if(!target.checked||target.value===pastClearance)return;
    const answeredNo=noClearance.includes(target.value);
    for(const box of boxes)if(box!==target&&box.value!==pastClearance&&(answeredNo||noClearance.includes(box.value)))box.checked=false;
  };
  // Remove the child immediately so reopening it cannot reuse stale controls or duplicate IDs.
  const close=()=>{dialog.close();dialog.remove();button.focus();};
  dialog.querySelector('.close').onclick=dialog.querySelector('[data-cancel-clearances]').onclick=close;
  dialog.oncancel=event=>{event.preventDefault();close();};
  dialog.querySelector('[data-use-clearances]').onclick=()=>{
    setClearances(button,boxes.filter(box=>box.checked).map(box=>box.value).join(','));
    close();
  };
  parent.append(dialog);
  dialog.showModal();
}

// Resolve shared numbering regions once; menu order is independent of prefix-matching order.
const callingCodes=Object.keys(callingRegions).sort((a,b)=>b.length-a.length);
const callingOptions=Object.entries(callingRegions).map(([code,regions])=>{
  const names=regions.map(region=>region==='001'?'International services':regionNames.of(region));
  return [code,`${code} (${names.join(' / ')})`];
});

// Only ten-digit numbers without extensions or an international prefix receive the requested mask.
function formattedNumber(value) {
  if(!/^[\d\s()-]+$/.test(value))return value;
  const digits=value.replace(/\D/g,'');
  if(digits.length!==10)return value;
  return `(${digits.slice(0,3)})-${digits.slice(3,6)}-${digits.slice(6)}`;
}

// Split only an explicit prefix; the narrow closed control displays the code, with full menu labels.
export function phoneFields(identity) {
  let code=identity.phone_country_code||'',number=identity.phone||'';
  if(!code&&number.startsWith('+')){
    code=callingCodes.find(prefix=>number.startsWith(prefix))||'';
    if(code)number=number.slice(code.length).trimStart();
  }
  const options=!code||Object.hasOwn(callingRegions,code)?callingOptions:[...callingOptions,[code,`${code} (Other region)`]];
  const title=options.find(([value])=>value===code)?.[1]||'Calling code';
  return `<div class="phone-fields"><label class="phone-code" for="profile-phone-code">Calling code<select id="profile-phone-code" name="identity.phone_country_code" title="${h(title)}"><option value="">Code</option>${optionTags(options,code)}</select><span class="phone-code-display" aria-hidden="true"><span>${h(code||'Code')}</span><span>⌄</span></span></label>
    <label for="profile-identity-phone">Phone<input id="profile-identity-phone" type="tel" name="identity.phone" value="${h(formattedNumber(number))}" autocomplete="tel-national" maxlength="500"></label></div>`;
}

// Currencies for the minimum desired salary; the service accepts the same codes.
const currencies={USD:'US dollar',CAD:'Canadian dollar',EUR:'Euro',GBP:'British pound',AUD:'Australian dollar',NZD:'New Zealand dollar',CHF:'Swiss franc',SEK:'Swedish krona',NOK:'Norwegian krone',DKK:'Danish krone',PLN:'Polish zloty',CNY:'Chinese yuan',HKD:'Hong Kong dollar',TWD:'New Taiwan dollar',JPY:'Japanese yen',KRW:'South Korean won',SGD:'Singapore dollar',INR:'Indian rupee',AED:'UAE dirham',ILS:'Israeli shekel',MXN:'Mexican peso',BRL:'Brazilian real'};

// A whole amount reads with thousands separators; anything else stays as typed for the service to judge.
export function formattedSalary(value) {
  const digits=String(value||'').replace(/[,\s]/g,'');
  return /^\d+$/.test(digits)?digits.replace(/^0+(?=\d)/,'').replace(/\B(?=(\d{3})+$)/g,','):String(value||'');
}

// Like the phone: a narrow currency control that shows its code, then the yearly amount.
export function salaryFields(preferences) {
  const code=Object.hasOwn(currencies,preferences.minimum_salary_currency)?preferences.minimum_salary_currency:'USD';
  const options=Object.entries(currencies).map(([value,name])=>[value,`${value} (${name})`]);
  return `<div class="phone-fields salary-fields"><label class="phone-code" for="profile-salary-currency">Currency<select id="profile-salary-currency" name="minimum_salary_currency" title="${h(currencies[code])}">${optionTags(options,code)}</select><span class="phone-code-display" aria-hidden="true"><span>${h(code)}</span><span>⌄</span></span></label>
    <label for="profile-minimum_salary">Minimum desired salary<input id="profile-minimum_salary" name="minimum_salary" type="text" inputmode="numeric" value="${h(formattedSalary(preferences.minimum_salary))}" maxlength="50" autocomplete="off"></label></div>`;
}

// Reformat a field as it is typed, keeping the caret after the same digit through typing, paste and edits in the middle.
function bindMask(input,format) {
  input.addEventListener('input',event=>{
    if(event.isComposing)return;
    const formatted=format(input.value);
    if(formatted===input.value)return;
    const digitsBefore=input.value.slice(0,input.selectionStart).replace(/\D/g,'').length;
    input.value=formatted;
    let position=0,count=0;
    while(position<formatted.length&&count<digitsBefore){if(/\d/.test(formatted[position]))count++;position++;}
    input.setSelectionRange(position,position);
  });
}

// A narrow control shows only its code; its menu and tooltip keep the full names.
function bindCode(select,empty,label) {
  select.addEventListener('change',()=>{
    select.parentElement.querySelector('.phone-code-display>span').textContent=select.value||empty;
    select.title=select.value?select.selectedOptions[0].textContent:label;
  });
}

function bindPhone(form) {
  bindMask(form.elements.namedItem('identity.phone'),formattedNumber);
  bindCode(form.elements.namedItem('identity.phone_country_code'),'Code','Calling code');
  bindMask(form.elements.namedItem('minimum_salary'),formattedSalary);
  bindCode(form.elements.namedItem('minimum_salary_currency'),'USD','Currency');
}
