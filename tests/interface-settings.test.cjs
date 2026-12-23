const assert=require('node:assert/strict');
const {workspace,routeRequest,origin,browserTest,screenshot}=require('./documents-ui.test.cjs');

// Only fictional files and explicit local mutations exist in this browser fixture.
function fixture() {
  const data=workspace();
  data.profile.websites=[{type:'LinkedIn',url:'https://linkedin.com/in/test'},{type:'Portfolio',url:'https://example.test'}];
  data.profile.identity={legal_name:'Example Person',given_name:'Example',family_name:'Person',email:'example@example.test'};
  data.profile.authorizations=[{country:'US',sponsorship_required:'no'}];
  data.profile.revision=4;
  data.profile.preferences.relative_companies=['Existing, Inc.','Former employer'];
  data.profile.education=[{institution:'Example University',degree:'Bachelor of Arts',field:'History and Geography',gpa:'',gpa_scale:'',start:'2013',end:'2017',coursework:'Cartography, Social History, Public Archives'}];
  data.profile.projects=[{name:'Existing project',details:'Previously saved fact'}];
  data.profile.transcript_id='transcript';
  data.uploads=['profile','transcript','old-resume'].map(id=>({id,kind:id==='old-resume'?'resume':id,filename:id+'.pdf',source_path:id+'/original.pdf',pdf_path:id+'/original.pdf'}));
  return {data,writes:[],failDelete:false};
}

// Month and year remain explicit, and optional GPA survives the real form's save and reload.
async function educationChecks(page,fixture) {
  await page.goto(origin+'/#profile');
  const row=page.locator('[data-row="education"]');
  assert.deepEqual(await row.locator('.entry-body > div').evaluateAll(nodes=>nodes.map(node=>node.className)),
    ['entry-title','entry-line entry-education-meta','entry-line entry-dates','entry-coursework']);
  assert.equal(await row.locator('[name="education.0.start.month"]').inputValue(),'');
  assert.equal(await row.locator('[name="education.0.gpa"]').getAttribute('required'),null);
  await row.locator('[name="education.0.gpa"]').fill('91');
  await page.locator('[name="test_scores.sat"]').fill('1540');
  await row.locator('[name="education.0.gpa_scale"]').fill('100');
  await row.locator('[name="education.0.start.month"]').selectOption('08');
  await row.locator('[name="education.0.start.day"]').fill('20');
  await row.locator('[name="education.0.end.month"]').selectOption('05');
  await page.getByLabel('Are you 18 or older?').selectOption('yes');
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  assert.deepEqual(fixture.data.profile.test_scores,{sat:'1540',act:'',gre:''});
  assert.equal(await page.locator('[name="test_scores.sat"]').inputValue(),'1540');
  assert.equal(fixture.data.profile.education[0].gpa,'91');
  assert.equal(fixture.data.profile.education[0].gpa_scale,'100');
  assert.equal(fixture.data.profile.education[0].start,'2013-08-20');
  assert.equal(fixture.data.profile.education[0].end,'2017-05');
  await page.reload();
  assert.equal(await page.locator('[name="test_scores.sat"]').inputValue(),'1540');
  assert.equal(await row.locator('[name="education.0.start.day"]').inputValue(),'20');
  assert.equal(await row.locator('[name="education.0.end.day"]').inputValue(),'');
  assert.equal(await page.getByLabel('Are you 18 or older?').inputValue(),'yes');
  assert.equal(await row.locator('[name="education.0.gpa"]').inputValue(),'91');
  assert.equal(await row.locator('[name="education.0.gpa_scale"]').inputValue(),'100');
  assert.equal(await row.locator('[name="education.0.end.month"]').inputValue(),'05');
  assert.equal(await row.locator('[name="education.0.end.year"]').inputValue(),'2017');
}

// Existing company names open as editable rows and an empty list survives a save and reload.
async function affiliationChecks(page,fixture) {
  const companies=page.getByRole('textbox',{name:'Company name',exact:true});
  const discipline=page.getByRole('combobox',{name:'Disciplinary action',exact:true});
  const add=page.getByRole('button',{name:'Add company',exact:true});
  const remove=page.getByRole('button',{name:/^Remove company entry /});
  const skills=page.locator('#profile-form > .panel').filter({has:page.getByRole('heading',{name:'Skills and preferences',exact:true})});
  assert.equal(await skills.getByRole('heading',{name:'Relatives’ company affiliations',exact:true}).count(),1);
  assert.equal(await companies.nth(0).inputValue(),'Existing, Inc.');
  assert.equal(await companies.nth(1).inputValue(),'Former employer');
  assert.equal(await discipline.inputValue(),'unknown');
  await add.click();
  await companies.last().fill('A & B');
  await remove.nth(1).click();
  await add.click();
  await companies.last().fill('A & B');
  await add.click();
  assert.deepEqual(await companies.evaluateAll(inputs=>inputs.map(input=>input.value)),['Existing, Inc.','A & B','A & B','']);
  for(const [names,choice] of [[['Existing, Inc.','A & B'],'yes'],[[],'no']]){
    if(!names.length)while(await remove.count())await remove.first().click();
    await discipline.selectOption(choice);
    await Promise.all([page.waitForResponse(response=>response.url().endsWith('/api/profile')),
      page.locator('#profile-form [type=submit]').click()]);
    await page.reload();
    assert.equal(await discipline.inputValue(),choice);
    assert.deepEqual(await companies.evaluateAll(inputs=>inputs.map(input=>input.value)),names);
    assert.deepEqual(fixture.data.profile.preferences.relative_companies,names);
  }
}

// Profile saves are simulated locally; every other request uses the shared fixture routes.
async function route(route,fixture) {
  const url=new URL(route.request().url());
  if(route.request().method()!=='POST'||url.pathname!=='/api/profile')return routeRequest(route,fixture);
  const data=route.request().postDataJSON();
  fixture.writes.push({path:url.pathname,data});
  fixture.data.profile={...data,revision:fixture.data.profile.revision+1,transcript_id:fixture.data.profile.transcript_id};
  return route.fulfill({json:fixture.data.profile});
}

// Profile sections that are not shown, such as projects, keep their saved values.
async function hiddenSectionChecks(page,fixture) {
  await page.goto(origin+'/#profile');
  await page.locator('[name="skills"]').fill('Cataloguing');
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  assert.deepEqual(fixture.data.profile.projects,[{name:'Existing project',details:'Previously saved fact'}]);
}

// GitHub is editable in the compact list, and transcripts stay deletable.
async function websiteAndUploadChecks(page,fixture) {
  await page.goto(origin+'/#profile');
  const personal=page.locator('#profile-form > .panel').filter({has:page.getByRole('heading',{name:'Personal details',exact:true})});
  assert.equal(await personal.locator('.website-list-row').count(),2);
  assert.deepEqual(await personal.locator('.profile-detail-list h3').allTextContents(),['Websites','Resumes']);
  const education=page.locator('#profile-form > .panel').filter({has:page.getByRole('heading',{name:'Education',exact:true})});
  assert.deepEqual(await education.locator('.profile-detail-list h3').allTextContents(),['Transcript · optional','SAT / ACT / GRE scores · optional']);
  await page.locator('[name="websites.1.type"]').selectOption('GitHub');
  await page.locator('[name="websites.1.url"]').fill('https://github.com/example');
  assert.equal(await page.locator('[name="websites.1.type"]').inputValue(),'GitHub');
  await page.click('[data-delete-document="transcript"]');await page.click('#delete-document-confirm');
  await page.waitForSelector('#modal',{state:'hidden'});
  assert.equal(fixture.data.profile.transcript_id,null);
  assert.equal(await page.locator('[data-delete-document="old-resume"]').count(),1);
}

// Real rendering checks both themes, narrow screens and the supplied compact layout direction.
async function layoutChecks(page) {
  for(const width of [1440,390])for(const theme of ['light','dark'])for(const view of ['profile']) {
    await page.setViewportSize({width,height:950});await page.emulateMedia({colorScheme:theme});
    await page.goto(origin+'/#'+view);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`${view}: ${width}, ${theme}`);
    assert.equal(await page.locator('#toast.danger:not([hidden])').count(),0,`${view} has an unexpected error`);
    await screenshot(page,`${view}-${width}-${theme}.png`,{fullPage:true});
  }
}

// The isolated Chrome profile is always closed, including when an assertion fails.
const data=fixture();
browserTest('Profile edits, document deletion and responsive themes',
  {fixture:data,route,viewport:{width:1440,height:950}},async page=>{
    await websiteAndUploadChecks(page,data);await hiddenSectionChecks(page,data);await educationChecks(page,data);await affiliationChecks(page,data);await layoutChecks(page);
  });
