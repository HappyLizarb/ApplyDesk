import {state,h,icon,asset,api,refresh,busy,toast,modal,task,upload} from './ui.js';
import {levelPicker,updateLevelTags} from './profile-controls.js';

// Profile places these two areas; each redraws alone, so unsaved profile edits stay untouched.
export const fileArea=kind=>`<div class="profile-detail-list" data-files="${kind}"></div>`;

export function bindFiles(form) {
  for(const area of form.querySelectorAll('[data-files]')){
    // Files save at once, so using them must not turn the profile into an unconfirmed draft.
    for(const type of ['input','change'])area.addEventListener(type,event=>event.stopPropagation());
  }
  drawFiles(form);
}

function drawFiles(form) {
  if(!form.isConnected)return;
  const redraw=()=>drawFiles(form);
  const saved=async message=>{await refresh();redraw();toast(message);};
  const resumes=form.querySelector('[data-files="resumes"]'),transcript=form.querySelector('[data-files="transcript"]');
  resumes.innerHTML=resumeMarkup();transcript.innerHTML=transcriptMarkup();
  resumes.querySelector('#add-resume').onclick=event=>busy(event.currentTarget,async()=>{
    if((await task('choose-resume',{}))?.selected)await saved('Resume added.');
  });
  resumes.querySelectorAll('[data-resume]').forEach(bindResume);
  transcript.querySelector('#transcript-upload').onchange=event=>importTranscript(event.target,saved);
  showTranscript(transcript,state.data.profile.transcript_id);
  for(const area of [resumes,transcript]){
    area.querySelectorAll('[data-document]').forEach(button=>button.onclick=()=>openEditor(button.dataset.document,redraw));
    area.querySelectorAll('[data-delete-document]').forEach(button=>button.onclick=()=>deleteDocument(button.dataset.deleteDocument,redraw));
  }
}

// Uploaded resumes remain unchanged; the details beside each say which jobs it is for.
function resumeMarkup() {
  const {resumes=[],uploads=[],profile:{transcript_id:transcriptId}}=state.data;
  const activeIds=new Set(resumes.map(record=>record.id));
  const other=uploads.filter(record=>!activeIds.has(record.id)&&record.id!==transcriptId);
  return `<div class="panel-heading"><h3>Resumes</h3></div>
    ${resumes.map(resumeRow).join('')||'<p class="muted small">No resumes yet.</p>'}
    <button type="button" class="quiet profile-add" id="add-resume">Add resume</button>
    ${other.length?`<h4>Other uploads</h4>${other.map(record=>fileHead(record,otherKinds[record.kind]||'Document')).join('')}`:''}`;
}

const otherKinds={profile:'Profile',transcript:'Transcript',resume:'Resume',cover_template:'Saved template',resume_template:'Saved template'};

// The file's name and actions share one line.
function fileHead(record,kind='') {
  const id=h(record.id),name=h(record.filename||record.title);
  return `<div class="file-head">${icon('document')}<strong>${name}</strong>${kind?`<span class="muted small">${h(kind)}</span>`:''}
    <button type="button" class="quiet" data-document="${id}" aria-label="Preview ${name}">Preview</button><button type="button" class="quiet danger" data-delete-document="${id}" aria-label="Delete ${name}">Delete</button></div>`;
}

// Blank details are a valid choice: the agent then treats the resume as general purpose.
function resumeRow(record) {
  const name=h(record.filename||record.title),years=String(record.years??'');
  return `<div class="resume-row" data-resume="${h(record.id)}">${fileHead(record)}
    <div class="profile-list-row resume-details"><div class="list-primary"><input data-detail-role value="${h(record.role)}" placeholder="Any job · general purpose" aria-label="Kind of job for ${name}" maxlength="200"></div>
    <span aria-hidden="true">·</span><div class="list-secondary"><input data-detail-years value="${h(years)}" inputmode="decimal" size="${Math.max(2,years.length)}" placeholder="0" aria-label="Years of experience for ${name}" maxlength="50"><span>years</span></div>
    <div class="role-levels">${levelPicker(record.levels||[])}</div></div></div>`;
}

// Details save when a field is left or a level is ticked; saves run in order so the last choice wins.
let saves=Promise.resolve();
function bindResume(row) {
  const role=row.querySelector('[data-detail-role]'),years=row.querySelector('[data-detail-years]'),picker=row.querySelector('.level-picker');
  updateLevelTags(picker);
  row.onchange=()=>{
    updateLevelTags(picker);
    const details={role:role.value.trim(),years:years.value.trim(),levels:[...picker.querySelectorAll('input:checked')].map(input=>input.value)};
    const record=state.data.resumes.find(item=>item.id===row.dataset.resume);
    if(record)Object.assign(record,details);
    saves=saves.then(async()=>{
      try {await api('resume/details',{document_id:row.dataset.resume,...details});await refresh();toast('Resume details saved.');}
      catch(error){toast(error.message,true);}
    });
  };
  // Enter saves this field rather than submitting the whole profile.
  row.onkeydown=event=>{if(event.key==='Enter'&&event.target.matches('[data-detail-role],[data-detail-years]')){event.preventDefault();event.target.blur();}};
}

function transcriptMarkup() {
  const id=state.data.profile.transcript_id;
  return `<div class="panel-heading"><h3>Transcript · optional</h3></div><input type="file" id="transcript-upload" accept=".pdf,.docx" aria-label="Transcript">
    <p id="transcript-status" data-transcript-id="${h(id||'')}" class="field-help">${id?'Saved locally.':'No transcript uploaded.'}</p>
    ${id?`<button type="button" class="quiet danger" data-delete-document="${h(id)}">Delete transcript</button>`:''}`;
}

// Transcript imports use the existing server-owned profile attachment, without a profile save.
function importTranscript(input,saved) {
  if(!input.files[0])return;
  return busy(input,async()=>{
    try {await upload(input.files[0],'transcript');await saved('Transcript saved locally.');}
    finally {input.value='';}
  });
}

// Resolve saved transcript links through their document records, never guessed paths.
async function showTranscript(root,identity) {
  if(!identity)return;
  try {
    const document=await api('document?id='+encodeURIComponent(identity));
    const target=root.querySelector('#transcript-status');
    if(target?.dataset.transcriptId===identity)target.innerHTML=`<a href="${asset(document.source_path)}" target="_blank" rel="noopener">${h(document.filename)}</a>`;
  } catch(error){toast(error.message,true);}
}

// Saved documents remain available for preview and download without customization tools.
export async function openEditor(id,afterDelete=()=>window.dispatchEvent(new HashChangeEvent('hashchange'))) {
  const pending=modal('Document preview','<p class="modal-body" role="status">Loading pages…</p>','','editor-dialog');
  const loading=pending.querySelector('[role=status]');
  let document;
  try {document=await api('document?id='+encodeURIComponent(id)+'&preview=1');}
  catch(error){
    if(pending.open&&loading.isConnected){pending.close();toast(error.message,true);}
    return;
  }
  if(!pending.open||!loading.isConnected)return;
  const uploaded=document.kind!=='document',title=document.title||document.filename;
  const pages=(document.image_paths||[]).map((path,index)=>
    `<img class="document-page" src="${asset(path)}" alt="Page ${index+1} of ${h(title)}" loading="${index?'lazy':'eager'}">`).join('');
  const body=`<div class="modal-body document-preview" aria-label="Document preview">${pages}<p class="preview-status" role="status" ${pages?'hidden':''}>Page preview unavailable. Download the file to view it.</p></div>`;
  const files=uploaded?[[document.source_path,document.filename,'Download original']]:[
    [document.pdf_path,title+'.pdf','Download PDF'],[document.docx_path,title+'.docx','Download DOCX']];
  const footer=files.filter(([path])=>path).map(([path,name,label])=>`<a href="${asset(path)}" download="${h(name)}">${label}</a>`).join(' · ');
  const dialog=modal(title,body,footer+'<button class="quiet danger" id="delete-preview-file">Delete file</button>','editor-dialog');
  for(const page of dialog.querySelectorAll('.document-page')){
    const unavailable=()=>{page.hidden=true;dialog.querySelector('.preview-status').hidden=false;};
    page.onerror=unavailable;
    if(page.complete&&!page.naturalWidth)unavailable();
  }
  dialog.querySelector('#delete-preview-file').onclick=()=>deleteDocument(id,afterDelete);
}

// A shared explicit action removes the selected file while preserving application history.
async function deleteDocument(identity,afterDelete) {
  let record=[...(state.data.uploads||[]),...(state.data.resumes||[]),...(state.data.documents||[])].find(item=>item.id===identity);
  try {record??=await api('document?id='+encodeURIComponent(identity));}
  catch(error){toast(error.message,true);return;}
  const dialog=modal('Delete file',`<div class="modal-body"><p>Delete <strong>${h(record.filename||record.title)}</strong>?</p><p class="muted small">${record.kind==='resume'?'ApplyDesk will remove the resume from its library and delete its private previews.':'The stored file and previews will be removed.'} Application history and saved profile facts will stay; affected drafts will need input.</p></div>`,
    '<button id="delete-document-cancel">Cancel</button><button id="delete-document-confirm" class="danger">Delete</button>');
  dialog.querySelector('#delete-document-cancel').onclick=()=>dialog.close();
  dialog.querySelector('#delete-document-confirm').onclick=event=>busy(event.target,async()=>{
    const result=await api('document/delete',{document_id:identity});
    await refresh();dialog.close();afterDelete?.();
    toast(result.cleanup_pending?'File removed. Disk cleanup will finish when ApplyDesk restarts.':'File deleted.');
  });
}
