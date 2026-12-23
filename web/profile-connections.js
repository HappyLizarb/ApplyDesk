import {state,h,api,refresh,busy,toast,modal} from './ui.js';

// Each provider's page for making an app password; Outlook no longer accepts them.
const providers={
  gmail:['Gmail','https://myaccount.google.com/apppasswords'],
  icloud:['iCloud Mail','https://account.apple.com/account/manage'],
  fastmail:['Fastmail','https://app.fastmail.com/settings/security'],
  yahoo:['Yahoo Mail','https://login.yahoo.com/account/security'],
  zoho:['Zoho Mail','https://accounts.zoho.com/home#security/app_password'],
  other:['Other mail server',''],
};

// The button sits beside the email field; it saves at once, apart from the profile form.
export function mailboxButton() {
  const {connected,address}=state.data.mailbox||{};
  return `<button type="button" class="quiet" data-mailbox title="${connected?h('Connected to '+address):'Let your agent read emailed sign-in codes'}">${connected?'Connected':'Connect'}</button>`;
}

export function writingStyleSection() {
  return `<div class="profile-detail-list"><div class="panel-heading"><h3>Writing style · optional</h3></div>
    <p class="muted small" data-style-status>${styleStatus()}</p><button type="button" class="quiet profile-add" data-writing-style>Edit writing style</button></div>`;
}

const styleStatus=()=>state.data.has_writing_style?'Saved. Your agent follows it when it writes short answers.':'Not added. Your agent writes plainly.';

// An older ApplyDesk that is still running serves these new buttons but cannot answer them.
const restartNeeded=()=>{
  if(state.data.mailbox)return false;
  toast('ApplyDesk needs a full restart to use this. Quit it and open it again.',true);
  return true;
};

export function bindConnections(form) {
  // No busy() here: a disabled button could not take the focus back when the dialog closes.
  form.querySelector('[data-writing-style]').onclick=()=>restartNeeded()||editWritingStyle().catch(error=>toast(error.message,true));
  form.querySelector('[data-mailbox]').onclick=()=>restartNeeded()||(state.data.mailbox.connected?showMailbox():connectMailbox(form));
}

// Replace only the changed controls, so unsaved profile edits stay as typed.
async function redraw() {
  await refresh();
  const form=document.querySelector('#profile-form'),button=form?.querySelector('[data-mailbox]');
  if(!button)return;
  const focused=document.activeElement===button;
  button.outerHTML=mailboxButton();
  if(focused)form.querySelector('[data-mailbox]').focus();
  form.querySelector('[data-style-status]').textContent=styleStatus();
  bindConnections(form);
}

// A slow request may finish after the user opened another dialog; that one stays open.
const closeOwn=(dialog,control)=>{if(control.isConnected)dialog.close();};

function connectMailbox(form) {
  const options=Object.entries(providers).map(([key,[name]])=>`<option value="${key}">${name}</option>`).join('');
  const dialog=modal('Connect your email',`<form><div class="modal-body"><p>ApplyDesk looks for a sign-in code only while your agent is signing in to an employer’s site. Your agent gets the code, never the email.</p>
    <label>Email provider<select name="provider">${options}</select></label>
    <label class="detail-section" data-server hidden>IMAP server<input name="server" placeholder="imap.example.com" maxlength="500" autocomplete="off" spellcheck="false"></label>
    <label class="detail-section">Email address<input name="address" type="email" value="${h(form.elements['identity.email'].value)}" maxlength="500" autocomplete="off" required></label>
    <label class="detail-section">App password<input name="password" type="password" maxlength="500" autocomplete="off" required></label>
    <p class="muted small"><a data-help target="_blank" rel="noopener noreferrer">Create an app password</a><span data-help-note></span> Don’t use your normal password.</p>
    <p class="muted small">ApplyDesk opens your inbox read-only and cannot send, change or delete mail. The app password itself may allow more, so you can revoke it with your provider at any time. Outlook and Hotmail don’t accept app passwords.</p>
    </div><div class="modal-foot"><button class="primary">Connect</button></div></form>`);
  const fields=dialog.querySelector('form').elements;
  const showProvider=()=>{
    const [,link]=providers[fields.provider.value],help=dialog.querySelector('[data-help]');
    dialog.querySelector('[data-server]').hidden=Boolean(link);
    fields.server.required=!link;
    help.hidden=!link;help.href=link||'#';
    dialog.querySelector('[data-help-note]').textContent=link?' with your provider and paste it here.':'Create an app password with your provider and paste it here.';
  };
  fields.provider.onchange=showProvider;showProvider();
  dialog.querySelector('form').onsubmit=event=>{
    event.preventDefault();
    busy(event.submitter,async()=>{
      await api('mailbox/connect',{provider:fields.provider.value,server:fields.server.value,address:fields.address.value,password:fields.password.value});
      fields.password.value='';closeOwn(dialog,event.target);await redraw();toast('Email connected.');
    });
  };
}

function showMailbox() {
  const dialog=modal('Email connected',`<div class="modal-body"><p>${h(state.data.mailbox.address)}</p>
    <p class="muted small">Your agent can get the newest sign-in code for the job it is working on. Disconnecting deletes the app password from ApplyDesk; revoke it with your provider too.</p></div>`,
    '<button class="danger" data-disconnect>Disconnect</button>');
  const button=dialog.querySelector('[data-disconnect]');
  button.onclick=()=>busy(button,async()=>{
    await api('mailbox/disconnect',{});closeOwn(dialog,button);await redraw();toast('Email disconnected.');
  });
}

// Escape closes the dialog, so unsaved text is kept until it is saved or the page reloads.
let unsavedStyle=null;

async function editWritingStyle() {
  const {text}=await api('writing-style');
  const restored=unsavedStyle!==null&&unsavedStyle!==text;
  const dialog=modal('Writing style',`<form><div class="modal-body"><label>How your agent should write short answers<textarea name="text" rows="18" placeholder="Describe your voice, or paste a writing guide.">${h(restored?unsavedStyle:text)}</textarea></label>
    ${restored?'<p class="muted small" data-restored>Your unsaved changes are back. Save them, or reload the page to drop them.</p>':''}
    <p class="muted small">This guides voice and structure only. Facts still come from your profile, résumé and the job listing.</p></div><div class="modal-foot"><button class="primary">Save writing style</button></div></form>`);
  const form=dialog.querySelector('form'),field=form.elements.text;
  field.oninput=()=>{unsavedStyle=field.value;};
  form.onsubmit=event=>{
    event.preventDefault();
    busy(event.submitter,async()=>{
      const sent=field.value;
      await api('writing-style',{text:sent});
      if(unsavedStyle===sent)unsavedStyle=null;
      closeOwn(dialog,form);await redraw();toast('Writing style saved.');
    });
  };
}
