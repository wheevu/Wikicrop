// Open the actual exported file with file://, not a mocked HTTP page.
// Default: fictional bundle made by production export_handoff.
// WIKICROP_HANDOFF_DIR: explicitly selected existing handoff for release checks.
const {test,expect}=require('@playwright/test');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
let directory,owned,snapshot;
test.beforeAll(()=>{
  if(process.env.WIKICROP_HANDOFF_DIR) {
    directory=path.resolve(process.env.WIKICROP_HANDOFF_DIR);
  } else {
    const json=execFileSync('python3',['-B','-m','unittest','discover','-s',path.resolve(__dirname,'../../tests/python'),'-p','test_rice_reader.py','-k','exported_file_fixture'],
      {env:{...process.env,RICE_READER_BROWSER_STDOUT:'1'},encoding:'utf8',maxBuffer:8*1024*1024});
    const files=JSON.parse(json);
    const parent=path.join(os.tmpdir(),'opencode');fs.mkdirSync(parent,{recursive:true});
    directory=fs.mkdtempSync(path.join(parent,'rice-reader-handoff-'));
    owned=directory;
    for(const name of ['WikiCrop-demo.html','Huong-dan.html'])fs.writeFileSync(path.join(directory,name),Buffer.from(files[name],'base64'),{mode:0o600});
  }
  const compiled=fs.readFileSync(path.join(directory,'WikiCrop-demo.html'),'utf8');
  snapshot=JSON.parse(compiled.match(/<script type="application\/json" id="demo-data">([\s\S]*?)<\/script>/)[1]);
});
test.afterAll(()=>{if(owned)fs.rmSync(owned,{recursive:true});});
test.beforeEach(async({context})=>{await context.setOffline(true);});

test('handoff contains only the intended files, four source pages and exact pending evidence',()=>{
  assert.deepEqual(fs.readdirSync(directory).sort(),['Huong-dan.html','WikiCrop-demo.html']);
  assert.deepEqual(snapshot.pages.map(p=>p.title).sort(),['Lúa','Lúa OM5451','Lúa OMCS2000','Lúa RVT'].sort());
  assert.equal(snapshot.review_status,'pending');
  const pages=new Map(snapshot.pages.map(p=>[p.page_id,p]));
  const hash=text=>createHash('sha256').update(text,'utf8').digest('hex');
  for(const page of snapshot.pages) assert.equal(hash(page.text),page.content_hash);
  for(const claim of snapshot.claims) {
    assert.equal(claim.review.status,'pending');
    for(const evidence of claim.evidence) {
      const page=pages.get(evidence.page_id);assert.ok(page);
      assert.equal(evidence.location_type,'source_span');
      assert.equal(evidence.revision_id,page.revision_id);
      assert.equal(evidence.content_hash,page.content_hash);
      const span=Array.from(page.text).slice(evidence.source_offset_start,evidence.source_offset_end).join('');
      assert.equal(span,evidence.supporting_span);assert.equal(hash(span),evidence.span_hash);
    }
  }
});

test('Windows guide opens the standalone demo and its saved source while offline',async({page},testInfo)=>{
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  await page.goto(pathToFileURL(path.join(directory,'Huong-dan.html')).href);
  await expect(page.getByRole('heading',{name:'Hướng dẫn mở demo WikiCrop',exact:true})).toBeVisible();
  await expect(page.getByText('Microsoft Edge',{exact:true})).toBeVisible();
  await page.screenshot({path:testInfo.outputPath('windows-guide.png'),fullPage:true});
  await page.getByRole('link',{name:'mở demo tại đây',exact:true}).click();
  await expect(page).toHaveURL(pathToFileURL(path.join(directory,'WikiCrop-demo.html')).href);
  await page.getByRole('textbox',{name:'Câu hỏi của bạn'}).fill('Giống này sinh trưởng bao lâu?');
  await page.getByRole('button',{name:'Tra cứu',exact:true}).click();
  const citations=page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true});
  await expect(citations.first()).toBeVisible();
  await page.screenshot({path:testInfo.outputPath('offline-answer.png'),fullPage:true});
  await citations.first().click();
  const dialog=page.getByRole('dialog');
  await expect(dialog.locator('blockquote').first()).not.toBeEmpty();
  await dialog.getByText('Xem trong bài gốc',{exact:true}).first().click();
  await expect(dialog.locator('mark').first()).toHaveText(await dialog.locator('blockquote').first().innerText());
  await expect(dialog.getByRole('button',{name:'Đóng nguồn',exact:true})).toBeInViewport();
  await page.screenshot({path:testInfo.outputPath('offline-source.png'),fullPage:true});
  expect(errors).toEqual([]);
});

test('comparison and filters work offline after closing and reopening the file',async({page})=>{
  const url=pathToFileURL(path.join(directory,'WikiCrop-demo.html')).href;
  await page.goto(url);
  await page.getByRole('textbox',{name:'Câu hỏi của bạn'}).fill('So sánh OM5451 và RVT về năng suất');
  await page.getByRole('button',{name:'Tra cứu',exact:true}).click();
  // Multiple qualifier-specific observations must survive the export, not collapse
  // into one row just because the fictional fixture had one value per variety.
  for(const name of ['OM5451','RVT']) {
    const claims=snapshot.claims.filter(c=>c.subject.type==='Variety' && c.subject.id===name && c.predicate==='yield_amount');
    const cells=page.getByRole('table').getByRole('cell',{name,exact:true});
    await expect(cells).toHaveCount(Math.max(1,claims.length));
    for(const cell of await cells.all()) await expect(cell).toBeVisible();
    for(const claim of claims) {
      const row=page.getByRole('row').filter({has:page.getByRole('cell',{name,exact:true})}).filter({hasText:claim.value});
      await expect(row).toHaveCount(1);
      for(const qualifier of Object.values(claim.qualifiers)) await expect(row).toContainText(qualifier);
      await expect(row.getByRole('button',{name:'Xem nguồn',exact:true})).toBeVisible();
    }
  }
  await page.goto('about:blank');await page.goto(url);
  await page.getByRole('textbox',{name:'Câu hỏi của bạn'}).fill('Giống nào sinh trưởng dưới 100 ngày?');
  await page.getByRole('button',{name:'Tra cứu',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Kiểm tra điều kiện',exact:true})).toBeVisible();
  await expect(page.getByRole('table')).toBeVisible();
});

test('the demo works alone under a renamed file with spaces and Vietnamese characters',async({page})=>{
  const parent=path.join(os.tmpdir(),'opencode');fs.mkdirSync(parent,{recursive:true});
  const temporary=fs.mkdtempSync(path.join(parent,'rice-reader-standalone-'));
  try {
    const target=path.join(temporary,'Gửi Thầy Đạo - demo.html');
    fs.copyFileSync(path.join(directory,'WikiCrop-demo.html'),target);
    await page.goto(pathToFileURL(target).href);
    await expect(page.getByRole('heading',{name:'Tra cứu giống lúa',exact:true})).toBeVisible();
    await page.getByRole('button',{name:'Thời gian sinh trưởng',exact:true}).click();
    await expect(page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true}).first()).toBeVisible();
  } finally {fs.rmSync(temporary,{recursive:true});}
});

test('height lookup faithfully reflects available claims or the missing-extraction state',async({page})=>{
  await page.goto(pathToFileURL(path.join(directory,'WikiCrop-demo.html')).href);
  await page.getByRole('button',{name:'Chiều cao',exact:true}).click();
  const claims=snapshot.claims.filter(c=>c.subject.type==='Variety' && c.subject.id==='OM5451' && c.predicate==='plant_height');
  await expect(page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true})).toHaveCount(claims.length);
  if(claims.length) {
    for(const claim of claims) await expect(page.getByRole('region',{name:'Tra cứu'})).toContainText(claim.value);
  } else {
    await expect(page.getByRole('heading',{name:'Chưa có thông tin trích xuất cho mục này',exact:true})).toBeVisible();
    await page.getByRole('button',{name:'Xem bài gốc',exact:true}).click();
    await expect(page.getByRole('dialog').getByRole('heading',{name:'Lúa OM5451',exact:true})).toBeVisible();
    await expect(page.getByRole('dialog').locator('pre')).not.toBeEmpty();
  }
});

test('every question offered in the Vietnamese guide is understood by the demo',async({page})=>{
  test.slow();
  await page.goto(pathToFileURL(path.join(directory,'Huong-dan.html')).href);
  const list=page.getByRole('list').filter({hasText:'Giống nào sinh trưởng dưới 100 ngày?'});
  const examples=await list.getByRole('listitem').allTextContents();
  expect(examples.length).toBeGreaterThanOrEqual(5);
  for(const question of examples) {
    await page.goto(pathToFileURL(path.join(directory,'WikiCrop-demo.html')).href);
    await page.getByRole('textbox',{name:'Câu hỏi của bạn'}).fill(question.trim());
    await page.getByRole('button',{name:'Tra cứu',exact:true}).click();
    await expect(page.getByRole('heading',{name:'Chưa hỗ trợ câu hỏi này',exact:true})).toHaveCount(0);
    await expect(page.getByRole('region',{name:'Tra cứu'}).getByRole('heading',{level:3}).first()).toBeVisible();
  }
});
