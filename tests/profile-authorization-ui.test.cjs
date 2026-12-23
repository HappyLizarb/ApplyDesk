const assert=require('node:assert/strict');
const {workspace,routeRequest,origin,browserTest,screenshot}=require('./documents-ui.test.cjs');

// Self-reported status is tested only with fictional profiles and intercepted local saves.
async function route(route,fixture) {
  if(route.request().method()==='POST'&&new URL(route.request().url()).pathname==='/api/profile'){
    const data=route.request().postDataJSON();fixture.writes.push(data);
    fixture.data.profile={...data,revision:fixture.data.profile.revision+1};
    return route.fulfill({json:fixture.data.profile});
  }
  return routeRequest(route,fixture);
}

// Adding entries stays keyboard accessible and below existing rows in every repeated section.
async function addChecks(page) {
  const controls=page.locator('#profile-form [data-add]');
  assert.deepEqual(await controls.allTextContents(),['Add website','Add education','Add experience','Add work authorization','Add language','Add company','Add referral']);
  assert.equal(await page.locator('#profile-form .panel-heading [data-add]').count(),0);
  assert.ok(await controls.evaluateAll(buttons=>buttons.every(button=>
    [...button.parentElement.querySelectorAll('[data-row]')].every(row=>row.compareDocumentPosition(button)&Node.DOCUMENT_POSITION_FOLLOWING))));
  await page.locator('[data-add="authorizations"]').click();
  await page.locator('[name="authorizations.1.country"]').selectOption('CA');
  await page.locator('[name="authorizations.1.sponsorship_required"]').selectOption('no');
  assert.equal(await page.locator('#modal').isVisible(),false);
  assert.equal(await page.locator('[data-row="authorizations"]').nth(1).locator('[data-us-status]').isVisible(),false);
}

// Confirmation tags only claim saved, explicitly reviewed profile facts.
async function confirmationChecks(page) {
  await page.locator('[name=confirmed]').check();
  assert.deepEqual(await page.locator('[data-profile-confirmation]').allTextContents(),Array(6).fill('Draft'));
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelectorAll('[data-profile-confirmation].ready').length===6);
  await page.reload();
  assert.deepEqual(await page.locator('[data-profile-confirmation]').allTextContents(),Array(6).fill('Confirmed'));
}

// Cancellation preserves other edits, and choosing a status changes only the unsaved draft.
async function statusChecks(page,fixture) {
  await page.locator('[name="identity.legal_name"]').fill('Unsaved Example');
  await page.locator('[name="authorizations.0.sponsorship_required"]').selectOption('no');
  const dialog=page.locator('#modal');await dialog.waitFor({state:'visible'});
  assert.deepEqual(await dialog.locator('option').evaluateAll(nodes=>nodes.map(node=>node.value)),
    ['','us_citizen','us_national','permanent_resident','f1_opt','f1_stem_opt','f1_cpt','other_work_authorized','other_unsure']);
  await page.locator('[data-cancel-status]').click();
  assert.equal(await page.locator('[name="authorizations.0.immigration_status"]').inputValue(),'');
  assert.equal(await page.locator('[name="identity.legal_name"]').inputValue(),'Unsaved Example');
  await page.locator('[data-row="authorizations"]').first().locator('[data-us-status]').click();
  await page.locator('#us-immigration-status').selectOption('f1_opt');
  await page.locator('#us-work-restrictions').fill('Work related to my field of study.');
  await page.locator('[data-use-status]').click();
  assert.equal(fixture.writes.length,1);
  assert.equal(await page.locator('[name="confirmed"]').isChecked(),false);
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  assert.equal(fixture.data.profile.authorizations[0].status,'unknown');
  assert.equal(fixture.data.profile.authorizations[0].immigration_status,'f1_opt');
  await page.reload();
  assert.equal(await dialog.isVisible(),false);
  await page.locator('[data-row="authorizations"]').first().locator('[data-us-status]').click();
  assert.equal(await page.locator('#us-work-restrictions').inputValue(),'Work related to my field of study.');
  await page.locator('#us-immigration-status').selectOption('other_work_authorized');
  await page.locator('#us-work-restrictions').fill('Example user-provided details');
  await page.locator('[data-use-status]').click();
}

// A citizen or national gets a second window, where a No answer and active clearances exclude each other.
async function clearanceChecks(page,fixture) {
  const row=page.locator('[data-row="authorizations"]').first(),dialog=page.locator('#modal');
  const button=row.locator('[data-clearances]'),box=name=>dialog.getByRole('checkbox',{name,exact:true});
  assert.equal(await button.isVisible(),false);
  await row.locator('[data-us-status]').click();
  await page.locator('#us-immigration-status').selectOption('us_citizen');
  await page.locator('[data-use-status]').click();
  await page.locator('[data-use-clearances]').waitFor({state:'visible'});
  await box('Previously held - now inactive').check();await box('No - eligible and willing to get one').check();
  await box('Secret').check();await box('DOE Q').check();
  assert.equal(await box('No - eligible and willing to get one').isChecked(),false);
  assert.equal(await box('Previously held - now inactive').isChecked(),true);
  await screenshot(page,'clearances.png');
  await box('Previously held - now inactive').uncheck();
  await page.locator('[data-use-clearances]').click();
  assert.equal(await button.textContent(),'Secret, DOE Q');
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  assert.deepEqual(fixture.data.profile.authorizations[0].clearances,['Secret','DOE Q']);
  await page.reload();
  await button.click();
  assert.equal(await box('Secret').isChecked(),true);
  await box('No - not seeking one').check();
  assert.equal(await dialog.locator('input:checked').count(),1);
  await page.locator('[data-cancel-clearances]').click();
  assert.equal(await button.textContent(),'Secret, DOE Q');
  await row.locator('[data-us-status]').click();
  await page.locator('#us-immigration-status').selectOption('permanent_resident');
  await page.locator('[data-use-status]').click();
  assert.equal(await dialog.isVisible(),false);
  assert.equal(await button.isVisible(),false);
  assert.equal(await page.locator('[name="authorizations.0.clearances"]').inputValue(),'');
}

// Inactive US details cannot linger after a country or sponsorship change.
async function clearingChecks(page) {
  await page.locator('[name="authorizations.0.country"]').selectOption('GB');
  assert.equal(await page.locator('[name="authorizations.0.immigration_status"]').inputValue(),'');
  assert.equal(await page.locator('[name="authorizations.0.restrictions"]').inputValue(),'');
  await page.locator('[name="authorizations.0.country"]').selectOption('US');
  await page.locator('#modal').waitFor({state:'visible'});
  assert.equal(await page.locator('#us-immigration-status').inputValue(),'');
  await page.locator('#us-immigration-status').selectOption('us_citizen');
  await page.locator('[data-use-status]').click();
  await page.locator('[data-cancel-clearances]').click();
  await page.locator('[name="authorizations.0.sponsorship_required"]').selectOption('yes');
  assert.equal(await page.locator('[name="authorizations.0.immigration_status"]').inputValue(),'');
  assert.equal(await page.locator('[data-row="authorizations"]').first().locator('[data-us-status]').isVisible(),false);
}

// Both themes and narrow viewports keep the status dialog inside the visible page.
async function visualChecks(page) {
  for(const width of [1440,390])for(const theme of ['light','dark']){
    await page.setViewportSize({width,height:900});await page.emulateMedia({colorScheme:theme});
    await page.locator('[name="authorizations.0.sponsorship_required"]').selectOption('no');
    if(!await page.locator('#modal').isVisible())await page.locator('[data-row="authorizations"]').first().locator('[data-us-status]').click();
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    const box=await page.locator('#modal').boundingBox();assert.ok(box.x>=0&&box.x+box.width<=width);
    await screenshot(page,`authorization-${width}-${theme}.png`);
    await page.locator('[data-cancel-status]').click();
  }
}

// A single No resolves both answers, while veterans and legacy profiles retain separate disclosure choices.
async function veteranChecks(page,fixture) {
  const service=page.locator('[name=veteran_service]');
  const protectedStatus=page.locator('[name=veteran]');
  await service.selectOption('yes');
  await protectedStatus.selectOption('yes');
  await service.selectOption('no');
  assert.equal(await protectedStatus.isVisible(),false);
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  assert.equal(fixture.data.profile.preferences.veteran_service,'no');
  assert.equal(fixture.data.profile.preferences.veteran,'no');
  await page.reload();
  assert.equal(await protectedStatus.isVisible(),false);
  await service.selectOption('yes');
  assert.equal(await protectedStatus.inputValue(),'unknown');
  await protectedStatus.selectOption('decline');
  await service.selectOption('no');
  await service.selectOption('unknown');
  assert.equal(await protectedStatus.inputValue(),'decline');
}

// Ethnicity opens only for a chosen race, lists that race's origins and is saved beside it.
async function raceChecks(page,fixture) {
  const race=page.locator('[name=race]'),ethnicity=page.locator('[name=ethnicity]');
  const listed=async name=>(await ethnicity.locator('option').allTextContents()).includes(name);
  assert.equal(await race.inputValue(),'');
  assert.equal(await ethnicity.isDisabled(),true);
  await race.selectOption('Asian');
  assert.equal(await ethnicity.isEnabled(),true);
  assert.ok(await listed('Chinese'));assert.equal(await listed('Irish'),false);
  await ethnicity.selectOption('Chinese');
  await race.selectOption('White');
  assert.equal(await ethnicity.inputValue(),'');
  assert.ok(await listed('Irish'));assert.equal(await listed('Chinese'),false);
  await ethnicity.selectOption('Mexican');
  await race.selectOption('Two or more races');
  assert.equal(await ethnicity.inputValue(),'Mexican');
  await race.selectOption('decline');
  assert.equal(await ethnicity.isDisabled(),true);
  assert.equal(await ethnicity.inputValue(),'');
  await race.selectOption('Asian');await ethnicity.selectOption('Chinese');
  for(const width of [1440,390])for(const theme of ['light','dark']){
    await page.setViewportSize({width,height:900});await page.emulateMedia({colorScheme:theme});
    const boxes=[await race.boundingBox(),await ethnicity.boundingBox()];
    assert.ok(Math.abs(boxes[0].y-boxes[1].y)<1&&boxes[0].x+boxes[0].width<=boxes[1].x&&boxes[1].x+boxes[1].width<=width);
    await race.scrollIntoViewIfNeeded();await screenshot(page,`race-${width}-${theme}.png`);
  }
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  assert.equal(fixture.data.profile.preferences.race,'Asian');
  assert.equal(fixture.data.profile.preferences.ethnicity,'Chinese');
  fixture.data.profile.preferences.ethnicity='Custom <origin>';
  await page.reload();
  assert.equal(await ethnicity.inputValue(),'Custom <origin>');
}

// Browser state stays isolated from the installed application and all provider accounts.
const fixture={data:workspace(),writes:[]};
fixture.data.profile.revision=1;
fixture.data.profile.authorizations=[{country:'US',sponsorship_required:'yes',status:'unknown',immigration_status:'',restrictions:''}];
browserTest('Authorization disclosures, profile changes, saving and responsive dialog',
  {fixture,route,viewport:{width:1440,height:900}},async page=>{
    await page.goto(origin+'/#profile');
    assert.deepEqual(await page.locator('[data-profile-confirmation]').allTextContents(),Array(6).fill('Confirmed'));
    await addChecks(page);
    assert.deepEqual(await page.locator('[data-profile-confirmation]').allTextContents(),Array(6).fill('Draft'));
    await confirmationChecks(page);await statusChecks(page,fixture);await clearanceChecks(page,fixture);
    await clearingChecks(page);await visualChecks(page);await veteranChecks(page,fixture);
    await raceChecks(page,fixture);
  });
