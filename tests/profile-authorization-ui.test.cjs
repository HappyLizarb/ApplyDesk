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

// Each of the five sections carries one chip; optional disclosures are part of Personal details and have none of their own.
const chips=text=>Array(5).fill(text);

// Confirmation tags only claim saved, explicitly reviewed profile facts.
async function confirmationChecks(page) {
  await page.locator('[name=confirmed]').check();
  assert.deepEqual(await page.locator('[data-profile-confirmation]').allTextContents(),chips('Draft'));
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelectorAll('[data-profile-confirmation].ready').length===5);
  await page.reload();
  assert.deepEqual(await page.locator('[data-profile-confirmation]').allTextContents(),chips('Confirmed'));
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
  const choice=page.locator('#us-immigration-status'),notes=page.locator('#us-work-restrictions');
  for(const value of ['','permanent_resident','f1_cpt','f1_stem_opt','f1_opt']){
    await choice.selectOption(value);
    assert.equal(await notes.isVisible(),false);
    assert.equal(await dialog.locator('[data-clearances]').isVisible(),false);
  }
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
  assert.equal(await notes.isVisible(),false);
  await choice.selectOption('other_unsure');
  assert.equal(await notes.isVisible(),true);
  await notes.fill('Example user-provided details');
  await choice.selectOption('other_work_authorized');
  assert.equal(await notes.isVisible(),true);
  assert.equal(await notes.inputValue(),'Example user-provided details');
  await page.locator('[data-use-status]').click();
}

// The popup is a child of the status dialog. Cancel in either dialog preserves the outer draft.
async function clearanceChecks(page,fixture) {
  const row=page.locator('[data-row="authorizations"]').first(),dialog=page.locator('#modal');
  const button=dialog.locator('[data-clearances]'),box=name=>dialog.getByRole('checkbox',{name,exact:true});
  assert.equal(await row.locator('[data-clearances]').count(),0);
  await row.locator('[data-us-status]').click();
  await page.locator('#us-immigration-status').selectOption('us_citizen');
  await page.locator('[data-use-clearances]').waitFor({state:'visible'});
  assert.equal(await dialog.locator('dialog[open]').count(),1);
  await box('Previously held - now inactive').check();await box('No - eligible and willing to get one').check();
  await box('Secret').check();await box('DOE Q').check();
  assert.equal(await box('No - eligible and willing to get one').isChecked(),false);
  assert.equal(await box('Previously held - now inactive').isChecked(),true);
  await screenshot(page,'clearances.png');
  await box('Previously held - now inactive').uncheck();
  await page.locator('[data-use-clearances]').click();
  assert.equal(await button.textContent(),'Secret, DOE Q');
  assert.equal(await row.locator('[name$=".clearances"]').inputValue(),'');
  assert.equal(await page.locator('#us-work-restrictions').isVisible(),false);
  await screenshot(dialog,'status-with-clearances.png');
  await page.locator('[data-use-status]').click();
  assert.equal(await row.locator('[name$=".restrictions"]').inputValue(),'');
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  assert.deepEqual(fixture.data.profile.authorizations[0].clearances,['Secret','DOE Q']);
  await page.reload();
  await row.locator('[data-us-status]').click();
  await button.click();
  assert.equal(await box('Secret').isChecked(),true);
  await box('No - not seeking one').check();
  assert.equal(await dialog.locator('input:checked').count(),1);
  await page.locator('[data-cancel-clearances]').click();
  assert.equal(await button.textContent(),'Secret, DOE Q');
}

// US national gets the same prompt. Neither child edits nor a cancelled new status change the outer row.
async function nationalChecks(page){
  const row=page.locator('[data-row="authorizations"]').first(),dialog=page.locator('#modal');
  await page.locator('#us-immigration-status').selectOption('us_national');
  await dialog.locator('dialog[open]').waitFor();
  await page.keyboard.press('Escape');
  await dialog.locator('dialog').waitFor({state:'detached'});
  assert.equal(await dialog.isVisible(),true);
  await dialog.locator('[data-clearances]').click();
  await dialog.getByRole('checkbox',{name:'No - not seeking one'}).check();
  await page.locator('[data-use-clearances]').click();
  await page.locator('[data-cancel-status]').click();
  assert.equal(await row.locator('[name$=".immigration_status"]').inputValue(),'us_citizen');
  assert.equal(await row.locator('[name$=".clearances"]').inputValue(),'Secret,DOE Q');
  await row.locator('[data-us-status]').click();
  await page.locator('#us-immigration-status').selectOption('permanent_resident');
  assert.equal(await dialog.locator('[data-clearances]').isVisible(),false);
  await page.locator('[data-use-status]').click();
  assert.equal(await dialog.isVisible(),false);
  assert.equal(await row.locator('[name$=".clearances"]').inputValue(),'');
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
  await page.locator('[data-cancel-clearances]').click();
  await page.locator('[data-use-status]').click();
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
    await page.locator('#us-immigration-status').selectOption('us_national');
    const nested=await page.locator('#modal dialog[open]').boundingBox();
    assert.ok(nested.x>=0&&nested.x+nested.width<=width&&nested.y+nested.height<=900);
    await page.locator('[data-cancel-clearances]').click();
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
  for(const width of [1440,390]){
    await page.setViewportSize({width,height:900});
    const first=await service.boundingBox(),second=await protectedStatus.boundingBox();
    assert.ok(Math.abs(first.y-second.y)<1&&Math.abs(first.width-second.width)<1);
    assert.ok(first.x+first.width<second.x&&second.x+second.width<=width);
    if(width===1440){
      const box=name=>page.locator(`[name=${name}]`).boundingBox(),bottom=item=>item.y+item.height;
      const inRow=items=>items.every((item,index)=>Math.abs(bottom(item)-bottom(items[0]))<1&&(!index||item.x>items[index-1].x))&&items.at(-1).x+items.at(-1).width<=width;
      // Optional information is one row: age, the license, the salary with its currency, and relocation.
      const information=[await box('age_18_or_older'),await box('drivers_license'),await box('minimum_salary_currency'),await box('minimum_salary'),await box('willing_to_relocate')];
      assert.ok(inRow(information));
      // The disclosures start with disability, then Hispanic / Latino before race and ethnicity, gender and pronouns.
      const top=[await box('disability'),await box('hispanic'),await box('race'),await box('ethnicity'),await box('gender'),await box('pronouns')];
      assert.ok(inRow(top)&&top[0].y>information[0].y&&Math.abs(top[0].x-information[0].x)<1);
      // Disciplinary action and the veteran questions, each with its follow-up, are the last row.
      const action=await box('disciplinary_action');
      assert.ok(action.y>top[0].y&&Math.abs(action.y-first.y)<1&&Math.abs(action.x-top[0].x)<1&&action.x+action.width<first.x);
    }
    await screenshot(page.locator('.veteran-fields:not(.discipline-fields)').locator('..'),`veteran-${width}.png`);
  }
  // The state of a license is asked only for a Yes while the address is in the US.
  const license=page.locator('[name=drivers_license]'),state=page.locator('[name=drivers_license_state]'),country=page.locator('[name="identity.country"]');
  await country.selectOption('CA');
  await license.selectOption('yes');
  assert.equal(await state.isVisible(),false);
  await country.selectOption('US');
  assert.equal(await state.isVisible(),true);
  await state.selectOption('California');
  await country.selectOption('CA');
  assert.deepEqual([await state.isVisible(),await state.inputValue()],[false,'']);
  await country.selectOption('US');
  await state.selectOption('California');
  await page.locator('[name=willing_to_relocate]').selectOption('yes');
  assert.equal(await page.getByText(/needing relocation assistance/i).count(),0);
  // A Yes to disciplinary action opens its follow-up beside it; any other answer closes it and drops the choice.
  const action=page.locator('[name=disciplinary_action]'),kind=page.locator('[name=disciplinary_kind]');
  assert.equal(await kind.isVisible(),false);
  await action.selectOption('yes');
  assert.equal(await kind.isVisible(),true);
  await kind.selectOption('workplace');
  await action.selectOption('no');
  assert.deepEqual([await kind.isVisible(),await kind.inputValue()],[false,'']);
  await service.selectOption('no');
  assert.equal(await protectedStatus.isVisible(),false);
  assert.equal((await service.boundingBox()).width,(await page.locator('.veteran-fields:not(.discipline-fields)').boundingBox()).width);
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  assert.equal(fixture.data.profile.preferences.veteran_service,'no');
  const saved=fixture.data.profile.preferences;
  assert.deepEqual([saved.drivers_license,saved.drivers_license_state,saved.willing_to_relocate],['yes','California','yes']);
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

// Pronouns are optional plain text, including punctuation that must survive HTML rendering.
async function pronounChecks(page) {
  const input=page.getByRole('textbox',{name:'Pronouns',exact:true});
  const value='xe/xem & "they" <any>';
  assert.equal(await input.getAttribute('list'),null);
  await input.fill(value);
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  await page.reload();
  assert.equal(await input.inputValue(),value);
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

// The agent can record one answer that this form shows. It appears here and is not undone by the next save.
async function agentAnswerChecks(page,fixture) {
  const service=page.locator('[name=veteran_service]'),protectedStatus=page.locator('[name=veteran]'),skills=page.locator('[name="skills"]');
  const record=async answer=>{
    const {profile}=fixture.data;
    fixture.data.profile={...profile,revision:profile.revision+1,preferences:{...profile.preferences,veteran_service:answer}};
    await page.evaluate(()=>import('/ui.js').then(module=>module.refresh()));
  };
  await record('unknown');await page.reload();
  await skills.fill('Unsaved skill');
  await record('no');
  assert.equal(await service.inputValue(),'no');
  assert.equal(await protectedStatus.isVisible(),false);
  await page.locator('#profile-form [type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Changes saved'));
  assert.equal(fixture.data.profile.preferences.veteran_service,'no');
  assert.deepEqual(fixture.data.profile.skills,['Unsaved skill']);
  // An answer the user is changing at that moment is theirs.
  await service.selectOption('decline');
  await record('yes');
  assert.equal(await service.inputValue(),'decline');
}

// Browser state stays isolated from the installed application and all provider accounts.
const fixture={data:workspace(),writes:[]};
fixture.data.profile.revision=1;
fixture.data.profile.authorizations=[{country:'US',sponsorship_required:'yes',status:'unknown',immigration_status:'',restrictions:''}];
browserTest('Authorization disclosures, profile changes, saving and responsive dialog',
  {fixture,route,viewport:{width:1440,height:900}},async page=>{
    await page.goto(origin+'/#profile');
    assert.deepEqual(await page.locator('[data-profile-confirmation]').allTextContents(),chips('Confirmed'));
    await addChecks(page);
    assert.deepEqual(await page.locator('[data-profile-confirmation]').allTextContents(),chips('Draft'));
    await confirmationChecks(page);await statusChecks(page,fixture);await clearanceChecks(page,fixture);await nationalChecks(page);
    await clearingChecks(page);await visualChecks(page);await veteranChecks(page,fixture);
    await raceChecks(page,fixture);await pronounChecks(page);await agentAnswerChecks(page,fixture);
  });
