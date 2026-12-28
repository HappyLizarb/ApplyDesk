// A classic script in the page head: the saved theme is on the page before the stylesheets load, so no other theme is painted first.
(()=>{
  'use strict';
  const root=document.documentElement,system=matchMedia('(prefers-color-scheme: dark)');
  // The choice is a cookie, like the sidebar's, because each launch uses a new port. No cookie means the page follows macOS.
  const saved=/(?:^|; )theme=(light|dark)(?:;|$)/.exec(document.cookie);
  if(saved)root.dataset.theme=saved[1];
  document.addEventListener('DOMContentLoaded',bindButton);

  // The button names the theme a click leads to, also after macOS changes its own. A page without the button only applies the saved theme.
  function bindButton() {
    const button=document.querySelector('#toggle-theme');
    if(!button)return;
    const followed=()=>system.matches?'dark':'light';
    const other=()=>(root.dataset.theme||followed())==='dark'?'light':'dark';
    const label=()=>{
      const text=`Switch to ${other()} mode`;
      button.title=text;button.setAttribute('aria-label',text);
    };
    label();system.addEventListener('change',label);
    button.onclick=()=>{
      const theme=other();
      // Choosing what macOS already shows goes back to following it. The cookie stays one plain word: the server refuses a cookie header it cannot parse.
      if(theme===followed()){
        delete root.dataset.theme;
        document.cookie='theme=; Max-Age=0; Path=/; SameSite=Strict';
      } else {
        root.dataset.theme=theme;
        document.cookie=`theme=${theme}; Max-Age=31536000; Path=/; SameSite=Strict`;
      }
      label();
    };
  }
})();
