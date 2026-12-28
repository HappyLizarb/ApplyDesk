// Run with: node --test tests/theme.test.mjs
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';
import {createContext,runInContext} from 'node:vm';

const source=await readFile(new URL('../web/theme.js',import.meta.url),'utf8');
const styles=await readFile(new URL('../web/styles.css',import.meta.url),'utf8');
// The server drops the whole session when a cookie header does not parse, so the exact text written matters.
const forced=theme=>`theme=${theme}; Max-Age=31536000; Path=/; SameSite=Strict`;
const cleared='theme=; Max-Age=0; Path=/; SameSite=Strict';

// A stand-in page with a working cookie jar. Only what theme.js may touch exists, so anything else throws.
function open({cookie='',dark=false,button=true}={}) {
  const jar=new Map(cookie.split('; ').filter(Boolean).map(pair=>pair.split('=')));
  const written=[],ready=[],changed=[];
  const control=button?{title:'',attributes:{},setAttribute(name,value) {this.attributes[name]=value;}}:null;
  const system={matches:dark,addEventListener(type,handler) {assert.equal(type,'change');changed.push(handler);}};
  const document={documentElement:{dataset:{}},
    get cookie() {return [...jar].map(pair=>pair.join('=')).join('; ');},
    set cookie(text) {
      written.push(text);
      const [pair,...attributes]=text.split('; '),[name,value]=pair.split('=');
      if(attributes.includes('Max-Age=0'))jar.delete(name);else jar.set(name,value);
    },
    querySelector(selector) {assert.equal(selector,'#toggle-theme');return control;},
    addEventListener(type,handler) {assert.equal(type,'DOMContentLoaded');ready.push(handler);}};
  runInContext(source,createContext({document,matchMedia(query) {
    assert.equal(query,'(prefers-color-scheme: dark)');return system;
  }}));
  return {root:document.documentElement,button:control,jar,written,
    ready() {ready.forEach(handler=>handler());},
    macOS(dark) {system.matches=dark;changed.forEach(handler=>handler());}};
}

// The label is both the tooltip and the accessible name.
function assertLabel(page,text) {
  assert.equal(page.button.title,text);
  assert.equal(page.button.attributes['aria-label'],text);
}

// A forced dark page must look like a dark Mac, so the two copies of the dark values may not drift apart.
test('both dark token blocks hold the same declarations',()=>{
  const declarations=pattern=>{
    const block=styles.match(pattern);
    assert.ok(block,`No rule matches ${pattern}`);
    return block[1].split(';').map(line=>line.trim()).filter(Boolean);
  };
  const followed=declarations(/@media\s*\(prefers-color-scheme:\s*dark\)\s*\{\s*:root:not\(\[data-theme=light\]\)\s*\{([^}]*)\}/);
  const chosen=declarations(/\}\s*:root\[data-theme=dark\]\s*\{([^}]*)\}/);
  assert.ok(followed.length>0&&followed.every(line=>line.startsWith('--')));
  assert.ok(chosen.includes('color-scheme:dark'));
  assert.deepEqual(chosen.filter(line=>line!=='color-scheme:dark'),followed);
  assert.deepEqual(declarations(/\}\s*:root\[data-theme=light\]\s*\{([^}]*)\}/),['color-scheme:light']);
});

// With no attribute the stylesheet's own media query decides, so the page keeps following macOS.
test('without a saved choice the page follows macOS',()=>{
  for(const dark of [false,true])for(const cookie of ['','sidebar=hidden','theme=blue','theme=darker','mytheme=dark']){
    const page=open({cookie,dark});
    page.ready();
    assert.equal('theme' in page.root.dataset,false,cookie);
    assertLabel(page,dark?'Switch to light mode':'Switch to dark mode');
    assert.deepEqual(page.written,[]);
  }
});

// The attribute is set while the head is still loading, before the first paint and before any button exists.
test('a saved choice is on the page before it is ready',()=>{
  for(const theme of ['dark','light'])for(const cookie of [`theme=${theme}`,`sidebar=hidden; theme=${theme}; other=1`]){
    const page=open({cookie,dark:theme==='light'});
    assert.equal(page.root.dataset.theme,theme,cookie);
    assert.equal(page.button.title,'');
    page.ready();
    assert.equal(page.root.dataset.theme,theme,cookie);
    assertLabel(page,theme==='dark'?'Switch to light mode':'Switch to dark mode');
    assert.deepEqual(page.written,[]);
  }
});

// One click away from macOS is remembered; the click back forgets it instead of pinning the theme macOS shows.
test('a click forces the other theme and the next click follows macOS again',()=>{
  for(const dark of [false,true]){
    const page=open({dark}),shown=dark?'dark':'light',other=dark?'light':'dark';
    page.ready();
    assertLabel(page,`Switch to ${other} mode`);
    page.button.onclick();
    assert.equal(page.root.dataset.theme,other);
    assert.deepEqual(page.written,[forced(other)]);
    assert.equal(page.jar.get('theme'),other);
    assertLabel(page,`Switch to ${shown} mode`);
    page.button.onclick();
    assert.equal('theme' in page.root.dataset,false);
    assert.deepEqual(page.written,[forced(other),cleared]);
    assert.equal(page.jar.has('theme'),false);
    assertLabel(page,`Switch to ${other} mode`);
  }
});

// After a restart the choice comes from the cookie alone, and the same button still undoes it.
test('a saved choice is undone or reversed by one click',()=>{
  const undone=open({cookie:'sidebar=shown; theme=dark'});
  undone.ready();undone.button.onclick();
  assert.equal('theme' in undone.root.dataset,false);
  assert.deepEqual(undone.written,[cleared]);
  assert.deepEqual([...undone.jar],[['sidebar','shown']]);
  const reversed=open({cookie:'theme=dark',dark:true});
  reversed.ready();reversed.button.onclick();
  assert.equal(reversed.root.dataset.theme,'light');
  assert.deepEqual(reversed.written,[forced('light')]);
});

// While the page follows macOS its theme can change under the button; a forced theme stays.
test('the label keeps naming the next theme when macOS changes',()=>{
  const page=open();
  page.ready();page.macOS(true);
  assertLabel(page,'Switch to light mode');
  assert.equal('theme' in page.root.dataset,false);
  page.button.onclick();
  assert.equal(page.root.dataset.theme,'light');
  page.macOS(false);
  assert.equal(page.root.dataset.theme,'light');
  assertLabel(page,'Switch to dark mode');
  page.button.onclick();
  assert.equal(page.root.dataset.theme,'dark');
  assert.equal(page.written.at(-1),forced('dark'));
  assertLabel(page,'Switch to light mode');
});

// The sign-in result page loads the same script and has no button.
test('a page without the button only applies the saved theme',()=>{
  const page=open({cookie:'theme=dark',button:false});
  assert.equal(page.root.dataset.theme,'dark');
  page.ready();page.macOS(true);
  assert.equal(page.root.dataset.theme,'dark');
  assert.deepEqual(page.written,[]);
});

// The script must run before the stylesheets load, and the corner layout expects the button right after the sidebar toggle.
test('the page loads the theme script first and holds its button beside the sidebar toggle',async()=>{
  const html=await readFile(new URL('../web/index.html',import.meta.url),'utf8');
  const head=html.match(/<head>[\s\S]*?<\/head>/)[0],script=head.indexOf('<script src="/theme.js"></script>');
  assert.ok(script>=0&&script<head.indexOf('<link rel="stylesheet"'));
  const button=html.match(/id="toggle-sidebar"[\s\S]*?<\/button>\s*(<button[^>]*>)([\s\S]*?)<\/button>/);
  assert.equal(button[1],'<button type="button" id="toggle-theme" class="quiet">');
  for(const name of ['moon','sun']){
    assert.ok(button[2].includes(`<svg class="icon ${name}" aria-hidden="true"><use href="#icon-${name}"></use></svg>`),name);
    assert.ok(html.includes(`<symbol id="icon-${name}" `),name);
  }
});
