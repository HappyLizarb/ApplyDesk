const assert=require('node:assert/strict');
const {workspace,routeRequest,origin,browserTest,screenshot}=require('./documents-ui.test.cjs');

// Two independent records at one institution and a transcript with no known owner.
function educationFixture(){
  const data=workspace();
  data.profile.revision=3;
  data.profile.education=[
    {school_id:'undergrad',institution:'Example University',degree:'Bachelor of Science',field:'Environmental Engineering',
      start:'2016-08-20',end:'2020-05',coursework:'Water chemistry, transport processes and fluid mechanics',gpa:'3.8',gpa_scale:'4.0'},
    {school_id:'graduate',institution:'Example University',degree:'PhD',field:'Physics',start:'2021',end:'2026'},
  ];
  data.uploads=[{id:'earlier',kind:'transcript',filename:'Earlier transcript.pdf',source_path:'earlier/original.pdf'},
    {id:'old',kind:'transcript',filename:'Other format.docx',source_path:'old/original.docx',pdf_path:'old/preview/original.pdf'}];
  data.profile.transcript_id='earlier';
  return {data,writes:[]};
}

// File imports only update saved schools. A new school's file is linked when the form is saved.
async function route(request,fixture){
  const req=request.request(),url=new URL(req.url());
  if(req.method()!=='POST')return routeRequest(request,fixture);
  const payload=req.postDataJSON(),profile=fixture.data.profile;
  if(url.pathname==='/api/profile'){
    fixture.data.profile={...payload,revision:profile.revision+1,transcript_id:null};
    return request.fulfill({json:fixture.data.profile});
  }
  if(url.pathname!=='/api/import')return routeRequest(request,fixture);
  const id='file-'+fixture.data.uploads.length;
  const record={id,filename:payload.filename,kind:payload.kind,source_path:id+'/original.pdf'};
  fixture.data.uploads.push(record);
  if(payload.school_id){
    for(const row of profile.education)if(row.school_id===payload.school_id)row.transcript_id=id;
    profile.revision++;
  }
  fixture.data.tasks=[{id:'import',status:'done',result:record}];
  return request.fulfill({json:{task:'import'}});
}

// The visible button invokes the native picker, and the selected file becomes a previewable row.
async function pickTranscript(page,school,name){
  const chooser=page.waitForEvent('filechooser');
  await school.locator('[data-pick-transcript]').click();
  await (await chooser).setFiles({name,mimeType:'application/pdf',buffer:Buffer.from('fixture')});
  await school.getByText(name,{exact:true}).waitFor();
  assert.equal(await school.locator('input[type=file]').isVisible(),false);
}

// A successful save survives a full page reload.
async function saveAndReload(page){
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  await page.reload();
  await page.locator('[data-school]').first().waitFor();
}

// Same-name schools stay separate. Adding a major never creates another school or another upload.
async function degreeChecks(page,fixture){
  await page.goto(origin+'/#profile');
  const schools=page.locator('[data-school]'),first=schools.first();
  await first.waitFor();
  assert.equal(await schools.count(),2);
  assert.equal(await first.locator('input[type=file]').getAttribute('accept'),'.pdf');
  assert.equal(await first.locator('option[value="old"]').count(),0);
  await first.locator('select[aria-label="Use a saved transcript"]').selectOption('earlier');
  await first.getByRole('button',{name:'Add degree',exact:true}).click();
  assert.equal(await schools.count(),2);
  assert.equal(await first.locator('[data-row=education]').count(),2);
  assert.equal(await first.locator('[data-files=transcript]').count(),1);
  assert.equal(await page.locator('[name="education.1.degree"]').evaluate(el=>el===document.activeElement),true);
  await first.getByLabel('Degree',{exact:true}).last().fill('Bachelor of Arts');
  await first.getByLabel('Major / field of study').last().fill('Economics');
  await first.getByLabel('GPA (optional)',{exact:true}).last().fill('3.9');
  await first.getByLabel('Relevant coursework').last().fill('Public finance');
  await saveAndReload(page);
  const [one,two,three]=fixture.data.profile.education;
  assert.deepEqual([one.school_id,two.school_id,three.school_id],['undergrad','undergrad','graduate']);
  assert.deepEqual([one.transcript_id,two.transcript_id,three.transcript_id],['earlier','earlier','']);
  assert.deepEqual([one.gpa,two.gpa,two.coursework,one.start],['3.8','3.9','Public finance','2016-08-20']);
  await first.locator('[data-document]').click();
  await page.getByRole('link',{name:'Download original'}).waitFor();
  await page.locator('#modal .close').click();
}

// Compare the two transcript rows and the buttons in compact and wide layouts.
async function layoutChecks(page){
  const panel=page.locator('section.panel').filter({has:page.getByRole('heading',{name:'Education',exact:true})});
  for(const width of [1440,390])for(const theme of ['dark','light']){
    await page.setViewportSize({width,height:950});await page.emulateMedia({colorScheme:theme});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    const actions=panel.locator('.file-head').first().getByRole('button');
    assert.equal((await actions.first().boundingBox()).y,(await actions.last().boundingBox()).y);
    await page.setViewportSize({width,height:2100});
    await panel.scrollIntoViewIfNeeded();
    await screenshot(panel,`education-${width}-${theme}.png`);
  }
}

// Draft fields and each independent attachment survive adding, editing and removing entries.
async function transcriptChecks(page,fixture){
  const schools=page.locator('[data-school]'),first=schools.first(),second=schools.nth(1);
  await second.locator('[name$=".field"]').fill('Applied Physics');
  await pickTranscript(page,second,'Graduate.pdf');
  assert.equal(await second.locator('[name$=".field"]').inputValue(),'Applied Physics');
  assert.equal(await first.locator('.file-head strong').textContent(),'Earlier transcript.pdf');
  await layoutChecks(page);
  await first.locator('[data-remove=education]').first().click();
  assert.equal(await first.locator('[name$=".field"]').inputValue(),'Economics');
  await page.getByRole('button',{name:'Add education',exact:true}).click();
  const third=schools.nth(2);
  await third.getByLabel('School name').fill('Example University');
  await third.getByLabel('Degree',{exact:true}).fill('Certificate');
  await pickTranscript(page,third,'Certificate.pdf');
  await saveAndReload(page);
  assert.equal(await schools.count(),3);
  assert.equal(new Set(fixture.data.profile.education.map(row=>row.school_id)).size,3);
  await second.locator('[data-delete-document]').click();
  await page.click('#delete-document-confirm');
  await page.waitForSelector('#modal',{state:'hidden'});
  assert.equal(await second.locator('[data-document]').count(),0);
  assert.equal(await third.locator('.file-head strong').textContent(),'Certificate.pdf');
  await second.locator('[data-remove-school]').click();
  await saveAndReload(page);
  assert.deepEqual(await page.locator('[data-school] .file-head strong').allTextContents(),['Earlier transcript.pdf','Certificate.pdf']);
}

// A previously attached file still opens its cached PDF, never another format renamed as a PDF.
async function savedCopyChecks(page,fixture){
  fixture.data.profile.education[0].transcript_id='old';
  await page.reload();
  await page.locator('[data-document="old"]').click();
  const link=page.getByRole('link',{name:'Download PDF',exact:true});
  assert.equal(await link.getAttribute('download'),'Other format.pdf');
  assert.equal(await link.getAttribute('href'),'/asset/old/preview/original.pdf');
  assert.equal(await page.locator('#modal [download]').count(),1);
}

const fixture=educationFixture();
browserTest('Independent education entries, degree subentries and scoped transcripts',
  {fixture,route,viewport:{width:1440,height:950}},async page=>{
    page.setDefaultTimeout(5000);
    await degreeChecks(page,fixture);
    await transcriptChecks(page,fixture);
    await savedCopyChecks(page,fixture);
  });
