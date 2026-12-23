const assert=require('node:assert/strict');
const {workspace,origin,browserTest,screenshot}=require('./documents-ui.test.cjs');

const copiedToast='Copied. Paste it into your agent.';

// Runs in the page before its scripts: records copied text, or rejects when a denial is simulated.
function stubClipboard() {
  window.copied=[];
  Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>{
    if(window.denyClipboard)throw new Error('Clipboard access was denied.');
    window.copied.push(text);
  }}});
}

// Refreshing through the shipped module follows the same workspace-updated path as polling.
async function refresh(page) {
  await page.evaluate(()=>import('/ui.js').then(module=>module.refresh()));
}

// Wait until this page load has copied `count` requests, confirm the toast, and return them.
async function copiedAfter(page,count) {
  await page.waitForFunction(count=>window.copied.length===count,count);
  assert.equal(await page.locator('#toast:not([hidden])').textContent(),copiedToast);
  return page.evaluate(()=>window.copied);
}

// The sidebar holds only navigation and Quit; the longer confirmation for an open run still fits.
async function sidebarLayoutChecks(page,fixture) {
  for(const width of [1440,390])for(const theme of ['light','dark']){
    fixture.data.run_open=true;
    await page.setViewportSize({width,height:900});await page.emulateMedia({colorScheme:theme});
    await page.goto(origin+'/#applications');await page.reload();
    await page.click('#quit-app');
    assert.equal((await page.locator('#quit-app').textContent()).trim(),'Quit and end the run');
    const sidebar=await page.locator('.sidebar').boundingBox(),quit=await page.locator('#quit-app').boundingBox();
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`Overflow: ${width}, ${theme}`);
    assert.ok(quit.x>=sidebar.x&&quit.x+quit.width<=sidebar.x+sidebar.width,`Quit fits: ${width}, ${theme}`);
    if(width<=720)assert.ok(quit.x+quit.width>=sidebar.x+sidebar.width-24,'Quit stays at the right edge');
    await screenshot(page.locator('.sidebar'),`sidebar-quit-${width}-${theme}.png`);
    await page.keyboard.press('Escape');
  }
  delete fixture.data.run_open;
  await page.setViewportSize({width:1440,height:950});await page.emulateMedia({colorScheme:'light'});
}

// Find jobs copies the saved role request, the open-ended prefix without roles, and reports failures.
async function findJobsChecks(page,fixture) {
  fixture.data=workspace();fixture.data.jobs=[];
  const before=fixture.writes.length,find=page.locator('[data-find-first]');
  await page.goto(origin+'/#applications');await page.reload();
  assert.equal((await find.textContent()).trim(),'Find jobs');
  await find.click();
  assert.deepEqual(await copiedAfter(page,1),['Find jobs matching my saved role preferences: Publishing · Entry level.']);
  fixture.data.profile.industries=[];
  await page.reload();await find.click();
  assert.deepEqual(await copiedAfter(page,1),['Find jobs for ']);
  await page.reload();await page.evaluate(()=>{window.denyClipboard=true;});await find.click();
  await page.locator('#toast.danger').getByText('Clipboard access was denied.',{exact:true}).waitFor();
  assert.deepEqual(await page.evaluate(()=>window.copied),[]);
  assert.equal(fixture.writes.length,before,'Copying never posts a request to ApplyDesk');
}

// Job details copy one apply request with fallbacks, and stay disabled for finished applications.
async function applyRequestChecks(page,fixture) {
  fixture.data=workspace();fixture.data.jobs[0].status='new';
  fixture.data.jobs.push({...fixture.data.jobs[0],id:'unnamed',title:'',company:''});
  await page.goto(origin+'/#applications');await page.reload();
  await page.click('[data-detail="job"]');
  const copy=page.locator('#copy-apply');
  assert.equal(await copy.textContent(),'Copy apply request');
  assert.equal(await copy.getAttribute('class'),'primary');
  await copy.click();
  await page.locator('#modal').waitFor({state:'hidden'});
  assert.equal((await copiedAfter(page,1)).length,1);
  await page.locator('[data-detail="unnamed"]').dispatchEvent('click');await copy.click();
  assert.deepEqual(await copiedAfter(page,2),['Apply to Publishing Assistant at Example (job job).',
    'Apply to this job at this employer (job unnamed).']);
  for(const change of [{status:'submitted'},{manual_status:'submitted'},{manual_status:'skipped'}]){
    Object.assign(fixture.data.jobs[0],{status:'new',manual_status:null},change);
    await refresh(page);await page.click('[data-detail="job"]');
    assert.equal(await copy.isDisabled(),true,JSON.stringify(change));
    await page.locator('#modal .close').click();
  }
  await page.click('#add-job');
  assert.equal(await page.locator('#modal .field-help').textContent(),'Saves the link to your tracker. Ask your agent to apply, or mark it Submitted if you already applied.');
  await screenshot(page,'add-application.png');
  // The company is required: without it, a sent application could not answer "have you applied here before?".
  const dialog=page.locator('#modal'),company=dialog.getByLabel('Company');
  await dialog.locator('[name=url]').fill('https://example.test/jobs/own');
  await dialog.locator('.primary').click();
  assert.equal(await company.evaluate(node=>node.matches(':invalid')&&node===document.activeElement),true);
  await company.fill('Example & Co.');
  await dialog.locator('.primary').click();
  await page.waitForFunction(()=>document.querySelector('#modal-title')?.textContent!=='Add application');
  assert.equal(await dialog.getByRole('heading').first().textContent(),'Publishing Assistant');
  assert.deepEqual(fixture.writes.at(-1),{path:'/api/job/add',data:{url:'https://example.test/jobs/own',company:'Example & Co.',title:''}});
  // A slow answer must not replace a form that was opened meanwhile.
  await dialog.locator('.close').click();
  let answer;fixture.holdAdd=new Promise(resolve=>{answer=resolve;});
  for(const name of ['First','Second']){
    await page.click('#add-job');
    await dialog.locator('[name=url]').fill('https://example.test/jobs/'+name);await company.fill(name);
    if(name==='First'){await dialog.locator('.primary').click();await page.keyboard.press('Escape');}
  }
  answer();fixture.holdAdd=null;
  await page.waitForFunction(()=>document.querySelector('#toast').textContent==='Application added.');
  assert.equal(await dialog.isVisible(),true);
  assert.equal(await company.inputValue(),'Second');
}

// These controls only copy text for the user's agent.
const fixture={data:workspace(),writes:[]};
browserTest('Sidebar layout and agent request copying',
  {fixture,viewport:{width:1440,height:950}},async page=>{
    await page.addInitScript(stubClipboard);
    await sidebarLayoutChecks(page,fixture);
    await findJobsChecks(page,fixture);await applyRequestChecks(page,fixture);
  });
