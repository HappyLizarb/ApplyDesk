const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');
const load = process.env.APPLYDESK_NODE_MODULES ? createRequire(path.join(process.env.APPLYDESK_NODE_MODULES, '__test__.cjs')) : require;
const {chromium} = load('playwright');
const origin = 'http://127.0.0.1:63498', web = path.resolve(__dirname, '../web');
// The server refuses deletion while the agent has an application form open.
const jobInProgress = 'Your agent is applying to a job. Try again once it records that job\'s outcome, or after it ends the run.';

// Fictional documents and an existing application exercise deletion without personal files.
function workspace() {
  const resume = {id: 'resume', kind: 'resume', filename: 'Resume <example>.pdf', category: 'Publishing', role: 'Publishing', years: '0', levels: ['Entry level'], image_paths: ['resume/page.png'], source_path: 'resume/original.pdf', pdf_path: 'resume/original.pdf'};
  return {
    resumes: [resume], documents: [], tasks: [], profile_schema: 15,
    profile: {identity: {city: ''}, education: [], experiences: [], projects: [], authorizations: [], websites: [], skills: [],
      industries: [{name: 'Publishing', years: '0', levels: ['Entry level']}], preferences: {levels: ['Entry level'], disability: 'unknown', veteran: 'unknown'}, confirmed: true},
    jobs: [{id: 'job', company: 'Example', title: 'Publishing Assistant', status: 'submitted', resume_id: 'resume', cover_state: 'not_required', history: []}],
  };
}

// The complete app is served through intercepted routes; unexpected network access fails.
async function routeRequest(route, fixture) {
  const request = route.request(), url = new URL(request.url());
  assert.equal(url.origin, origin);
  if (url.pathname === '/api/state') return route.fulfill({json: fixture.data});
  if (url.pathname === '/api/document') {
    const records=[...(fixture.data.uploads||[]),...(fixture.data.resumes||[]),...fixture.data.documents];
    const record=records.find(item=>item.id===url.searchParams.get('id'));
    if(!record)return route.fulfill({status:400,json:{error:'Document not found.'}});
    return route.fulfill({json:record});
  }
  if (url.pathname.endsWith('/page.png')) {
    const pixel=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jZ1sAAAAASUVORK5CYII=','base64');
    return route.fulfill({body:pixel,contentType:'image/png'});
  }
  if (url.pathname.startsWith('/asset/')) return route.fulfill({body:'Synthetic document',contentType:'text/plain'});
  if (request.method() === 'POST') return routeWrite(route,fixture,url);
  const file = path.resolve(web, '.' + (url.pathname === '/' ? '/index.html' : url.pathname));
  assert.ok(file.startsWith(web + path.sep));
  const headers={'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-src 'self'; object-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"};
  return route.fulfill({body: fs.readFileSync(file), headers, contentType: file.endsWith('.js') ? 'text/javascript' : file.endsWith('.css') ? 'text/css' : 'text/html'});
}

// Mutate only the synthetic workspace used by the browser fixture.
async function routeWrite(route,fixture,url) {
  const request=route.request();
  const data = request.postDataJSON();
  fixture.writes.push({path: url.pathname, data});
  if (url.pathname === '/api/choose-resume') {
    fixture.data.tasks=[{id:'choose-resume',status:'done',result:{selected:!!fixture.picked}}];
    return route.fulfill({json:{task:'choose-resume'}});
  }
  if (url.pathname === '/api/resume/details') {
    if (fixture.failDetails) return route.fulfill({status: 400, json: {error: 'Details refused.'}});
    const {document_id,...details}=data;
    Object.assign(fixture.data.resumes.find(item=>item.id===document_id),details);
    return route.fulfill({json:{saved:true}});
  }
  if (url.pathname === '/api/job/add') {
    if(fixture.holdAdd)await fixture.holdAdd;
    return route.fulfill({json:fixture.data.jobs[0]});
  }
  if (url.pathname === '/api/document/delete') {
    if (fixture.failDelete) return route.fulfill({status: 400, json: {error: jobInProgress}});
    fixture.data.resumes = fixture.data.resumes.filter(item => item.id !== data.document_id);
    fixture.data.uploads=(fixture.data.uploads||[]).filter(item=>item.id!==data.document_id);
    if(fixture.data.profile.transcript_id===data.document_id)fixture.data.profile.transcript_id=null;
    fixture.data.jobs.forEach(job=>{if(job.resume_id===data.document_id)job.resume_id=null;});
    return route.fulfill({json: {removed: true, cleanup_pending: false}});
  }
  throw new Error('Unexpected mutation: ' + url.pathname);
}

// Cancellation and failures keep the row; success removes only the selected library entry.
async function deletionChecks(page, fixture) {
  await page.goto(origin + '/#profile');
  await page.waitForSelector('[data-delete-document="resume"]');
  await page.click('[data-delete-document="resume"]');
  assert.ok((await page.locator('#modal').textContent()).includes('Resume <example>.pdf'));
  assert.equal(await page.locator('#modal example').count(), 0);
  await page.click('#delete-document-cancel');
  assert.equal(fixture.writes.length, 0);
  fixture.failDelete = true;
  await page.click('[data-delete-document="resume"]');
  await page.click('#delete-document-confirm');
  await page.getByText(jobInProgress, {exact: true}).waitFor();
  assert.equal(await page.locator('[data-delete-document="resume"]').count(), 1);
  fixture.failDelete = false;
  await page.click('#delete-document-confirm');
  await page.waitForSelector('#modal', {state: 'hidden'});
  assert.equal(await page.locator('[data-delete-document="resume"]').count(), 0);
  assert.equal(fixture.data.jobs[0].resume_id, null);
}

// Extra row actions must fit in both themes without horizontal page overflow.
async function layoutChecks(page, fixture) {
  fixture.data = workspace();
  for (const width of [1440, 390]) for (const theme of ['light', 'dark']) {
    await page.setViewportSize({width, height: 950});
    await page.emulateMedia({colorScheme: theme});
    await page.goto(origin + '/#profile');
    await page.reload();
    await page.waitForSelector('[data-delete-document="resume"]');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `Document overflow: ${width}, ${theme}`);
    await screenshot(page,`documents-${width}-${theme}.png`);
  }
}

// The board and detail view open the recorded attachment even when the library choice differs.
async function readOnlyDocumentChecks(page, fixture) {
  const archived={id:'archive',kind:'document',title:'Earlier resume',document_type:'resume',
    image_paths:['archive/page.png'],pdf_path:'archive/record.pdf',docx_path:'archive/record.docx'};
  fixture.data=workspace();
  fixture.data.documents=[archived];
  fixture.data.jobs[0].attachments=[{kind:'resume',document_id:'archive',filename:'Earlier resume.pdf'}];
  await page.goto(origin+'/#applications');
  await page.reload();
  const before=fixture.writes.length;
  await page.locator('tr [data-doc="archive"]').click();
  await page.waitForFunction(()=>document.querySelector('.document-page')?.naturalWidth===1);
  assert.equal(await page.getByRole('heading',{name:'Earlier resume'}).count(),1);
  assert.equal(await page.getByRole('link',{name:'Download PDF'}).getAttribute('download'),'Earlier resume.pdf');
  await page.locator('#modal .close').click();
  assert.equal(fixture.writes.length,before);
  fixture.data.documents=[];
  await page.reload();
  await page.getByText('Earlier resume.pdf · removed').waitFor();
}

// Selection and cancellation pass no path or bytes through the web interface.
async function resumePickerChecks(page,fixture) {
  fixture.data=workspace();
  await page.goto(origin+'/#profile');
  await page.reload();
  for(const selected of [false,true]){
    fixture.picked=selected;
    await page.click('#add-resume');
    await page.waitForFunction(()=>!document.querySelector('#add-resume').disabled);
    assert.deepEqual(fixture.writes.at(-1),{path:'/api/choose-resume',data:{}});
    if(selected)await page.getByText('Resume added.').waitFor();
  }
  await fileEditChecks(page,fixture);
}

// Resume details save as they change: the profile stays confirmed, and unsaved edits survive.
async function fileEditChecks(page,fixture) {
  const badge=page.locator('[data-profile-confirmation]').first(),row=page.locator('[data-resume="resume"]');
  const role=row.locator('[data-detail-role]'),years=row.locator('[data-detail-years]'),picker=row.locator('.level-picker');
  const city=page.locator('[name="identity.city"]'),last=()=>fixture.writes.at(-1);
  const written=async count=>{while(fixture.writes.length<count)await page.waitForTimeout(20);};
  assert.equal(await page.locator('nav [data-view]').count(),3);
  assert.equal(await page.getByRole('button',{name:'Add resume',exact:true}).getAttribute('class'),'quiet profile-add');
  assert.deepEqual(await picker.locator('.level-tag').allTextContents(),['Entry level']);
  let count=fixture.writes.length;
  await role.fill('Museum <work>');await role.press('Enter');
  await written(count+1);
  assert.deepEqual(last(),{path:'/api/resume/details',data:{document_id:'resume',role:'Museum <work>',years:'0',levels:['Entry level']}});
  await years.fill('3');
  await picker.locator('summary').click();
  await picker.locator('[value="Senior"]').check();await picker.locator('[value="Manager"]').check();
  assert.equal(await picker.getAttribute('open'),'');
  await written(count+4);
  assert.deepEqual(last().data,{document_id:'resume',role:'Museum <work>',years:'3',levels:['Entry level','Senior','Manager']});
  await screenshot(page,'resume-levels-open.png');
  await picker.locator('[value="Manager"]').press('Escape');
  assert.equal(await picker.getAttribute('open'),null);
  assert.equal(await badge.textContent(),'Confirmed');
  assert.equal(fixture.writes.length,count+4);
  await city.fill('Example City');
  assert.equal(await badge.textContent(),'Draft');
  await role.fill('');await years.fill('');await years.blur();
  await written(count+6);
  assert.equal(last().data.role,'');
  assert.equal(await role.getAttribute('placeholder'),'Any job · general purpose');
  assert.equal(await city.inputValue(),'Example City');
  // Redrawing the profile keeps the latest details, and a refused save keeps what was typed.
  await page.click('[data-add="websites"]');
  assert.equal(await role.inputValue(),'');
  assert.deepEqual(await picker.locator('.level-tag').allTextContents(),['Entry level','Senior','Manager']);
  fixture.failDetails=true;
  await role.fill('Kept text');await role.blur();
  await page.getByText('Details refused.').waitFor();
  assert.equal(await role.inputValue(),'Kept text');
  fixture.failDetails=false;
  await page.locator('[data-document="resume"]').click();
  await page.locator('#modal .document-page').waitFor();
  await page.locator('#modal .close').click();
  assert.equal(await city.inputValue(),'Example City');
}

// Every suite exercises the shipped page through an isolated Chrome profile and local routes.
function browserTest(name,{fixture,route=routeRequest,viewport},checks) {
  test(name,async()=>{
    const browser=await chromium.launch({channel:'chrome',headless:true,chromiumSandbox:true}),errors=[];
    try {
      const page=await browser.newPage({viewport});
      page.on('pageerror',error=>errors.push(error.message));
      await page.route('**/*',request=>route(request,fixture));
      await checks(page,browser);
      assert.deepEqual(errors,[]);
    } catch(error) {
      if(errors.length)error.message+='\nBrowser errors: '+errors.join('; ');
      throw error;
    } finally {await browser.close();}
  });
}

// Capture the requested page or element only when screenshot output is enabled.
async function screenshot(target,filename,options={}) {
  const directory=process.env.APPLYDESK_TEST_SCREENSHOTS;
  if(!directory)return;
  fs.mkdirSync(directory,{recursive:true});
  await target.screenshot({...options,path:path.join(directory,filename)});
}

// A required letter shows the existing Needs input status and its reason in details.
async function requiredLetterChecks(page, fixture) {
  fixture.data = workspace();
  const issue='This application requires a cover letter. Continue it manually; letter generation is unavailable.';
  Object.assign(fixture.data.jobs[0],{status:'needs_review',cover_state:'required',exceptions:[issue]});
  await page.goto(origin + '/#applications');
  await page.reload();
  await page.locator('[data-filter="needs_review"]').click();
  assert.equal(await page.locator('[data-job-status="job"] option:checked').textContent(),'Needs input');
  await page.click('[data-detail="job"]');
  assert.equal(await page.locator('#modal [data-job-status="job"] option:checked').textContent(),'Needs input');
  assert.ok((await page.locator('#modal').textContent()).includes(issue));
}

module.exports={workspace,routeRequest,origin,browserTest,screenshot};
if(require.main===module){
  const fixture={data:workspace(),writes:[],failDelete:false};
  browserTest('Documents, attachments, resume picker and responsive layouts',
    {fixture,viewport:{width:1440,height:950}},async page=>{
      await deletionChecks(page,fixture);
      await layoutChecks(page,fixture);
      await readOnlyDocumentChecks(page,fixture);
      await resumePickerChecks(page,fixture);
      await requiredLetterChecks(page,fixture);
    });
}
