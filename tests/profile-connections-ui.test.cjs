const assert=require('node:assert/strict');
const {workspace,routeRequest,origin,browserTest,screenshot}=require('./documents-ui.test.cjs');

// A synthetic mailbox and writing guide; no mail server or real password is involved.
const data=workspace();
data.profile.identity={legal_name:'Example Person',email:'alex@example.test'};
data.profile.revision=4;
data.profile.preferences.minimum_salary='80000';
data.mailbox={connected:false,address:''};data.has_writing_style=false;
const fixture={data,writes:[],style:'',refuse:true,refuseStyle:'',hold:null};
const guide='</textarea><b>Write plainly.</b>',address='alex+<b>x</b>@example.test';
const toast=(page,text)=>page.waitForFunction(text=>document.querySelector('#toast').textContent===text,text);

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
    if(fixture.refuse){fixture.refuse=false;return route.fulfill({status:400,json:{error:'The mail server refused this sign-in.'}});}
    if(fixture.hold)await fixture.hold;
    const connected=url.pathname.endsWith('/connect');
    fixture.data.mailbox={connected,address:connected?address:''};
    return route.fulfill({json:{connected}});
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
  const salary=page.getByLabel('Minimum desired salary · US dollars per year');
  assert.equal(await salary.inputValue(),'80,000');
  await salary.fill('$95,000');
  await page.getByRole('button',{name:'Add referral',exact:true}).click();
  await page.getByPlaceholder('Referrer’s name').fill('Sam <Test>');
  await page.getByLabel('Company that you were referred to').fill('Example & Co.');
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  assert.deepEqual(data.profile.referrals,[{company:'Example & Co.',referrer:'Sam <Test>',email:''}]);
  assert.equal(data.profile.preferences.minimum_salary,'95000');
  await page.reload();
  assert.equal(await salary.inputValue(),'95,000');
  assert.equal(await page.getByPlaceholder('Referrer’s name').inputValue(),'Sam <Test>');
}

// Connecting saves at once, shows a refusal in place and leaves unsaved profile edits alone.
async function mailboxChecks(page) {
  await page.locator('[name="skills"]').fill('Unsaved skill');
  const dialog=page.locator('#modal'),connect=page.locator('[data-mailbox]');
  await connect.click();
  assert.equal(await dialog.locator('[name=address]').inputValue(),'alex@example.test');
  assert.equal(await dialog.locator('[name=server]').isVisible(),false);
  assert.match(await dialog.locator('[data-help]').getAttribute('href'),/^https:\/\/myaccount\.google\.com\//);
  await dialog.locator('[name=provider]').selectOption('other');
  assert.equal(await dialog.locator('[name=server]').isVisible(),true);
  assert.equal(await dialog.locator('[data-help]').isVisible(),false);
  await dialog.locator('[name=server]').fill('imap.example.com');
  await dialog.locator('[name=password]').fill('synthetic');
  await screenshot(page,'mailbox-dialog.png');
  await dialog.locator('.primary').click();
  await errorChecks(page,'The mail server refused this sign-in.');
  await dialog.locator('.primary').click();
  await toast(page,'Email connected.');
  assert.equal(await dialog.isVisible(),false);
  assert.equal(await dialog.locator('[name=password]').inputValue(),'');
  assert.deepEqual(fixture.writes.at(-1),{path:'/api/mailbox/connect',data:{provider:'other',server:'imap.example.com',address:'alex@example.test',password:'synthetic'}});
  assert.equal(await connect.textContent(),'Connected');
  await connect.click();
  assert.equal(await dialog.locator('.modal-body p').first().textContent(),address);
  await dialog.locator('[data-disconnect]').click();
  await toast(page,'Email disconnected.');
  assert.equal(await connect.textContent(),'Connect');
  assert.equal(await page.locator('[name="skills"]').inputValue(),'Unsaved skill');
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

// A sign-in that finishes late must not close, or lose text from, a dialog that was opened meanwhile.
async function slowConnectChecks(page) {
  let answer;fixture.hold=new Promise(resolve=>{answer=resolve;});
  const dialog=page.locator('#modal');
  await page.locator('[data-mailbox]').click();
  await dialog.locator('[name=password]').fill('synthetic');await dialog.locator('.primary').click();
  await dialog.locator('.close').click();
  await page.getByRole('button',{name:'Add referral',exact:true}).click();
  await page.locator('[data-writing-style]').click();await dialog.locator('[name=text]').fill('Typed meanwhile');
  answer();fixture.hold=null;
  await toast(page,'Email connected.');
  assert.equal(await dialog.isVisible(),true);
  assert.equal(await dialog.locator('[name=text]').inputValue(),'Typed meanwhile');
  assert.equal(await page.locator('[data-mailbox]').textContent(),'Connected');
  // Escape keeps the unsaved text and returns the focus to the button.
  await page.keyboard.press('Escape');
  assert.equal(await page.evaluate(()=>document.activeElement.hasAttribute('data-writing-style')),true);
  await page.keyboard.press('Enter');
  await dialog.locator('[data-restored]').waitFor();
  assert.equal(await dialog.locator('[name=text]').inputValue(),'Typed meanwhile');
  await dialog.locator('.close').click();
}

// Files can be newer than the ApplyDesk that is still running; the buttons then say what to do.
async function olderAppChecks(page) {
  const {mailbox}=data;delete data.mailbox;
  await page.reload();
  for(const button of ['[data-mailbox]','[data-writing-style]']){
    await page.locator('#toast').evaluate(node=>{node.textContent='';});
    await page.locator(button).click();
    await toast(page,'ApplyDesk needs a full restart to use this. Quit it and open it again.');
    assert.equal(await page.locator('#modal').isVisible(),false);
  }
  data.mailbox=mailbox;await page.reload();
}

// The guide is stored apart from the profile, so editing it does not unconfirm any fact.
async function writingChecks(page) {
  await page.locator('[name="confirmed"]').check();
  await page.locator('[data-writing-style]').click();
  await page.locator('#modal [name=text]').fill('x'.repeat(40020));
  assert.equal((await page.locator('#modal [name=text]').inputValue()).length,40020);
  fixture.refuseStyle='Keep the writing style under 40,000 characters.';
  await page.locator('#modal .primary').click();
  await errorChecks(page,fixture.refuseStyle);
  fixture.refuseStyle='';
  await page.locator('#modal [name=text]').fill(guide);
  await screenshot(page,'writing-style-dialog.png');
  await page.locator('#modal .primary').click();
  await toast(page,'Writing style saved.');
  assert.equal(await page.locator('#modal').isVisible(),false);
  assert.equal(fixture.style,guide);
  assert.match(await page.locator('[data-style-status]').textContent(),/^Saved\./);
  assert.equal(await page.locator('[name="confirmed"]').isChecked(),true);
  await page.locator('[data-writing-style]').click();await page.locator('#modal').waitFor();
  assert.equal(await page.locator('#modal [name=text]').inputValue(),guide);
  assert.equal(await page.locator('#modal [data-restored]').count(),0);
  await page.locator('#modal .close').click();
}

async function layoutChecks(page) {
  for(const width of [1440,390])for(const theme of ['light','dark']){
    await page.setViewportSize({width,height:950});await page.emulateMedia({colorScheme:theme});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`${width}, ${theme}`);
    const button=await page.locator('[data-mailbox]').boundingBox(),input=await page.locator('[name="identity.email"]').boundingBox();
    assert.ok(button.y+button.height<=input.y+1,'The Connect button must not cover the email field.');
    await screenshot(page,`profile-connections-${width}-${theme}.png`,{fullPage:true});
  }
}

browserTest('Referrals, minimum salary, email connection and writing style',{fixture,route,viewport:{width:1440,height:950}},async page=>{
  await referralChecks(page);await mailboxChecks(page);await writingChecks(page);
  await slowConnectChecks(page);await olderAppChecks(page);await layoutChecks(page);
});
