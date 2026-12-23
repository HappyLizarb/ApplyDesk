const assert=require('node:assert/strict');
const {workspace,routeRequest,origin,browserTest,screenshot}=require('./documents-ui.test.cjs');

// Only synthetic accounts and passwords exist here; both account routes are intercepted.
async function route(route,fixture) {
  const url=new URL(route.request().url());
  if(!url.pathname.startsWith('/api/account/'))return routeRequest(route,fixture);
  const data=route.request().postDataJSON(),row=fixture.data.employer_accounts.find(item=>item.id===data.id);
  fixture.writes.push({path:url.pathname,data});
  if(url.pathname==='/api/account/password')return route.fulfill({json:{password:fixture.password}});
  row.account=data.account;if(data.password){row.has_password=true;fixture.password=data.password;}
  return route.fulfill({json:{saved:true}});
}

async function accountChecks(page,fixture) {
  await page.goto(origin+'/#accounts');
  const rows=page.locator('[data-account]');
  assert.equal(await rows.count(),2);
  assert.equal(await page.getByRole('heading',{name:'Example & <Co>'}).count(),1);
  assert.equal(await rows.nth(1).getByText('No password saved').count(),1);
  await page.waitForFunction(()=>document.querySelector('[data-password]').textContent==='synthetic-<one>');
  await page.getByRole('button',{name:'Edit Example & <Co> account'}).click();
  await page.waitForFunction(()=>document.querySelector('#modal [name=password]').value==='synthetic-<one>');
  await page.locator('#modal .close').click();
  await page.getByRole('button',{name:'Edit Second account'}).click();
  await page.locator('#modal [name=password]').fill('synthetic-two');
  await page.locator('#modal .primary').click();
  await page.locator('#modal').waitFor({state:'hidden'});
  assert.deepEqual(fixture.writes.findLast(write=>write.path==='/api/account/save').data,{id:'two',account:'b@example.test',password:'synthetic-two'});
  assert.equal(await page.getByText('No password saved').count(),0);
}

// The sign-in website comes first in a job's account form.
async function dialogChecks(page) {
  await page.goto(origin+'/#applications');
  await page.getByText('Add account',{exact:true}).first().click();
  const dialog=page.locator('#modal');
  assert.deepEqual(await dialog.locator('input').evaluateAll(inputs=>inputs.map(input=>input.name)),['origin','account','password']);
  await screenshot(page,'account-dialog.png');
  await dialog.locator('.close').click();
  // The job window opens on the listing.
  await page.locator('[data-detail]').first().click();
  assert.equal(await dialog.locator('h3').first().textContent(),'Responsibilities');
  await screenshot(page,'job-window.png');
  await dialog.locator('.close').click();
}

// The choice survives a reload, and the page uses the freed space without covering its heading.
async function sidebarChecks(page) {
  const toggle=page.locator('#toggle-sidebar'),sidebar=page.locator('#sidebar');
  for(const width of [1440,900,390])for(const view of ['accounts','applications']){
    await page.setViewportSize({width,height:800});await page.goto(origin+'/#'+view);
    await page.emulateMedia({colorScheme:view==='accounts'?'dark':'light'});
    await screenshot(page,`sidebar-shown-${view}-${width}.png`);
    await page.getByRole('button',{name:'Hide sidebar'}).click();
    assert.equal(await sidebar.isVisible(),false);
    await page.reload();
    await page.locator('.page-head').waitFor();
    assert.equal(await sidebar.isVisible(),false);
    const button=await toggle.boundingBox(),main=await page.locator('main').boundingBox();
    const heading=await page.locator('.page-head').evaluate(node=>{
      const range=document.createRange();range.selectNodeContents(node);return range.getBoundingClientRect().x;});
    assert.ok(main.x===0&&Math.abs(main.width-width)<=16,`Page fills the window: ${view} ${width}`);
    assert.ok(heading>=button.x+button.width,`Heading clears the button: ${view} ${width}`);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await screenshot(page,`sidebar-hidden-${view}-${width}.png`);
    await page.getByRole('button',{name:'Show sidebar'}).click();
    assert.equal(await sidebar.isVisible(),true);
    const shown=await toggle.boundingBox(),nav=await page.locator('nav').boundingBox();
    assert.ok(shown.x+shown.width<=nav.x||shown.y+shown.height<=nav.y||shown.x>=nav.x,'Toggle stays in the sidebar');
  }
}

const fixture={data:workspace(),writes:[],password:'synthetic-<one>'};
fixture.data.employer_accounts=[
  {id:'one',company:'Example & <Co>',account:'a@example.test',origin:'https://careers.example.test',has_password:true},
  {id:'two',company:'Second',account:'b@example.test',origin:'https://jobs.second.test',has_password:false}];
browserTest('Employer accounts and the hidden sidebar',{fixture,route,viewport:{width:1440,height:800}},async page=>{
  await accountChecks(page,fixture);await dialogChecks(page);await sidebarChecks(page);
});
