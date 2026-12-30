// Shared UI state contains no API keys or employer passwords.
export const state = {data:null,view:'applications',filter:'all',query:''};
export const h = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
export const asset = path => '/asset/' + path.split('/').map(encodeURIComponent).join('/');
// Option lists accept a plain value or an explicit [value, label] pair.
export const optionTags = (choices, selected) => choices.map(choice => {
  const [value,label] = Array.isArray(choice) ? choice : [choice,choice];
  return `<option value="${h(value)}" ${value===selected?'selected':''}>${h(label)}</option>`;
}).join('');
// Shared symbols keep navigation and table controls visually consistent without a library.
export const icon = name => `<svg class="icon" aria-hidden="true"><use href="#icon-${name}"></use></svg>`;
// Only completed refreshes supersede older requests; a pending poll cannot hide useful state.
let refreshStarted=0,refreshApplied=0;

// The local server requires both its HttpOnly session and an exact request origin.
export async function api(path, data) {
  const options = data === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json','X-ApplyDesk':'1'},body:JSON.stringify(data)};
  const response = await fetch('/api/' + path, options);
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || 'The action failed.');
  return value;
}

// Refresh state without replacing a form the user may currently be editing.
export async function refresh() {
  const request=++refreshStarted,next=await api('state');
  if(request<refreshApplied)return state.data;
  const previous=JSON.stringify(state.data),currentProfile=state.data?.profile;
  // A poll that began before a save must not put the earlier profile back.
  if((currentProfile?.revision??0)>next.profile.revision)next.profile=currentProfile;
  state.data=next;refreshApplied=request;
  document.querySelector('#job-count').textContent = state.data.jobs.length;
  document.querySelector('#profile-indicator').classList.toggle('confirmed',state.data.profile.confirmed);
  if(previous!==JSON.stringify(state.data))window.dispatchEvent(new Event('workspace-updated'));
  return state.data;
}

// Show operation failures in a persistent live region instead of silently dismissing them.
export function toast(message, error=false) {
  const element = document.querySelector('#toast');
  element.textContent = message; element.hidden = false;
  element.classList.toggle('danger',error);
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => element.hidden = true, error ? 18000 : 6000);
}

// Requests for the user's agent are copied for the user to paste; ApplyDesk never sends them itself.
export async function copyRequest(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast('Copied. Paste it into your agent.');
  } catch(error) {toast(error.message,true);}
}

// Disable controls during async actions without replacing dropdown options or values.
export async function busy(button, action) {
  const original = button?.textContent, replaceLabel = button?.tagName === 'BUTTON';
  if (button) {button.disabled=true; if(replaceLabel)button.textContent='Working…';}
  showDialogError(button,'');
  try {return await action();}
  catch(error) {if(!showDialogError(button,error.message))toast(error.message,true); return null;}
  finally {if(button) {button.disabled=false;if(replaceLabel)button.textContent=original;}}
}

// A toast sits behind an open dialog, so an error from a dialog's own button is shown inside it.
export function showDialogError(button,message) {
  const dialog=document.querySelector('#modal');
  if(!button||!dialog?.open||!dialog.contains(button))return false;
  let note=dialog.querySelector('[data-dialog-error]');
  if(!note&&!message)return true;
  if(!note) {
    note=document.createElement('p');
    note.dataset.dialogError='';note.className='dialog-error';note.setAttribute('role','alert');
    const foot=dialog.querySelector('.modal-foot');
    foot?foot.before(note):dialog.append(note);
  }
  note.textContent=message;note.hidden=!message;
  if(message)note.scrollIntoView({block:'nearest'});
  return true;
}

// Modal content is built only from escaped user strings and static markup.
export function modal(title, body, footer='', className='') {
  const dialog=document.querySelector('#modal');
  if (dialog.open) dialog.close();
  dialog.oncancel=null;
  dialog.className=className;
  dialog.setAttribute('aria-labelledby','modal-title');
  dialog.innerHTML=`<div class="modal-head"><h2 id="modal-title">${h(title)}</h2><button class="close" aria-label="Close dialog">×</button></div>${body}${footer ? `<div class="modal-foot">${footer}</div>`:''}`;
  dialog.querySelector('.close').onclick=()=>dialog.close();
  dialog.showModal();
  return dialog;
}

// Every import is the service's one task named import. A second one, begun before this page has read the result of
// the first, would hand its own file to both.
let uploading=false;
export async function upload(...details) {
  if(uploading)throw new Error('Another task is running. Wait for it to finish first.');
  uploading=true;
  try {return await importFile(...details);}
  finally {uploading=false;}
}

// Wait for the local import to finish so the profile can display the saved file.
async function importFile(file,kind,details={}) {
  if (!file?.size || file.size>20*1024*1024 || !/\.pdf$/i.test(file.name)) {
    throw new Error('Upload a nonempty PDF no larger than 20 MB.');
  }
  const data=await new Promise((resolve,reject)=>{
    const reader=new FileReader(); reader.onerror=reject;
    reader.onload=()=>resolve(reader.result.split(',')[1]); reader.readAsDataURL(file);
  });
  const {task:id}=await api('import',{...details,filename:file.name,kind,data});
  while(true){
    await new Promise(resolve=>setTimeout(resolve,700));
    const {tasks}=await refresh();
    const current=tasks.find(item=>item.id===id);
    if(current?.status==='error')throw new Error(current.message);
    if(current?.status==='done')return current.result;
  }
}
