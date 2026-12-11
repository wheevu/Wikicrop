// Charter: a signed-out reader chooses a variety, asks a supported question,
// checks the exact saved passage, compares varieties, and sees unsupported input
// refused. Fictional source bodies only; no SQL from the thesis or external site.
// Stop after source inspection and refusal. HTTP access boundaries are tested in Python.
const {test, expect} = require('@playwright/test');
const {execFileSync} = require('node:child_process');
const path = require('node:path');
const ROOT = path.resolve(__dirname, '../..');
let html;

test.beforeAll(()=>{
  const result=execFileSync('python3', ['-B','-m','unittest','discover',
    '-s', path.join(ROOT, 'tests/python'), '-p','test_rice_reader.py','-k','browser_document'],
    {env:{...process.env,RICE_READER_BROWSER_STDOUT:'1'},encoding:'utf8',maxBuffer:8*1024*1024});
  html=Buffer.from(result.trim(),'base64').toString('utf8');
  if(!html.startsWith('<!doctype html>')) throw new Error('Synthetic browser fixture was not generated');
});
test.beforeEach(async({page})=>{
  await page.route('http://rice-reader.test/', route=>route.fulfill({contentType:'text/html; charset=utf-8',body:html}));
  await page.goto('http://rice-reader.test/');
});

test('reader asks a question and sees the exact source in saved context',async({page})=>{
  await page.getByRole('button',{name:'Thời gian sinh trưởng',exact:true}).click();
  await expect(page.getByRole('region',{name:'Tra cứu'})).toContainText('95-105 ngày');
  await page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'Nguồn WikiCrop'});
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('blockquote')).toContainText('95-105 ngày');
  await dialog.getByText('Xem trong bài gốc',{exact:true}).click();
  await expect(dialog.locator('mark')).toHaveText(await dialog.locator('blockquote').innerText());
  await expect(dialog.locator('pre')).toContainText('🧑‍🌾');
  await expect(dialog.getByRole('button',{name:'Đóng nguồn',exact:true})).toBeInViewport();
  await expect(dialog.locator('mark')).toBeInViewport();
  await dialog.evaluate(element=>{element.scrollTop=element.scrollHeight;});
  await expect(dialog.getByRole('button',{name:'Đóng nguồn',exact:true})).toBeInViewport();
  expect(await page.evaluate(()=>window.sourceExecuted)).toBeUndefined();
  await page.keyboard.press('Escape');
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true})).toBeFocused();
});

test('typed question selects its named variety and unsupported advice is refused',async({page})=>{
  await page.getByRole('textbox',{name:'Câu hỏi của bạn'}).fill('thoi gian sinh truong cua RVT');
  await page.getByRole('button',{name:'Tra cứu',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Lúa RVT',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'RVT',exact:true})).toHaveAttribute('aria-pressed','true');
  await page.getByRole('textbox',{name:'Câu hỏi của bạn'}).fill('RVT cần phun thuốc gì và bao nhiêu?');
  await page.getByRole('button',{name:'Tra cứu',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Chưa hỗ trợ câu hỏi này'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true})).toHaveCount(0);
});

test('ordinary Vietnamese questions use the selected variety as context',async({page})=>{
  await page.getByRole('textbox',{name:'Câu hỏi của bạn'}).fill('Giống này sinh trưởng bao lâu?');
  await page.getByRole('button',{name:'Tra cứu',exact:true}).click();
  await expect(page.getByRole('region',{name:'Tra cứu'})).toContainText('95-105 ngày');
  await expect(page.getByRole('heading',{name:'Chưa hỗ trợ câu hỏi này'})).toHaveCount(0);
  await page.getByRole('button',{name:'RVT',exact:true}).click();
  await page.getByRole('textbox',{name:'Câu hỏi của bạn'}).fill('Cho tôi hỏi giống này cao bao nhiêu cm ạ?');
  await page.getByRole('button',{name:'Tra cứu',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Lúa RVT',exact:true})).toBeVisible();
  await expect(page.getByRole('region',{name:'Tra cứu'})).toContainText('100-110 cm');
});

test('compound questions show all understood topics including a missing extraction',async({page})=>{
  await page.getByRole('textbox',{name:'Câu hỏi của bạn'}).fill('Giống này sinh trưởng bao lâu và cao bao nhiêu?');
  await page.getByRole('button',{name:'Tra cứu',exact:true}).click();
  const answer=page.getByRole('region',{name:'Tra cứu'});
  await expect(answer).toContainText('95-105 ngày');
  await expect(answer).toContainText('100-110 cm');
  await expect(page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true})).toHaveCount(2);
  await page.getByRole('textbox',{name:'Câu hỏi của bạn'}).fill('Giống này sinh trưởng bao lâu và nguồn gốc lai như thế nào?');
  await page.getByRole('button',{name:'Tra cứu',exact:true}).click();
  await expect(answer).toContainText('95-105 ngày');
  await expect(page.getByRole('heading',{name:'Chưa có thông tin trích xuất cho mục này'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Xem bài gốc',exact:true})).toBeVisible();
});

test('variety selection keeps keyboard focus on the selected control',async({page})=>{
  const rvt=page.getByRole('button',{name:'RVT',exact:true});
  await rvt.focus();
  await page.keyboard.press('Enter');
  await expect(rvt).toBeFocused();
  await expect(page.getByRole('heading',{name:'Lúa RVT',exact:true})).toBeVisible();
});

test('comparison preserves all variety rows without recommending a winner',async({page})=>{
  await page.getByRole('button',{name:'So sánh thời gian sinh trưởng',exact:true}).click();
  const table=page.getByRole('table');
  for(const name of ['OM5451','OMCS2000','RVT']) await expect(table.getByRole('cell',{name,exact:true})).toBeVisible();
  await expect(table.getByRole('button',{name:'Xem nguồn',exact:true})).toHaveCount(3);
  await expect(page.getByRole('region',{name:'Tra cứu'})).toContainText('Các số liệu có thể thuộc vụ mùa hoặc điều kiện khác nhau.');
});

test('missing extraction offers the original article without claiming the fact is absent',async({page})=>{
  await page.getByRole('button',{name:'Nguồn gốc lai',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Chưa có thông tin trích xuất cho mục này'})).toBeVisible();
  await expect(page.getByRole('region',{name:'Tra cứu'})).toContainText('Mở bài gốc để kiểm tra.');
  await page.getByRole('button',{name:'Xem bài gốc',exact:true}).click();
  await expect(page.getByRole('dialog').getByRole('heading',{name:'Lúa OM5451',exact:true})).toBeVisible();
  expect(await page.evaluate(()=>window.sourceExecuted)).toBeUndefined();
});

test('typed selection clears a conflicting variety filter',async({page})=>{
  await page.getByRole('searchbox',{name:'Tìm giống'}).fill('OM5451');
  await expect(page.getByRole('button',{name:'RVT',exact:true})).toHaveCount(0);
  await page.getByRole('textbox',{name:'Câu hỏi của bạn'}).fill('thông tin RVT');
  await page.getByRole('button',{name:'Tra cứu',exact:true}).click();
  await expect(page.getByRole('button',{name:'RVT',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(page.getByRole('searchbox',{name:'Tìm giống'})).toHaveValue('');
  await expect(page.getByRole('textbox',{name:'Câu hỏi của bạn'})).toHaveAttribute('placeholder','RVT sinh trưởng bao nhiêu ngày?');
});

test('mobile flow fits the viewport and runs under CSP without script errors',async({page},testInfo)=>{
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('console',message=>{if(message.type()==='error') errors.push(message.text());});
  await page.setViewportSize({width:390,height:844});
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.reload();
  await page.getByRole('button',{name:'Chiều cao',exact:true}).click();
  await expect(page.getByRole('region',{name:'Tra cứu'})).toContainText('100-110 cm');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  await page.screenshot({path:testInfo.outputPath('mobile.png'),fullPage:true});
  expect(errors).toEqual([]);
});

test('reader stays focused with one review-status line and technical details behind the source',async({page},testInfo)=>{
  await expect(page.getByText('Dựng từ bản sao WikiCrop · Trích xuất 2.3.1 · Đang chờ duyệt',{exact:true})).toHaveCount(1);
  await expect(page.getByText('Bản thử riêng',{exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Thời gian sinh trưởng',exact:true})).toBeVisible();
  await page.screenshot({path:testInfo.outputPath('desktop.png'),fullPage:true});
  await page.getByRole('button',{name:'Thời gian sinh trưởng',exact:true}).click();
  await expect(page.getByText('Dựng từ bản sao WikiCrop · Trích xuất 2.3.1 · Đang chờ duyệt',{exact:true})).toHaveCount(1);
  await page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true}).click();
  const dialog=page.getByRole('dialog');
  await dialog.getByText('Chi tiết trích xuất',{exact:true}).click();
  await expect(dialog).toContainText('SHA-256');
  await expect(dialog).toContainText('Unicode offset');
  await expect(dialog).toContainText('claim ID');
  await expect(dialog).toContainText('page ID');
  await expect(dialog).toContainText('revision');
  await page.screenshot({path:testInfo.outputPath('source.png'),fullPage:true});
});
