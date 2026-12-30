const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('./chrome.cjs');
const origin = 'http://127.0.0.1:63498', web = path.resolve(__dirname, '../web');
// The server refuses deletion while the agent has an application form open.
const jobInProgress = 'Your agent is applying to a job. Try again once it records that job\'s outcome, or after it ends the run.';

// Fictional documents and an existing application exercise deletion without personal files.
function workspace() {
  const resume = {id: 'resume', kind: 'resume', filename: 'Resume <example>.pdf', category: 'Publishing', role: 'Publishing', years: '0', levels: ['Entry level'], image_paths: ['resume/page.png'], source_path: 'resume/original.pdf', pdf_path: 'resume/original.pdf'};
  return {
    resumes: [resume], uploads: [resume], tasks: [],
    profile: {identity: {city: ''}, education: [], experiences: [], projects: [], authorizations: [], websites: [], skills: [],
      industries: [{name: 'Publishing', years: '0', levels: ['Entry level']}], preferences: {levels: ['Entry level'], disability: 'unknown', veteran: 'unknown'}, confirmed: true},
    jobs: [{id: 'job', company: 'Example', title: 'Publishing Assistant', status: 'submitted', resume_id: 'resume', history: []}],
  };
}

// The complete app is served through intercepted routes; unexpected network access fails.
async function routeRequest(route, fixture) {
  const request = route.request(), url = new URL(request.url());
  assert.equal(url.origin, origin);
  if (url.pathname === '/api/state') return route.fulfill({json: fixture.data});
  if (url.pathname === '/api/document') {
    const records=[...(fixture.data.uploads||[]),...(fixture.data.resumes||[])];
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
  if (url.pathname === '/api/profile') {
    fixture.data.profile={...data,revision:(fixture.data.profile.revision||0)+1};
    return route.fulfill({json:fixture.data.profile});
  }
  // A resume import is a background task. A replacement takes the earlier file's row and keeps what the row says it is for.
  if (url.pathname === '/api/import' && data.kind === 'resume') {
    const id='upload-'+fixture.writes.length;
    const record={id,kind:'resume',filename:data.filename,image_paths:[id+'/page.png'],source_path:id+'/original.pdf'};
    const replaced=fixture.data.resumes.find(item=>item.id===data.replace);
    if(fixture.failImport)fixture.data.tasks=[{id:'import',status:'error',message:fixture.failImport}];
    else {
      if(replaced)Object.assign(replaced,record);
      else fixture.data.resumes.push({...record,category:'General',role:'',years:'',levels:[]});
      fixture.data.tasks=[{id:'import',status:'done',result:record}];
    }
    return route.fulfill({json:{task:'import'}});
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
    for(const row of fixture.data.profile.education)if(row.transcript_id===data.document_id)row.transcript_id='';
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
  const question = await page.locator('#modal').textContent();
  assert.ok(question.includes('Resume <example>.pdf'));
  assert.ok(question.includes('delete its copy and previews. Application history and saved profile facts will stay; forms already filled with this file will need input.'));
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

// A resume's three row actions must share one line in both themes without horizontal page overflow.
async function layoutChecks(page, fixture) {
  fixture.data = workspace();
  for (const width of [1440, 390]) for (const theme of ['light', 'dark']) {
    await page.setViewportSize({width, height: 950});
    await page.emulateMedia({colorScheme: theme});
    await page.goto(origin + '/#profile');
    await page.reload();
    await page.waitForSelector('[data-delete-document="resume"]');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `Document overflow: ${width}, ${theme}`);
    const actions = await page.locator('[data-files="resumes"] .file-head').first().getByRole('button')
      .evaluateAll(buttons => buttons.map(button => ({text: button.textContent, ...button.getBoundingClientRect().toJSON()})));
    assert.deepEqual(actions.map(action => action.text), ['Preview', 'Replace', 'Delete']);
    assert.ok(actions.every((action, index) => action.y === actions[0].y && action.right <= width && (!index || action.left >= actions[index - 1].right)), `Row actions: ${width}, ${theme}`);
    await screenshot(page,`documents-${width}-${theme}.png`);
  }
}

// The job window, not the board, opens the recorded resume even when the library choice differs.
async function readOnlyDocumentChecks(page, fixture) {
  const archived={id:'archive',kind:'document',title:'Earlier resume',document_type:'resume',
    image_paths:['archive/page.png'],pdf_path:'archive/record.pdf'};
  fixture.data=workspace();
  fixture.data.uploads=[archived];
  fixture.data.jobs[0].attachments=[{kind:'resume',document_id:'archive',filename:'Earlier resume.pdf'}];
  await page.goto(origin+'/#applications');
  await page.reload();
  const before=fixture.writes.length;
  await page.click('[data-detail="job"]');
  assert.deepEqual(await page.locator('thead th').allTextContents(),['Company','Role','Compensation','Cover letter','Account','Status','']);
  assert.equal(await page.locator('tr [data-doc]').count(),0);
  await page.locator('#modal [data-doc="archive"]').click();
  await page.waitForFunction(()=>document.querySelector('.document-page')?.naturalWidth===1);
  assert.equal(await page.getByRole('heading',{name:'Earlier resume'}).count(),1);
  assert.equal(await page.getByRole('link',{name:'Download PDF'}).getAttribute('download'),'Earlier resume.pdf');
  await page.locator('#modal .close').click();
  assert.equal(fixture.writes.length,before);
  fixture.data.uploads=[];
  await page.reload();
  await page.click('[data-detail="job"]');
  await page.locator('#modal').getByText('Earlier resume.pdf · removed').waitFor();
  assert.equal(await page.locator('#modal [data-doc]').count(),0);
}

// The board opens a letter written for a job; other rows show a dash.
async function coverLetterChecks(page, fixture) {
  // A generated letter has a PDF and no uploaded original.
  const letter={id:'letter',kind:'document',document_type:'cover_letter',job_id:'job',title:'Example Applicant Cover Letter',
    filename:'Example Applicant Cover Letter.pdf',image_paths:['letter/page.png'],pdf_path:'letter/letter.pdf'};
  const cell=page.locator('tbody tr td:nth-child(4)');
  fixture.data=workspace();
  fixture.data.uploads=[letter];
  await page.goto(origin+'/#applications');
  await page.reload();
  await cell.getByText('—',{exact:true}).waitFor();
  fixture.data.jobs[0].cover_id='letter';
  await page.reload();
  await cell.locator('[data-doc="letter"]').waitFor();
  assert.equal((await cell.textContent()).trim(),'View letter');
  await cell.locator('[data-doc="letter"]').click();
  await page.getByRole('heading',{name:'Example Applicant Cover Letter',exact:true}).waitFor();
  assert.equal(await page.getByRole('link',{name:'Download PDF',exact:true}).getAttribute('download'),'Example Applicant Cover Letter.pdf');
  assert.equal(await page.locator('#modal [download]').count(),1);
  await page.locator('#modal .close').click();
  fixture.data.uploads=[];
  await page.reload();
  await cell.getByText('—',{exact:true}).waitFor();
}

// Add and Replace send the chosen file as an import; neither saves a resume's details nor un-confirms the profile.
async function resumeUploadChecks(page,fixture) {
  fixture.data=workspace();
  await page.goto(origin+'/#profile');
  await page.reload();
  const area=page.locator('[data-files="resumes"]'),row=area.locator('[data-resume]').first(),names=area.locator('.file-head strong');
  const before=fixture.writes.length;
  const choose=(button,name)=>chooseFile(page,button,name);
  const sent=(name,details={})=>({path:'/api/import',data:{...details,filename:name,kind:'resume',data:Buffer.from(name).toString('base64')}});
  assert.equal(await area.locator('input[type=file]').getAttribute('accept'),'.pdf');
  assert.equal(await area.locator('input[type=file]').isVisible(),false);
  assert.equal(await area.locator('.resume-row input[type=file]').count(),0);
  await choose(page.locator('#add-resume'),'Resume.docx');
  await page.locator('#toast.danger').getByText('Upload a nonempty PDF no larger than 20 MB.',{exact:true}).waitFor();
  assert.equal(fixture.writes.length,before);
  await choose(page.locator('#add-resume'),'Second <resume>.pdf');
  await page.getByText('Resume added.',{exact:true}).waitFor();
  assert.deepEqual(fixture.writes.at(-1),sent('Second <resume>.pdf'));
  assert.deepEqual(await names.allTextContents(),['Resume <example>.pdf','Second <resume>.pdf']);
  await choose(area.getByRole('button',{name:'Replace Resume <example>.pdf',exact:true}),'Newer.pdf');
  await page.getByText('Resume replaced.',{exact:true}).waitFor();
  assert.deepEqual(fixture.writes.at(-1),sent('Newer.pdf',{replace:'resume'}));
  assert.deepEqual(await names.allTextContents(),['Newer.pdf','Second <resume>.pdf']);
  // The new file stays in the earlier one's row, for the same kind of job.
  assert.equal(await row.locator('[data-detail-role]').inputValue(),'Publishing');
  assert.deepEqual(await row.locator('.level-tag').allTextContents(),['Entry level']);
  assert.deepEqual(fixture.writes.slice(before).map(write=>write.path),['/api/import','/api/import']);
  assert.equal(await page.locator('[data-profile-confirmation]').first().textContent(),'Confirmed');
  assert.equal(await page.locator('[name=confirmed]').isChecked(),true);
  // A refused import says why and adds nothing.
  fixture.failImport='Cannot read or preview this resume. Upload a readable PDF.';
  await choose(page.locator('#add-resume'),'Third.pdf');
  await page.locator('#toast.danger').getByText(fixture.failImport,{exact:true}).waitFor();
  fixture.failImport='';
  assert.equal(await names.count(),2);
  fixture.data=workspace();
  await page.reload();
  await fileEditChecks(page,fixture);
}

// Resume details save as they change: the profile stays confirmed, and unsaved edits survive.
async function fileEditChecks(page,fixture) {
  const badge=page.locator('[data-profile-confirmation]').first(),row=page.locator('[data-resume="resume"]');
  const role=row.locator('[data-detail-role]'),years=row.locator('[data-detail-years]'),picker=row.locator('.level-picker');
  const city=page.locator('[name="identity.city"]'),last=()=>fixture.writes.at(-1);
  const written=async count=>{
    for(const end=Date.now()+10000;fixture.writes.length<count;await page.waitForTimeout(20))assert.ok(Date.now()<end,'The details were not saved.');
  };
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

// Save the profile and wait until the page says so. The message of an earlier save must not count for this one.
async function saveProfile(page) {
  await page.evaluate(()=>{document.querySelector('#toast').textContent='';});
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
}

// The button opens the native picker; the named file is chosen there.
async function chooseFile(page,button,name,text=name) {
  const chooser=page.waitForEvent('filechooser');
  await button.click();
  await (await chooser).setFiles({name,buffer:Buffer.from(text)});
}

// The page's own next look at the workspace, without waiting for its timer.
const refresh=page=>page.evaluate(()=>import('/ui.js').then(module=>module.refresh()));

// Runs in the page before its scripts: an import here is finished at once, so its first look need not wait 0.7 seconds.
function quickImport() {
  const later=window.setTimeout;
  window.setTimeout=(run,wait,...rest)=>later(run,wait===700?20:wait,...rest);
}

// Every suite exercises the shipped page through an isolated Chrome profile and local routes.
function browserTest(name,{fixture,route=routeRequest,viewport},checks) {
  test(name,async()=>{
    const browser=await chromium.launch(),errors=[];
    try {
      const page=await browser.newPage({viewport});
      page.on('pageerror',error=>errors.push(error.message));
      await page.route('**/*',request=>route(request,fixture));
      await page.addInitScript(quickImport);
      await checks(page);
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

// A job that needs input shows that status on the board and its reason in the job window.
async function needsInputChecks(page, fixture) {
  fixture.data = workspace();
  const issue='Your profile changed after this form was filled. Check its answers.';
  Object.assign(fixture.data.jobs[0],{status:'needs_review',exceptions:[issue]});
  await page.goto(origin + '/#applications');
  await page.reload();
  await page.locator('[data-filter="needs_review"]').click();
  assert.equal(await page.locator('[data-job-status="job"] option:checked').textContent(),'Needs input');
  await page.click('[data-detail="job"]');
  assert.equal(await page.locator('#modal [data-job-status="job"] option:checked').textContent(),'Needs input');
  assert.ok((await page.locator('#modal').textContent()).includes(issue));
}

module.exports={workspace,routeRequest,origin,browserTest,screenshot,saveProfile,chooseFile,refresh};
if(require.main===module){
  const fixture={data:workspace(),writes:[],failDelete:false};
  browserTest('Documents, attachments, resume uploads and responsive layouts',
    {fixture,viewport:{width:1440,height:950}},async page=>{
      await deletionChecks(page,fixture);
      await layoutChecks(page,fixture);
      await readOnlyDocumentChecks(page,fixture);
      await coverLetterChecks(page,fixture);
      await resumeUploadChecks(page,fixture);
      await needsInputChecks(page,fixture);
    });
}
