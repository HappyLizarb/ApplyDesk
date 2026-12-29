import {state,h,api,refresh,busy,toast,modal} from './ui.js';

// The button sits beside the email field; the connection saves at once, apart from the profile form.
export function mailboxButton() {
  const {connected,address,expired}=state.data.mailbox||{};
  const [label,title]=expired?['Reconnect','Your Google sign-in has expired']:
    connected?['Connected','Connected to '+address]:['Connect','Let your agent read the emails that arrive while it works on a job'];
  return `<button type="button" class="quiet" data-mailbox title="${h(title)}">${label}</button>`;
}

export function writingStyleSection() {
  return `<div class="profile-detail-list"><div class="panel-heading"><h3>Writing style · optional</h3></div>
    <p class="muted small" data-style-status>${styleStatus()}</p><button type="button" class="quiet profile-add" data-writing-style>Edit writing style</button></div>`;
}

const styleStatus=()=>state.data.has_writing_style?'Saved. Your agent follows it when it writes short answers and cover letters.':'Not added. Your agent writes plainly.';

export function bindConnections(form) {
  // No busy() here: a disabled button could not take the focus back when the dialog closes.
  form.querySelector('[data-writing-style]').onclick=()=>editWritingStyle().catch(error=>toast(error.message,true));
  form.querySelector('[data-mailbox]').onclick=openMailbox;
}

// Whether a sign-in window was opened and the mailbox is not connected yet.
let unfinished=false;

// A working connection shows its dialog; any other state leads to Google's sign-in, once ApplyDesk has a client for it.
// Google reports a deleted or mistyped client only in its own window, so after a sign-in that did not connect,
// the next click also offers another client file.
function openMailbox() {
  const {mailbox}=state.data;
  if(mailbox.connected&&!mailbox.expired){unfinished=false;showMailbox();}
  else if(mailbox.google_ready&&!unfinished)signIn();
  else chooseClient(mailbox.google_ready);
}

// Replace only the changed controls, so unsaved profile edits stay as typed.
function draw() {
  const form=document.querySelector('#profile-form'),button=form?.querySelector('[data-mailbox]');
  if(!button)return;
  const focused=document.activeElement===button;
  button.outerHTML=mailboxButton();
  if(focused)form.querySelector('[data-mailbox]').focus();
  form.querySelector('[data-style-status]').textContent=styleStatus();
  bindConnections(form);
}

const redraw=async()=>{await refresh();draw();};

// A slow request may finish after the user opened another dialog; that one stays open.
const closeOwn=(dialog,control)=>{if(control.isConnected)dialog.close();};

// Google's page must open within the click itself: opened any later, Chrome would block it as a pop-up nobody asked for.
function signIn() {
  if(window.open('/oauth/google/start','applydesk-google','popup,width=520,height=720'))unfinished=true;
  else toast('Allow pop-ups for ApplyDesk, then try again.',true);
}

// The sign-in window cannot report back to this page. The page's regular look at the workspace does: the button
// follows the connection on whatever page is shown, and a sign-in that was under way is announced once it is saved.
let shown='';
export function syncConnections() {
  const {mailbox,has_writing_style}=state.data,now=JSON.stringify([mailbox,has_writing_style]);
  if(unfinished&&mailbox?.connected&&!mailbox.expired){
    unfinished=false;
    const dialog=document.querySelector('#modal');
    if(dialog.open&&dialog.querySelector('[data-retry]'))dialog.close();  // The second try it offered is no longer needed.
    toast('Email connected.');
  }
  if(now===shown)return;
  shown=now;draw();
}

// Google signs users in only for an OAuth client, which the user creates once in their own Google Cloud project.
// With a client already saved, the dialog is the second try: sign in again, or put another client file in its place.
function chooseClient(retry=false) {
  // A mailbox whose sign-in expired is still saved, so this is also where it can be removed.
  const saved=retry&&state.data.mailbox.connected?'<button type="button" class="danger" data-disconnect>Disconnect</button>':'';
  const dialog=modal('Connect your email',`<div class="modal-body"${retry?' data-retry':''}><p>${retry?'The last sign-in did not finish. Sign in again, or choose another OAuth client file if Google reported a problem with the client.':
      'Google sign-in needs a one-time setup: choose the OAuth client file from your Google Cloud project. The README has the steps.'}</p>
    <input type="file" hidden accept=".json" aria-label="OAuth client file"></div>`,
    retry?saved+'<button type="button" data-choose-client>Choose another client file</button><button type="button" class="primary" data-sign-in>Sign in with Google</button>':
      '<button type="button" class="primary" data-choose-client>Choose client file</button>');
  const input=dialog.querySelector('input'),button=dialog.querySelector('[data-choose-client]'),again=dialog.querySelector('[data-sign-in]');
  button.onclick=()=>input.click();
  if(again)again.onclick=()=>{signIn();dialog.close();};
  const off=dialog.querySelector('[data-disconnect]');
  if(off)off.onclick=()=>disconnect(dialog,off);
  input.onchange=()=>busy(button,async()=>{
    const [file]=input.files;
    input.value='';
    if(!file)return;
    const text=await file.text();
    let client;
    try {client=JSON.parse(text);}
    catch(error) {throw new Error('This file is not JSON. Choose the client file that Google Cloud lets you download.');}
    await api('mailbox/google/client',{client});
    await refresh();
    if(!button.isConnected)return;
    dialog.querySelector('.modal-body').innerHTML='<p>Google sign-in is ready.</p>';
    dialog.querySelector('.modal-foot').innerHTML='<button type="button" class="primary" data-sign-in>Sign in with Google</button>';
    const start=dialog.querySelector('[data-sign-in]');
    start.onclick=()=>{signIn();dialog.close();};
    start.focus();
  });
}

// The dialog names the inbox, so the user sees which connection Disconnect ends.
function showMailbox() {
  const dialog=modal('Email connected',`<div class="modal-body"><p>${h(state.data.mailbox.address)}</p>
    <p class="muted small">While your agent works on a job, it reads the emails that arrive, up to 10 minutes back, to find verification codes and links. Their text reaches its AI provider. Disconnecting removes ApplyDesk’s access.</p></div>`,
    '<button class="danger" data-disconnect>Disconnect</button>');
  const button=dialog.querySelector('[data-disconnect]');
  button.onclick=()=>disconnect(dialog,button);
}

// ApplyDesk forgets the mailbox at once; a sign-in window that is still open can no longer connect it.
const disconnect=(dialog,button)=>busy(button,async()=>{
  await api('mailbox/disconnect',{});unfinished=false;closeOwn(dialog,button);await redraw();toast('Email disconnected.');
});

// Escape closes the dialog, so unsaved text is kept until it is saved or the page reloads.
let unsavedStyle=null;

async function editWritingStyle() {
  const {text}=await api('writing-style');
  const restored=unsavedStyle!==null&&unsavedStyle!==text;
  const dialog=modal('Writing style',`<form><div class="modal-body"><label>How your agent should write short answers and cover letters<textarea name="text" rows="18" placeholder="Describe your voice, or paste a writing guide.">${h(restored?unsavedStyle:text)}</textarea></label>
    ${restored?'<p class="muted small" data-restored>Your unsaved changes are back. Save them, or reload the page to drop them.</p>':''}</div><div class="modal-foot"><button class="primary">Save writing style</button></div></form>`);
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
