import {state,refresh,toast,api} from './ui.js';
import {renderApplications} from './applications.js';
import {renderProfile,syncProfile} from './profile.js';
import {renderAccounts,updateAccounts} from './accounts.js';
import {syncConnections} from './profile-connections.js';

const views={applications:renderApplications,profile:renderProfile,accounts:renderAccounts};

// Navigation preserves browser history and avoids needless form redraws during polling.
function navigate() {
  const requested=location.hash.slice(1)||'applications';
  state.view=Object.hasOwn(views,requested)?requested:'applications';
  document.querySelectorAll('nav [data-view]').forEach(button=>{
    const active=button.dataset.view===state.view;
    button.classList.toggle('active',active);
    if(active)button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');
  });
  const main=document.querySelector('#main');
  main.dataset.view=state.view;
  views[state.view](main);
  window.scrollTo(0,0);
}

// Initial loading failures remain visible rather than leaving an empty app window.
async function start() {
  try {
    bindSidebar();bindQuitControl();
    await refresh();navigate();
    document.querySelectorAll('nav [data-view]').forEach(button=>button.onclick=()=>location.hash=button.dataset.view);
    window.addEventListener('hashchange',navigate);
    window.addEventListener('workspace-updated',()=>{
      const main=document.querySelector('#main');
      syncConnections();syncProfile();
      if(state.view==='accounts')updateAccounts(main);
      if(state.view!=='applications')return;
      const focused=main.querySelector('select[data-job-status]:focus');
      if(!focused)renderApplications(main);
      else focused.onblur=()=>setTimeout(()=>{if(state.view==='applications'&&focused.isConnected)renderApplications(main);},0);
    });
    setInterval(()=>refresh().catch(()=>{}),3500);
  } catch(error) {
    document.querySelector('#main').textContent='Could not open the local workspace. Restart ApplyDesk and try again.';
    toast(error.message,true);
  }
}

// The choice is a cookie because each launch uses a new port, which would reset other browser storage.
function bindSidebar() {
  const button=document.querySelector('#toggle-sidebar'),sidebar=document.querySelector('#sidebar');
  const show=visible=>{
    const label=visible?'Hide sidebar':'Show sidebar';
    sidebar.hidden=!visible;button.title=label;
    button.setAttribute('aria-label',label);button.setAttribute('aria-expanded',String(visible));
  };
  show(!/(?:^|; )sidebar=hidden(?:;|$)/.test(document.cookie));
  button.onclick=()=>{
    show(sidebar.hidden);
    document.cookie=`sidebar=${sidebar.hidden?'hidden':'shown'}; Max-Age=31536000; Path=/; SameSite=Strict`;
  };
}

// The first click reveals confirmation; dismissing it never contacts the server.
function bindQuitControl() {
  const button=document.querySelector('#quit-app');
  button.onclick=()=>quitApp(button);
  document.addEventListener('click',event=>{
    if(!button.disabled&&!button.contains(event.target))setQuitExpanded(button,false);
  });
  document.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&!button.disabled)setQuitExpanded(button,false);
  });
}

// Updating the text node preserves the existing close icon; the confirmation says when quitting also ends an open run.
function setQuitExpanded(button,expanded) {
  const confirm=state.data?.run_open?'Quit and end the run':'Quit ApplyDesk';
  button.setAttribute('aria-expanded',String(expanded));
  button.querySelector('[data-quit-label]').textContent=expanded?confirm:'Quit';
  button.title=expanded?'Click again to '+confirm.charAt(0).toLowerCase()+confirm.slice(1):'Quit';
}

// Only the confirmed second click shuts down, and failures remain ready for retry.
async function quitApp(button) {
  if(button.disabled)return;
  if(button.getAttribute('aria-expanded')!=='true'){
    setQuitExpanded(button,true);return;
  }
  button.disabled=true;button.setAttribute('aria-busy','true');
  try {
    await api('shutdown',{});
    window.close();
  } catch(error) {
    button.disabled=false;button.setAttribute('aria-busy','false');
    toast(error.message,true);
  }
}

start();
