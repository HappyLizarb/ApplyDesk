import {state,h,icon,asset,api,refresh,busy,toast,modal,upload} from './ui.js';
import {levelPicker,updateLevelTags} from './profile-controls.js';

// Index each stored file once. Uploaded filenames take precedence over resume and generated document metadata.
export function availableDocuments() {
  const {documents=[],resumes=[],uploads=[]}=state.data;
  return new Map([...documents,...resumes,...uploads].map(record=>[record.id,record]));
}

// File controls redraw without replacing unsaved profile fields.
export function bindFiles(form,changed) {
  for(const area of form.querySelectorAll('[data-files]')){
    // Files save at once, so using them must not turn the profile into an unconfirmed draft.
    for(const type of ['input','change'])area.addEventListener(type,event=>event.stopPropagation());
  }
  drawFiles(form,changed);
}

// Redraw only the file areas, including schools with unsaved edits.
function drawFiles(form,changed) {
  if(!form.isConnected)return;
  const schools=[...form.querySelectorAll('[data-school]')];
  const linked=new Set(schools.map(school=>school.dataset.transcript).filter(Boolean));
  const redraw=deleted=>{
    if(deleted){
      for(const school of schools)if(school.dataset.transcript===deleted)school.dataset.transcript='';
      changed(false);
    }
    drawFiles(form,changed);
  };
  const resumes=form.querySelector('[data-files="resumes"]');
  resumes.innerHTML=resumeMarkup();
  bindResumePicker(resumes,redraw);
  resumes.querySelectorAll('[data-resume]').forEach(bindResume);
  const available=(state.data.uploads||[]).filter(file=>file.kind==='transcript'&&!linked.has(file.id));
  for(const school of schools)bindTranscript(school,available,changed,redraw);
  for(const area of form.querySelectorAll('[data-files]')){
    area.querySelectorAll('[data-document]').forEach(button=>button.onclick=()=>openEditor(button.dataset.document,redraw));
    area.querySelectorAll('[data-delete-document]').forEach(button=>button.onclick=()=>deleteDocument(button.dataset.deleteDocument,redraw));
  }
}

// Each resume keeps its file as uploaded; the details beside it say which jobs it is for. The file picker stays outside the rows, where a change would save those details.
function resumeMarkup() {
  const {resumes=[]}=state.data;
  return `<div class="panel-heading"><h3>Resumes</h3></div>
    ${resumes.map(resumeRow).join('')||'<p class="muted small">No resumes yet.</p>'}
    <button type="button" class="quiet profile-add" id="add-resume">Add resume</button>
    <input type="file" hidden accept=".pdf,.docx" aria-label="Resume">`;
}

// Add and every Replace open the same picker; the button that was clicked says which resume the file is for.
function bindResumePicker(area,redraw) {
  const input=area.querySelector('input[type=file]'),add=area.querySelector('#add-resume');
  let clicked=add;
  const pick=button=>{clicked=button;input.click();};
  add.onclick=()=>pick(add);
  area.querySelectorAll('[data-replace-resume]').forEach(button=>button.onclick=()=>pick(button));
  input.onchange=()=>{
    const [file]=input.files,replace=clicked.dataset.replaceResume;
    input.value='';
    if(file)busy(clicked,async()=>{
      // Details typed just before are saved first, while the resume they name still exists.
      await saves;
      await upload(file,'resume',replace?{replace}:{});
      redraw();toast(replace?'Resume replaced.':'Resume added.');
    });
  };
}

// The file's name and actions share one line. Only a resume is replaced here; a school has its own button for its transcript.
function fileHead(record,replaceable=false) {
  const id=h(record.id),name=h(record.filename||record.title);
  const replace=replaceable?`<button type="button" class="quiet" data-replace-resume="${id}" aria-label="Replace ${name}">Replace</button>`:'';
  return `<div class="file-head">${icon('document')}<strong>${name}</strong>
    <button type="button" class="quiet" data-document="${id}" aria-label="Preview ${name}">Preview</button>${replace}<button type="button" class="quiet danger" data-delete-document="${id}" aria-label="Delete ${name}">Delete</button></div>`;
}

// Blank details are a valid choice: the agent then treats the resume as general purpose.
function resumeRow(record) {
  const name=h(record.filename||record.title),years=String(record.years??'');
  return `<div class="resume-row" data-resume="${h(record.id)}">${fileHead(record,true)}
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

// Reuse the resume file row. A hidden native picker accepts the same document formats.
function bindTranscript(school,available,changed,redraw) {
  const area=school.querySelector('[data-files="transcript"]');
  const {school:id,transcript}=school.dataset;
  const saved=state.data.profile.education.find(row=>row.school_id===id);
  const file=state.data.uploads?.find(record=>record.id===transcript);
  const pending=transcript&&transcript!==saved?.transcript_id;
  const choices=available.map(item=>`<option value="${h(item.id)}">${h(item.filename)}</option>`).join('');
  area.innerHTML=`<div class="panel-heading"><h3>Transcript · optional</h3>
      <button type="button" class="quiet profile-add" data-pick-transcript>${file?'Replace':'Add'} transcript</button></div>
    <input type="file" hidden accept=".pdf,.docx" aria-label="Transcript">
    ${file?fileHead(file):'<p class="muted small">No transcript yet.</p>'}
    ${!file&&choices?`<select aria-label="Use a saved transcript"><option value="">Use a saved transcript…</option>${choices}</select>`:''}
    ${pending?'<p class="muted small">Save profile to link this transcript. <button type="button" class="quiet" data-undo-link>Undo</button></p>':''}`;
  const assign=identity=>{
    school.dataset.transcript=identity;
    const current=state.data.profile.education.find(row=>row.school_id===id);
    changed(identity!==(current?.transcript_id||''));
    redraw();
  };
  const input=area.querySelector('input'),button=area.querySelector('[data-pick-transcript]');
  button.onclick=()=>input.click();
  input.onchange=()=>importTranscript(input,button,saved,assign);
  const select=area.querySelector('select');
  if(select)select.onchange=()=>{if(select.value)assign(select.value);};
  if(pending)area.querySelector('[data-undo-link]').onclick=()=>assign(saved?.transcript_id||'');
}

// A saved school's file changes immediately. New schools link a verified upload on profile save.
function importTranscript(input,button,saved,assign) {
  if(!input.files[0])return;
  return busy(button,async()=>{
    try {
      const record=await upload(input.files[0],'transcript',{school_id:saved?.school_id||''});
      assign(record.id);
      toast(saved?'Transcript saved locally.':'File uploaded. Save profile to link it to this school.');
    } finally {input.value='';}
  });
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
  // The download links stay together at one end, with Delete at the other.
  const dialog=modal(title,body,`<span>${footer}</span><button class="quiet danger" id="delete-preview-file">Delete file</button>`,'editor-dialog');
  for(const page of dialog.querySelectorAll('.document-page')){
    const unavailable=()=>{page.hidden=true;dialog.querySelector('.preview-status').hidden=false;};
    page.onerror=unavailable;
    if(page.complete&&!page.naturalWidth)unavailable();
  }
  dialog.querySelector('#delete-preview-file').onclick=()=>deleteDocument(id,afterDelete);
}

// A shared explicit action removes the selected file while preserving application history.
async function deleteDocument(identity,afterDelete) {
  let record=availableDocuments().get(identity);
  try {record??=await api('document?id='+encodeURIComponent(identity));}
  catch(error){toast(error.message,true);return;}
  const dialog=modal('Delete file',`<div class="modal-body"><p>Delete <strong>${h(record.filename||record.title)}</strong>?</p><p class="muted small">${record.kind==='resume'?'ApplyDesk will remove the resume from its library and delete its copy and previews.':'The stored file and previews will be removed.'} Application history and saved profile facts will stay; forms already filled with this file will need input.</p></div>`,
    '<button id="delete-document-cancel">Cancel</button><button id="delete-document-confirm" class="danger">Delete</button>');
  dialog.querySelector('#delete-document-cancel').onclick=()=>dialog.close();
  dialog.querySelector('#delete-document-confirm').onclick=event=>busy(event.target,async()=>{
    const result=await api('document/delete',{document_id:identity});
    await refresh();dialog.close();afterDelete?.(identity);
    toast(result.cleanup_pending?'File removed. Disk cleanup will finish when ApplyDesk restarts.':'File deleted.');
  });
}
