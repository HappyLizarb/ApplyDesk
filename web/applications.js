import {state,h,icon,api,refresh,busy,toast,modal,copyRequest} from './ui.js';
import {bindAccountForm} from './accounts.js';
import {availableDocuments,openEditor} from './documents.js';
import {compensationLabel,descriptionItems} from './job-details.js';

const selectedJobs=new Set();
let removingJobs=false;
const manualStatuses=['new','needs_review','submitted'];
const labels={new:'Not started',preparing:'Preparing',needs_review:'Needs input',manual_review:'In browser',
  submitting:'Submitting',submission_unknown:'Check submission',submitted:'Submitted'};
const filters=[['all','All'],...manualStatuses.map(status=>[status,labels[status]])];

// The primary surface is a spreadsheet; no fabricated sample jobs are inserted.
export function renderApplications(root) {
  const focusedJob=root.contains(document.activeElement)?document.activeElement.dataset.selectJob:null;
  const focusedAll=document.activeElement===root.querySelector('#select-all-jobs');
  const search=root.querySelector('#search-jobs');
  const selection=document.activeElement===search?[search.selectionStart,search.selectionEnd]:null;
  // The agent's work redraws the table again and again. The same list stays where the user scrolled it.
  const listed=JSON.stringify([state.filter,state.query]),table=root.querySelector('.table-wrap');
  const place=table?.dataset.listed===listed?[table.scrollLeft,table.scrollTop]:[0,0];
  const jobs=state.data.jobs;
  if(selectedJobs.size){
    const jobIds=new Set(jobs.map(job=>job.id));
    for(const id of selectedJobs)if(!jobIds.has(id))selectedJobs.delete(id);
  }
  const grouped=groupJobs(jobs);
  const documents=availableDocuments();
  const query=state.query.toLowerCase();
  const shown=(grouped[state.filter]||[]).filter(job=> `${job.company} ${job.title}`.toLowerCase().includes(query));
  root.innerHTML=`<header class="page-head"><h1>Applications</h1><div class="actions"><button id="remove-jobs" class="danger" hidden></button><button id="add-job">${icon('plus')}Add link</button></div></header>
    <section class="applications-panel"><div class="toolbar"><div class="tabs" role="group" aria-label="Application status filter">${filters.map(([key,label])=>`<button data-filter="${key}" class="${state.filter===key?'active':''}" aria-pressed="${state.filter===key}">${label}<span class="tab-count">${grouped[key]?.length||0}</span></button>`).join('')}</div><div class="search-wrap">${icon('search')}<input class="search" id="search-jobs" placeholder="Search applications" aria-label="Search applications" value="${h(state.query)}"></div></div>
    <div class="table-wrap" data-listed="${h(listed)}"><table aria-label="Applications"><thead><tr>${['Company','Role','Compensation','Cover letter','Account','Status'].map(name=>`<th scope="col">${name}</th>`).join('')}<th scope="col" class="job-selection"><input id="select-all-jobs" type="checkbox" aria-label="Select/unselect all shown applications" title="Select/unselect all shown applications"></th></tr></thead><tbody>${shown.map(job=>jobRow(job,documents)).join('')}</tbody></table>${!shown.length?emptyState(jobs.length):''}</div>
    <div class="table-footer">${shown.length} of ${jobs.length} applications</div></section>`;
  root.querySelector('.table-wrap').scrollTo(...place);
  bindSelection(root);
  root.querySelector('#add-job').onclick=addJob;
  root.querySelector('[data-find-first]')?.addEventListener('click',findJobs);
  root.querySelectorAll('[data-filter]').forEach(button=>button.onclick=()=>{state.filter=button.dataset.filter;renderApplications(root);});
  root.querySelector('#search-jobs').oninput=event=>{state.query=event.target.value;renderApplications(root);};
  bindRows(root);
  if(focusedJob)root.querySelector(`[data-select-job="${CSS.escape(focusedJob)}"]`)?.focus({preventScroll:true});
  if(focusedAll)root.querySelector('#select-all-jobs').focus({preventScroll:true});
  if(selection) {const input=root.querySelector('#search-jobs');input.focus();input.setSelectionRange(...selection);}
}

// Count each board tab once, treating an uncertain submission as needing input.
function groupJobs(jobs) {
  const groups=Object.create(null);
  for(const job of jobs){
    const status=job.manual_status||job.status;
    const tab=status==='submission_unknown'?'needs_review':status;
    (groups[tab]??=[]).push(job);
  }
  groups.all=jobs;
  return groups;
}

// Keep transient engine states visible while offering only the three user-editable board states.
function statusControl(job) {
  const status=job.manual_status||job.status;
  const automatic=!manualStatuses.includes(status);
  const options=automatic?[status,...manualStatuses]:manualStatuses;
  const editable=!['preparing','submitting'].includes(job.status);
  const title=job.manual_status?'Manually marked '+labels[status]:'Change application status';
  return `<label class="badge status-picker ${h(status)}" title="${h(title)}"><span class="status-dot" aria-hidden="true"></span>
    <select data-job-status="${h(job.id)}" data-previous="${h(status)}" aria-label="Status for ${h(job.title)} at ${h(job.company)}" ${editable?'':'disabled'}>
    ${options.map(key=>`<option value="${h(key)}" ${key===status?'selected':''} ${automatic&&key===status?'disabled':''}>${h(labels[key]||key)}</option>`).join('')}</select></label>`;
}

// The job window names the resume an application used; an employer upload stays evidence after that file is deleted.
function applicationResume(job) {
  const ledger=Array.isArray(job.attachments)?job.attachments:[];
  const receipt=ledger.findLast(item=>item?.kind==='resume'&&item.document_id);
  const id=receipt?.document_id||job.resume_id;
  if(!id)return '';
  const record=availableDocuments().get(id),name=receipt?.filename||record?.filename||record?.title;
  const file=record?`<button class="doc-link" data-doc="${h(id)}">${h(name||'Preview')}</button>`:h([name,'removed'].filter(Boolean).join(' · '));
  return `<p class="job-resume small muted">Resume · ${file}</p>`;
}

// The letter cell opens a cover letter written for this job.
function jobRow(job,documents) {
  const cover=documents.has(job.cover_id)?`<button class="doc-link" data-doc="${h(job.cover_id)}">${icon('document')}View letter</button>`:'<span class="muted">—</span>';
  return `<tr><td><div class="company-cell" title="${h(job.company)}">${h(job.company||'—')}</div></td><td><button class="job-title" data-detail="${h(job.id)}" title="${h(job.title)}">${h(job.title)}</button></td><td><div class="compensation-cell">${h(compensationLabel(job.compensation))||'<span class="muted">Not stated</span>'}</div></td><td>${cover}</td><td><button class="doc-link account-link" data-account="${h(job.id)}" title="${h(job.account)}">${h(job.account||'Add account')}</button></td><td>${statusControl(job)}</td><td class="job-selection"><input type="checkbox" data-select-job="${h(job.id)}" aria-label="Select ${h(job.title)} at ${h(job.company||'unknown company')}" ${selectedJobs.has(job.id)?'checked':''} ${removingJobs?'disabled':''}></td></tr>`;
}

// Give a clear first action without pretending any applications already exist.
function emptyState(hasJobs) {
  return `<div class="empty"><div class="empty-symbol">${icon(hasJobs?'search':'applications')}</div><h2>${hasJobs?'No matching applications':'Find your next role'}</h2>${hasJobs?'<p>Try another status or search term.</p>':`<button data-find-first>${icon('search')}Find jobs</button>`}</div>`;
}

// Row controls keep document previews and employer credentials within the workspace.
function bindRows(root) {
  root.querySelectorAll('[data-job-status]').forEach(select=>select.onchange=()=>saveBoardStatus(select));
  root.querySelectorAll('[data-detail]').forEach(button=>button.onclick=()=>jobDetails(button.dataset.detail));
  root.querySelectorAll('[data-account]').forEach(button=>button.onclick=()=>accountDialog(button.dataset.account));
  root.querySelectorAll('[data-doc]').forEach(button=>button.onclick=()=>openEditor(button.dataset.doc));
}

// A manual edit updates the tracker and filter counts through the same persisted request.
function saveBoardStatus(select) {
  const {jobStatus:id,previous}=select.dataset;
  return busy(select,async()=>{
    try {
      await api('job/status',{id,previous,status:select.value});
      await refresh();
      if(state.view==='applications')renderApplications(document.querySelector('#main'));
      if(select.closest('dialog')?.open)jobDetails(id);
    } catch(error){select.value=previous;throw error;}
  });
}

// Selections survive filtering and polling; removal always uses explicit record IDs.
function bindSelection(root) {
  const button=root.querySelector('#remove-jobs');
  const rows=[...root.querySelectorAll('[data-select-job]')];
  const all=root.querySelector('#select-all-jobs');
  const updateControls=()=>{
    const count=rows.filter(input=>input.checked).length;
    all.checked=rows.length>0&&count===rows.length;
    all.indeterminate=count>0&&count<rows.length;
    button.hidden=!selectedJobs.size;
    button.textContent=removingJobs?'Removing…':`Remove selected (${selectedJobs.size})`;
  };
  updateControls();
  all.disabled=removingJobs||!rows.length;
  button.disabled=removingJobs;
  button.onclick=()=>removeSelected(root);
  root.querySelector('table').onchange=({target})=>{
    if(target!==all&&!target.hasAttribute('data-select-job'))return;
    for(const input of target===all?rows:[target]){
      input.checked=target.checked;
      if(input.checked)selectedJobs.add(input.dataset.selectJob);else selectedJobs.delete(input.dataset.selectJob);
    }
    updateControls();
  };
}

// Keep failed selections available for retry and refresh the tracker after success.
async function removeSelected(root) {
  if(removingJobs||!selectedJobs.size)return;
  const ids=[...selectedJobs];
  removingJobs=true;renderApplications(root);
  try {
    const result=await api('jobs/remove',{ids});
    ids.forEach(id=>selectedJobs.delete(id));
    await refresh();
    toast(`${result.removed} application${result.removed===1?'':'s'} removed.`);
  } catch(error) {toast(error.message,true);}
  finally {removingJobs=false;if(state.view==='applications')renderApplications(root);}
}

// Adding a URL records intent but does not visit the employer or run the agent.
function addJob() {
  const dialog=modal('Add application',`<form><div class="modal-body"><label>Job listing URL<input name="url" type="url" placeholder="https://company.com/careers/role" required autofocus></label><label class="detail-section">Company<input name="company" maxlength="500" required></label><label class="detail-section">Role · optional<input name="title" maxlength="500"></label><p class="field-help">Saves the link to your tracker. Ask your agent to apply, or mark it Submitted if you already applied.</p></div><div class="modal-foot"><button class="primary">Add application</button></div></form>`);
  const form=dialog.querySelector('form');
  form.onsubmit=event=>{
    event.preventDefault();
    busy(event.submitter,async()=>{
      const {url,company,title}=form.elements;
      const job=await api('job/add',{url:url.value,company:company.value,title:title.value});
      await refresh();
      if(form.isConnected&&dialog.open){dialog.close();jobDetails(job.id);}
      else toast('Application added.');
    });
  };
}

// Parsed source paragraphs become bullets; all source content remains escaped.
function descriptionSections(job) {
  const fields=[['responsibilities','Responsibilities'],['about','About the team'],['required_qualifications','Minimum / required qualifications'],['preferred_qualifications','Preferred qualifications'],['why_join_us','Why join us']];
  return fields.map(([key,label])=>{
    const items=descriptionItems(job.detail_sections?.[key]);
    const content=items.length?`<ul class="job-details job-detail-list">${items.map(item=>`<li>${h(item)}</li>`).join('')}</ul>`:'<p class="job-details muted">Not separately stated</p>';
    return `<section class="detail-section" aria-labelledby="detail-${key}"><h3 id="detail-${key}">${label}</h3>${content}</section>`;
  }).join('');
}

// The window shows the listing and the resume used; pay, the cover letter and the account stay in the table.
function jobDetails(id) {
  const job=state.data.jobs.find(item=>item.id===id);
  if(!job)return;
  const issues=[...new Set([...(job.exceptions||[]),...(job.recommendation_source?.issues||[])])].map(issue=>`<div class="notice warning">${h(issue)}</div>`).join('');
  const body=`<div class="modal-body"><div class="actions">${statusControl(job)}<a href="${h(job.url)}" target="_blank" rel="noreferrer">Job description ↗</a></div>${applicationResume(job)}${issues}${descriptionSections(job)}</div>`;
  const footer=`<button id="copy-apply" class="primary" ${job.status==='submitted'||job.manual_status==='submitted'?'disabled':''}>Copy apply request</button>`;
  const dialog=modal(job.title,body,footer,'job-detail-dialog');
  bindRows(dialog);
  dialog.querySelector('#copy-apply').onclick=()=>{
    dialog.close();
    copyRequest(`Apply to ${job.title||'this job'} at ${job.company||'this employer'} (job ${job.id}).`);
  };
}

// One confirmed employer account is shared across roles, with exact sign-in boundaries.
function accountDialog(id) {
  const job=state.data.jobs.find(item=>item.id===id);
  const destination=job.recommendation_source?.employer_url||(!job.recommendation_source?job.url:'');
  const origin=job.account_origin||(destination?new URL(destination).origin:'');
  const dialog=modal('Employer account',`<form><div class="modal-body"><label>Exact sign-in website origin<input name="origin" type="url" value="${h(origin)}" required></label><label class="detail-section">Account email or username<input name="account" value="${h(job.account||state.data.profile.identity.email)}" autocomplete="off" required></label><label class="detail-section">Password<input name="password" type="text" autocomplete="off" spellcheck="false" placeholder="${job.has_password?'Saved · leave blank to keep':'Enter the existing account password'}"></label></div><div class="modal-foot"><button class="primary">Save for this employer</button></div></form>`);
  bindAccountForm(dialog,{job});
}

// Copy a search request built from the saved role preferences for the user's agent.
function findJobs() {
  const roles=(state.data.profile.industries||[]).filter(role=>role.name);
  const preferences=roles.map(role=>[role.name,role.levels.join(', ')].filter(Boolean).join(' · '));
  copyRequest(preferences.length
    ? 'Find jobs matching my saved role preferences: '+preferences.join(' | ')+'.'
    : 'Find jobs for ');
}
