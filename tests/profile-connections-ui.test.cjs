const assert=require('node:assert/strict');
const {workspace,routeRequest,origin,browserTest,screenshot}=require('./documents-ui.test.cjs');

// A synthetic mailbox and writing guide; no Google page, mail server or real credential is involved.
const mailbox=changes=>({connected:false,address:'',google_ready:true,expired:false,...changes});
const data=workspace();
data.profile.identity={legal_name:'Example Person',email:'alex@example.test'};
data.profile.revision=4;
data.profile.preferences.minimum_salary='80000';
data.mailbox=mailbox();data.has_writing_style=false;
const fixture={data,writes:[],style:'',refuse:'',refuseStyle:'',hold:null};
const guide='</textarea><b>Write plainly.</b>',address='alex+<b>x</b>@example.test';
const client={installed:{client_id:'1-synthetic.apps.googleusercontent.com',client_secret:'synthetic'}};
const signIn=['/oauth/google/start','applydesk-google','popup,width=520,height=720'];
const toast=(page,text)=>page.waitForFunction(text=>document.querySelector('#toast').textContent===text,text);
const opened=page=>page.evaluate(()=>window.opened);

// Runs in the page before its scripts: records each window the page asks for and opens none, so no test reaches Google.
function stubOpen() {
  window.opened=[];
  window.open=(...details)=>{window.opened.push(details);return window.blockPopups?null:{};};
}

// Runs in the page before its scripts: the page looks at the workspace every 3.5 seconds, and here every 0.1, so a
// step that waits for the page to notice a change by itself does not wait out that timer.
function quickPoll() {
  const every=window.setInterval;
  window.setInterval=(run,wait,...rest)=>every(run,wait===3500?100:wait,...rest);
}

// The page's own next look at the workspace, without waiting for its timer.
async function refresh(page) {
  await page.evaluate(()=>import('/ui.js').then(module=>module.refresh()));
}

async function route(route,fixture) {
  const url=new URL(route.request().url()),post=route.request().method()==='POST',sent=post?route.request().postDataJSON():null;
  if(url.pathname==='/api/writing-style'){
    if(!post)return route.fulfill({json:{text:fixture.style}});
    if(fixture.refuseStyle)return route.fulfill({status:400,json:{error:fixture.refuseStyle}});
    fixture.style=sent.text;fixture.data.has_writing_style=!!sent.text;
    return route.fulfill({json:{saved:true}});
  }
  if(url.pathname.startsWith('/api/mailbox/')){
    fixture.writes.push({path:url.pathname,data:sent});
    if(url.pathname==='/api/mailbox/disconnect'){
      fixture.data.mailbox=mailbox();
      return route.fulfill({json:{connected:false}});
    }
    // The only other mailbox request saves the Google OAuth client.
    assert.equal(url.pathname,'/api/mailbox/google/client');
    if(fixture.refuse)return route.fulfill({status:400,json:{error:fixture.refuse}});
    if(fixture.hold)await fixture.hold;
    fixture.data.mailbox.google_ready=true;
    return route.fulfill({json:{ready:true}});
  }
  if(url.pathname==='/api/profile'&&post){
    fixture.data.profile={...sent,revision:fixture.data.profile.revision+1};
    return route.fulfill({json:fixture.data.profile});
  }
  return routeRequest(route,fixture);
}

// Referrals and the minimum salary save with the profile and come back as typed.
async function referralChecks(page) {
  await page.goto(origin+'/#profile');
  const salary=page.getByLabel('Minimum desired salary',{exact:true}),currency=page.getByLabel('Currency',{exact:true});
  assert.equal(await salary.inputValue(),'80,000');
  assert.equal(await currency.inputValue(),'USD');
  // A raw number gains its separators as it is typed, and the currency saves beside it.
  await salary.fill('1234567');
  assert.equal(await salary.inputValue(),'1,234,567');
  await currency.selectOption('EUR');
  assert.equal(await page.locator('.salary-fields .phone-code-display > span').first().textContent(),'EUR');
  await page.getByLabel('Pronouns',{exact:true}).fill('They/them');
  await salary.fill('$95,000');
  await page.getByRole('button',{name:'Add referral',exact:true}).click();
  await page.getByPlaceholder('Referrer’s name').fill('Sam <Test>');
  await page.getByLabel('Company that you were referred to').fill('Example & Co.');
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  assert.deepEqual(data.profile.referrals,[{company:'Example & Co.',referrer:'Sam <Test>',email:''}]);
  assert.equal(data.profile.preferences.minimum_salary,'95000');
  assert.deepEqual([data.profile.preferences.minimum_salary_currency,data.profile.preferences.pronouns],['EUR','They/them']);
  await page.reload();
  assert.equal(await salary.inputValue(),'95,000');
  assert.equal(await page.getByPlaceholder('Referrer’s name').inputValue(),'Sam <Test>');
}

// One click asks for Google's window at once, with no dialog and no request first; the button follows once the sign-in is saved.
async function connectChecks(page) {
  await page.locator('[name="skills"]').fill('Unsaved skill');
  const dialog=page.locator('#modal'),connect=page.locator('[data-mailbox]');
  assert.equal(await connect.textContent(),'Connect');
  await connect.click();
  assert.deepEqual(await opened(page),[signIn]);
  assert.equal(await dialog.isVisible(),false);
  assert.deepEqual(fixture.writes,[]);
  assert.equal(await connect.textContent(),'Connect');
  data.mailbox=mailbox({connected:true,address});
  await toast(page,'Email connected.');
  assert.equal(await connect.textContent(),'Connected');
  assert.equal(await connect.getAttribute('title'),'Connected to '+address);
  assert.deepEqual(await opened(page),[signIn]);
  // A working connection shows whose inbox it is, as text, and can be ended there.
  await connect.click();
  assert.equal(await dialog.locator('#modal-title').textContent(),'Email connected');
  assert.deepEqual(await dialog.locator('.modal-body p').allTextContents(),[address,
    'While your agent works on a job, it reads the emails that arrive, up to 10 minutes back, to find verification codes and links. Their text reaches its AI provider. Disconnecting removes ApplyDesk’s access.']);
  assert.equal(await dialog.locator('.modal-body b').count(),0);
  await screenshot(page,'mailbox-dialog.png');
  await dialog.locator('[data-disconnect]').click();
  await toast(page,'Email disconnected.');
  assert.deepEqual(fixture.writes,[{path:'/api/mailbox/disconnect',data:{}}]);
  assert.equal(await dialog.isVisible(),false);
  assert.equal(await connect.textContent(),'Connect');
  assert.deepEqual(await opened(page),[signIn]);
}

// The visible button opens the native picker of the dialog's hidden input.
async function chooseClient(page,name,text) {
  const chooser=page.waitForEvent('filechooser');
  await page.locator('#modal').getByRole('button',{name:'Choose client file',exact:true}).click();
  await (await chooser).setFiles({name,mimeType:'application/json',buffer:Buffer.from(text)});
}

// Until ApplyDesk has a Google OAuth client, Connect explains the one-time setup, takes the client file and then offers the sign-in.
async function setupChecks(page) {
  data.mailbox=mailbox({google_ready:false});
  await refresh(page);
  const dialog=page.locator('#modal'),connect=page.locator('[data-mailbox]'),before=fixture.writes.length;
  await connect.click();
  assert.equal(await dialog.locator('#modal-title').textContent(),'Connect your email');
  assert.deepEqual(await dialog.locator('.modal-body p').allTextContents(),
    ['Google sign-in needs a one-time setup: choose the OAuth client file from your Google Cloud project. The README has the steps.']);
  assert.equal(await dialog.locator('input[type=file]').getAttribute('accept'),'.json');
  assert.equal(await dialog.locator('input[type=file]').isVisible(),false);
  assert.deepEqual(await dialog.locator('.modal-foot button').allTextContents(),['Choose client file']);
  await screenshot(page,'google-setup-dialog.png');
  // A file that is not JSON is refused in the dialog and never sent.
  await chooseClient(page,'notes.json','not json');
  await errorChecks(page,'This file is not JSON. Choose the client file that Google Cloud lets you download.');
  assert.equal(fixture.writes.length,before);
  // ApplyDesk's own refusal is shown in the same place.
  fixture.refuse='This file is for a web application. In Google Cloud, create an OAuth client of type Desktop app and choose its file instead.';
  await chooseClient(page,'web.json',JSON.stringify({web:{client_id:'synthetic'}}));
  await errorChecks(page,fixture.refuse);
  assert.deepEqual(fixture.writes.at(-1),{path:'/api/mailbox/google/client',data:{client:{web:{client_id:'synthetic'}}}});
  fixture.refuse='';
  await chooseClient(page,'client.json',JSON.stringify(client));
  await dialog.getByText('Google sign-in is ready.',{exact:true}).waitFor();
  assert.deepEqual(fixture.writes.at(-1),{path:'/api/mailbox/google/client',data:{client}});
  assert.equal(await dialog.getByRole('alert').count(),0);
  assert.equal(await dialog.locator('input').count(),0);
  const start=dialog.locator('.modal-foot button');
  assert.deepEqual(await start.allTextContents(),['Sign in with Google']);
  assert.equal(await start.getAttribute('class'),'primary');
  assert.equal(await start.evaluate(node=>node===document.activeElement),true);
  await screenshot(page,'google-ready-dialog.png');
  assert.deepEqual(await opened(page),[signIn]);
  await start.click();
  assert.equal(await dialog.isVisible(),false);
  assert.deepEqual(await opened(page),[signIn,signIn]);
  data.mailbox=mailbox({connected:true,address});
  await toast(page,'Email connected.');
  assert.equal(await connect.textContent(),'Connected');
}

// Google ends a sign-in after a while. The button then asks for a new one, and a blocked window says what to allow.
async function reconnectChecks(page) {
  data.mailbox=mailbox({connected:true,address,expired:true});
  await refresh(page);
  // Adding a row draws the whole form again, with the connection as it is now and the unsaved text kept.
  await page.getByRole('button',{name:'Add website',exact:true}).click();
  const connect=page.locator('[data-mailbox]');
  assert.equal(await connect.textContent(),'Reconnect');
  assert.equal(await connect.getAttribute('title'),'Your Google sign-in has expired');
  await page.evaluate(()=>{window.blockPopups=true;});
  await connect.click();
  await toast(page,'Allow pop-ups for ApplyDesk, then try again.');
  assert.equal(await page.locator('#toast.danger:not([hidden])').count(),1);
  assert.equal(await page.locator('#modal').isVisible(),false);
  await page.evaluate(()=>{window.blockPopups=false;});
  await connect.click();
  assert.deepEqual(await opened(page),[signIn,signIn,signIn,signIn]);
  data.mailbox=mailbox({connected:true,address});
  await toast(page,'Email connected.');
  assert.equal(await connect.textContent(),'Connected');
}

// Google shows a deleted or mistyped client only in its own window. So after a sign-in that did not connect,
// the next click offers the sign-in again and another client file; a first click still goes straight to Google.
async function retryChecks(page) {
  const dialog=page.locator('#modal'),connect=page.locator('[data-mailbox]');
  const retry=['The last sign-in did not finish. Sign in again, or choose another OAuth client file if Google reported a problem with the client.'];
  const disconnect=async()=>{await connect.click();await dialog.locator('[data-disconnect]').click();await toast(page,'Email disconnected.');};
  await disconnect();
  let count=(await opened(page)).length;
  await connect.click();
  assert.equal((await opened(page)).length,count+1);
  assert.equal(await dialog.isVisible(),false);
  await connect.click();
  assert.equal((await opened(page)).length,count+1);
  assert.equal(await dialog.locator('#modal-title').textContent(),'Connect your email');
  assert.deepEqual(await dialog.locator('.modal-body p').allTextContents(),retry);
  assert.deepEqual(await dialog.locator('.modal-foot button').allTextContents(),['Choose another client file','Sign in with Google']);
  await screenshot(page,'google-retry-dialog.png');
  // The window that was still open finishes after all: the dialog that offered a second try goes away by itself.
  data.mailbox=mailbox({connected:true,address});
  await toast(page,'Email connected.');
  assert.equal(await dialog.isVisible(),false);
  assert.equal(await connect.textContent(),'Connected');
  // Another client file is saved from the same dialog, and the sign-in is then offered as after the first setup.
  await disconnect();
  count=(await opened(page)).length;
  const before=fixture.writes.length;
  await connect.click();await connect.click();
  const chooser=page.waitForEvent('filechooser');
  await dialog.getByRole('button',{name:'Choose another client file',exact:true}).click();
  await (await chooser).setFiles({name:'client.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(client))});
  await dialog.getByText('Google sign-in is ready.',{exact:true}).waitFor();
  assert.deepEqual(fixture.writes.slice(before),[{path:'/api/mailbox/google/client',data:{client}}]);
  await dialog.getByRole('button',{name:'Sign in with Google',exact:true}).click();
  assert.equal(await dialog.isVisible(),false);
  assert.equal((await opened(page)).length,count+2);
  data.mailbox=mailbox({connected:true,address});
  await toast(page,'Email connected.');
  // An expired sign-in is still a saved mailbox, so the second try can also remove it.
  data.mailbox=mailbox({connected:true,address,expired:true});
  await refresh(page);
  assert.equal(await connect.textContent(),'Reconnect');
  count=(await opened(page)).length;
  await connect.click();await connect.click();
  assert.equal((await opened(page)).length,count+1);
  assert.deepEqual(await dialog.locator('.modal-body p').allTextContents(),retry);
  assert.deepEqual(await dialog.locator('.modal-foot button').allTextContents(),['Disconnect','Choose another client file','Sign in with Google']);
  for(const width of [1440,390]){
    await page.setViewportSize({width,height:950});
    assert.ok(await dialog.evaluate(node=>node.scrollWidth<=node.clientWidth),`The three buttons fit the dialog at ${width}.`);
  }
  await page.setViewportSize({width:1440,height:950});
  await dialog.locator('[data-disconnect]').click();
  await toast(page,'Email disconnected.');
  assert.equal(await dialog.isVisible(),false);
  assert.equal(await connect.textContent(),'Connect');
  // After a disconnect the next click is a first try again, and the page follows the sign-in without being asked.
  count=(await opened(page)).length;
  await connect.click();
  assert.equal((await opened(page)).length,count+1);
  assert.equal(await dialog.isVisible(),false);
  data.mailbox=mailbox({connected:true,address});
  await toast(page,'Email connected.');
  assert.equal(await connect.textContent(),'Connected');
}

// An error must be readable inside the open dialog, at every window size and by screen readers.
async function errorChecks(page,message) {
  const note=page.locator('#modal').getByRole('alert');
  await note.filter({hasText:message}).waitFor();
  assert.equal(await page.locator('#toast').textContent()===message,false);
  for(const [width,height] of [[1280,720],[390,844],[1440,950]]){
    await page.setViewportSize({width,height});await note.scrollIntoViewIfNeeded();
    assert.ok(await note.evaluate(node=>{const box=node.getBoundingClientRect();return node===document.elementFromPoint(box.x+box.width/2,box.y+4);}),`${width}`);
    await screenshot(page,`dialog-error-${width}.png`);
  }
}

// An answer that arrives late must not close, or lose text from, a dialog that was opened meanwhile.
async function lateAnswerChecks(page) {
  let answer;fixture.hold=new Promise(resolve=>{answer=resolve;});
  const dialog=page.locator('#modal');
  data.mailbox=mailbox({google_ready:false});
  await refresh(page);
  await page.getByRole('button',{name:'Add website',exact:true}).click();
  assert.equal(await page.locator('[data-mailbox]').textContent(),'Connect');
  await page.locator('[data-mailbox]').click();
  await chooseClient(page,'client.json',JSON.stringify(client));
  await dialog.locator('.close').click();
  await page.locator('[data-writing-style]').click();await dialog.locator('[name=text]').fill('Typed meanwhile');
  answer();fixture.hold=null;
  await page.waitForFunction(()=>import('/ui.js').then(module=>module.state.data.mailbox.google_ready));
  assert.equal(await dialog.locator('#modal-title').textContent(),'Writing style');
  assert.equal(await dialog.locator('[name=text]').inputValue(),'Typed meanwhile');
  assert.equal(await dialog.getByText('Google sign-in is ready.').count(),0);
  // Escape keeps the unsaved text and returns the focus to the button.
  await page.keyboard.press('Escape');
  assert.equal(await page.evaluate(()=>document.activeElement.hasAttribute('data-writing-style')),true);
  // The sign-in that the saved client now allows can also finish while a dialog is open.
  const count=(await opened(page)).length;
  await page.locator('[data-mailbox]').click();
  assert.equal((await opened(page)).length,count+1);
  await page.locator('[data-writing-style]').click();
  await dialog.locator('[data-restored]').waitFor();
  data.mailbox=mailbox({connected:true,address});
  await toast(page,'Email connected.');
  assert.equal(await dialog.isVisible(),true);
  assert.equal(await dialog.locator('[name=text]').inputValue(),'Typed meanwhile');
  assert.equal(await page.locator('[data-mailbox]').textContent(),'Connected');
  await dialog.locator('.close').click();
}

// The guide is stored apart from the profile, so editing it does not unconfirm any fact.
async function writingChecks(page) {
  const dialog=page.locator('#modal'),text=dialog.locator('[name=text]');
  await page.locator('[name="confirmed"]').check();
  assert.equal(await page.locator('[data-style-status]').textContent(),'Not added. Your agent writes plainly.');
  await page.locator('[data-writing-style]').click();
  assert.equal(await dialog.locator('label').evaluate(node=>node.firstChild.textContent),'How your agent should write short answers and cover letters');
  assert.equal(await dialog.locator('.modal-body p').count(),0);
  // A dialog keeps its boxed fields; only the Profile page itself is flat.
  assert.deepEqual(await text.evaluate(node=>['borderTopWidth','borderLeftWidth','borderBottomWidth'].map(side=>getComputedStyle(node)[side])),['1px','1px','1px']);
  await text.fill('x'.repeat(40020));
  assert.equal((await text.inputValue()).length,40020);
  fixture.refuseStyle='Keep the writing style under 40,000 characters.';
  await dialog.locator('.primary').click();
  await errorChecks(page,fixture.refuseStyle);
  fixture.refuseStyle='';
  await text.fill(guide);
  await screenshot(page,'writing-style-dialog.png');
  await dialog.locator('.primary').click();
  await toast(page,'Writing style saved.');
  assert.equal(await dialog.isVisible(),false);
  assert.equal(fixture.style,guide);
  assert.equal(await page.locator('[data-style-status]').textContent(),'Saved. Your agent follows it when it writes short answers and cover letters.');
  assert.equal(await page.locator('[name="confirmed"]').isChecked(),true);
  await page.locator('[data-writing-style]').click();await dialog.waitFor();
  assert.equal(await text.inputValue(),guide);
  assert.equal(await dialog.locator('[data-restored]').count(),0);
  await dialog.locator('.close').click();
}

async function layoutChecks(page) {
  for(const width of [1440,390])for(const theme of ['light','dark']){
    await page.setViewportSize({width,height:950});await page.emulateMedia({colorScheme:theme});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`${width}, ${theme}`);
    const button=await page.locator('[data-mailbox]').boundingBox(),input=await page.locator('[name="identity.email"]').boundingBox();
    assert.ok(button.y+button.height<=input.y+1,'The Connect button must not cover the email field.');
    assert.ok(button.x+button.width<=input.x+input.width+1&&button.x>=input.x,'The Connect button stays within the email field\'s width.');
    await screenshot(page,`profile-connections-${width}-${theme}.png`,{fullPage:true});
  }
}

browserTest('Referrals, minimum salary, Google sign-in for email and writing style',{fixture,route,viewport:{width:1440,height:950}},async page=>{
  await page.addInitScript(stubOpen);await page.addInitScript(quickPoll);
  await referralChecks(page);await connectChecks(page);await setupChecks(page);await reconnectChecks(page);await retryChecks(page);
  await writingChecks(page);await lateAnswerChecks(page);
  assert.equal(await page.locator('[name="skills"]').inputValue(),'Unsaved skill');
  await layoutChecks(page);
});
