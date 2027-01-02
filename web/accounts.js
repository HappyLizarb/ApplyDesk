import {state,h,icon,api,refresh,busy,toast,modal,showDialogError} from './ui.js';

let shownRows='';

const accounts=()=>state.data?.employer_accounts||[];

function accountRow(row) {
  const password=row.has_password?`<span class="account-password" data-password="${h(row.id)}">Loading…</span>
    <button type="button" class="quiet" data-copy="${h(row.id)}" aria-label="Copy ${h(row.company)} password">Copy</button>`:
    '<span class="badge needs_review">No password saved</span>';
  // The company name is the link to the employer's sign-in site; the address shows on hover.
  return `<div class="account-row" data-account="${h(row.id)}"><div class="account-identity"><h3><a href="${h(row.origin)}" target="_blank" rel="noopener noreferrer" title="${h(row.origin.replace(/^https:\/\//,''))}">${h(row.company)}</a></h3>
    <div class="small">${h(row.account)}</div></div>
    <div class="account-actions">${password}<button type="button" class="quiet" data-edit="${h(row.id)}" aria-label="Edit ${h(row.company)} account">Edit</button></div></div>`;
}

// Passwords stay out of the regularly refreshed state; this page fetches them when it opens.
export function renderAccounts(root) {
  const rows=accounts();shownRows=JSON.stringify(rows);
  root.innerHTML=`<div class="page-head"><h1>Accounts</h1></div><section class="panel">${rows.map(accountRow).join('')||
    `<div class="empty"><div class="empty-symbol">${icon('key')}</div><h2>No employer accounts yet</h2><p>When your agent creates an account on an employer’s site, the sign-in details are saved here.</p></div>`}</section>`;
  root.querySelectorAll('[data-password]').forEach(async field=>{
    try {field.textContent=await readPassword(field.dataset.password);}
    catch(error) {field.textContent='Could not read password';toast(error.message,true);}
  });
  root.querySelectorAll('[data-copy]').forEach(button=>button.onclick=()=>busy(button,async()=>{
    await navigator.clipboard.writeText(await readPassword(button.dataset.copy));toast('Password copied.');
  }));
  root.querySelectorAll('[data-edit]').forEach(button=>button.onclick=()=>editAccount(button.dataset.edit,root));
}

// Background refreshes redraw only a changed list, so passwords do not flicker.
export function updateAccounts(root) {
  if(JSON.stringify(accounts())!==shownRows)renderAccounts(root);
}

const readPassword=async id=>(await api('account/password',{id})).password;

// Show the saved password in an account form; if it cannot be read, a blank field still keeps it.
async function fillPassword(input,id) {
  try {
    const password=await readPassword(id);
    if(!input.value)input.value=password;
  } catch(error) {showDialogError(input,error.message);}
}

// A blank password keeps the saved one; the sign-in site stays fixed so a password cannot move to another site.
function editAccount(id,root) {
  const row=accounts().find(item=>item.id===id);
  const dialog=modal(row.company+' account',`<form><div class="modal-body"><label>Account email or username<input name="account" value="${h(row.account)}" maxlength="500" autocomplete="off" required></label>
    <label class="detail-section">Password<input name="password" type="text" maxlength="1000" autocomplete="off" spellcheck="false" placeholder="${row.has_password?'Saved · leave blank to keep':'Enter the account password'}"></label>
    <p class="muted small">This changes what ApplyDesk remembers, not the password on the employer’s site.</p></div><div class="modal-foot"><button class="primary">Save account</button></div></form>`);
  bindAccountForm(dialog,{account:row,root});
}

// Only the job form can supply an origin. The Accounts page always edits the existing sign-in site.
export function bindAccountForm(dialog,{job,account,root}) {
  const row=job||account,form=dialog.querySelector('form');
  const passwordId=job?job.employer_account_id:account.id;
  if(row.has_password&&passwordId)fillPassword(form.password,passwordId);
  form.onsubmit=event=>{
    event.preventDefault();
    busy(event.submitter,async()=>{
      const fields={id:row.id,account:form.account.value,password:form.password.value};
      if(job)fields.account_origin=form.origin.value;
      await api(job?'job/account':'account/save',fields);
      form.password.value='';
      await refresh();
      dialog.close();
      if(root&&state.view==='accounts')renderAccounts(root);
      toast('Account saved.');
    });
  };
}
