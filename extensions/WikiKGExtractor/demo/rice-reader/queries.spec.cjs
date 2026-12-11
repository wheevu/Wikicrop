// These fixtures run through the Python importer, unchanged extraction worker,
// evidence validation and HTML renderer. All article bodies are fictional.
const {test,expect}=require('@playwright/test');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
let html;
test.beforeAll(()=>{
  const result=execFileSync('python3',['-B','-m','unittest','discover','-s',path.resolve(__dirname,'../../tests/python'),'-p','test_rice_reader.py','-k','browser_document'],
    {env:{...process.env,RICE_READER_BROWSER_STDOUT:'1'},encoding:'utf8',maxBuffer:8*1024*1024});
  html=Buffer.from(result.trim(),'base64').toString('utf8');
});
test.beforeEach(async({page})=>{
  await page.route('http://rice-reader.test/',route=>route.fulfill({contentType:'text/html; charset=utf-8',body:html}));
  await page.goto('http://rice-reader.test/');
});
async function ask(page,text){await page.getByRole('textbox',{name:'Câu hỏi của bạn'}).fill(text);await page.getByRole('button',{name:'Tra cứu',exact:true}).click();}

test('typed comparison includes only the requested varieties and metric',async({page})=>{
  await ask(page,'So sánh OM5451 và RVT về năng suất');
  const table=page.getByRole('table');
  await expect(table.getByRole('cell',{name:'OM5451',exact:true})).toBeVisible();
  await expect(table.getByRole('cell',{name:'RVT',exact:true})).toBeVisible();
  await expect(table.getByRole('cell',{name:'OMCS2000',exact:true})).toHaveCount(0);
  await expect(table).toContainText('6-8 tấn/ha');
  await table.getByRole('button',{name:'Xem nguồn',exact:true}).first().click();
  await expect(page.getByRole('dialog').locator('blockquote')).toContainText('6-8 tấn/ha');
});
test('a range crossing a requested threshold stays uncertain',async({page})=>{
  await ask(page,'Giống nào sinh trưởng dưới 100 ngày?');
  const table=page.getByRole('table');
  await expect(table.getByRole('cell',{name:'Chưa thể kết luận cho cả khoảng',exact:true})).toHaveCount(3);
  await expect(table.getByRole('cell',{name:'Cả khoảng đều đạt',exact:true})).toHaveCount(0);
  await expect(table).toContainText('95-105 ngày');
  await expect(table).toContainText('Đông Xuân');
});
test('numeric unit conversion and inclusive filters keep original source values',async({page})=>{
  await ask(page,'Giống nào cao dưới 1,2 m?');
  await expect(page.getByRole('table').getByRole('cell',{name:'Cả khoảng đều đạt',exact:true})).toHaveCount(3);
  await expect(page.getByRole('table')).toContainText('100-110 cm');
  await ask(page,'Giống nào có năng suất ít nhất 6000 kg/ha?');
  await expect(page.getByRole('table').getByRole('cell',{name:'Cả khoảng đều đạt',exact:true})).toHaveCount(3);
  await expect(page.getByRole('table')).toContainText('6-8 tấn/ha');
});
test('season-specific lookup uses matching evidence and reports absent seasons',async({page})=>{
  await ask(page,'Giống này sinh trưởng bao lâu vụ Đông Xuân?');
  await expect(page.getByRole('region',{name:'Tra cứu'})).toContainText('95-105 ngày');
  await expect(page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true})).toHaveCount(1);
  await ask(page,'Còn vụ Hè Thu?');
  await expect(page.getByRole('heading',{name:'Chưa có thông tin trích xuất cho mục này'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true})).toHaveCount(0);
  await expect(page.getByRole('region',{name:'Tra cứu'})).not.toContainText('95-105 ngày');
});
test('follow-up variety questions keep the topic, not the previous variety',async({page})=>{
  await ask(page,'Năng suất giống này thế nào?');
  await ask(page,'Còn RVT?');
  await expect(page.getByRole('heading',{name:'Lúa RVT',exact:true})).toBeVisible();
  await expect(page.getByRole('region',{name:'Tra cứu'})).toContainText('6-8 tấn/ha');
  await page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true}).click();
  await expect(page.getByRole('dialog').getByRole('heading',{name:'Lúa RVT',exact:true})).toBeVisible();
});
test('named pest questions show only the requested relationship and target',async({page})=>{
  await ask(page,'Giống này có kháng rầy nâu không?');
  const answer=page.getByRole('region',{name:'Tra cứu'});
  await expect(answer).toContainText('Rầy nâu');
  await expect(answer).not.toContainText('Bệnh bạc lá');
  await page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true}).click();
  await expect(page.getByRole('dialog').locator('blockquote')).toContainText('kháng rầy nâu');
});
test('new query forms still reject mixed supported and unsupported instructions',async({page})=>{
  await ask(page,'Giống nào cao dưới 1,2 m và bón bao nhiêu phân?');
  await expect(page.getByRole('heading',{name:'Chưa hỗ trợ câu hỏi này'})).toBeVisible();
  await expect(page.getByRole('table')).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true})).toHaveCount(0);
});
test('listing by named pest retains each variety and its citation',async({page})=>{
  await ask(page,'Giống nào kháng rầy nâu?');
  const table=page.getByRole('table');
  for(const name of ['OM5451','OMCS2000','RVT']) await expect(table.getByRole('cell',{name,exact:true})).toBeVisible();
  await expect(table).toContainText('Rầy nâu');
  await expect(table).not.toContainText('Bệnh bạc lá');
  await expect(table.getByRole('button',{name:'Xem nguồn',exact:true})).toHaveCount(3);
});
test('multi-topic comparisons and multi-condition queries retain every requested part',async({page})=>{
  await ask(page,'So sánh OM5451 và RVT về chiều cao và năng suất');
  await expect(page.getByRole('table')).toHaveCount(2);
  await expect(page.getByText('Các số liệu có thể thuộc vụ mùa hoặc điều kiện khác nhau.',{exact:true})).toHaveCount(1);
  await expect(page.getByRole('region',{name:'Tra cứu'})).toContainText('100-110 cm');
  await expect(page.getByRole('region',{name:'Tra cứu'})).toContainText('6-8 tấn/ha');
  await ask(page,'Giống nào sinh trưởng dưới 100 ngày và năng suất ít nhất 6 tấn/ha?');
  await expect(page.getByRole('heading',{name:'Kiểm tra từng điều kiện',exact:true})).toBeVisible();
  await expect(page.getByRole('table')).toHaveCount(2);
  await expect(page.getByRole('cell',{name:'Chưa thể kết luận cho cả khoảng',exact:true})).toHaveCount(3);
  await expect(page.getByRole('cell',{name:'Cả khoảng đều đạt',exact:true})).toHaveCount(3);
});
test('mobile numeric results keep the page within the viewport and source inspection works',async({page},testInfo)=>{
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  await page.setViewportSize({width:390,height:844});
  await ask(page,'Giống nào sinh trưởng dưới 100 ngày?');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  await page.screenshot({path:testInfo.outputPath('numeric-mobile.png'),fullPage:true});
  await page.getByRole('table').getByRole('button',{name:'Xem nguồn',exact:true}).first().click();
  await expect(page.getByRole('dialog').locator('blockquote')).toContainText('95-105 ngày');
  expect(errors).toEqual([]);
});
test('variety search accepts spaced identifiers and examples stay optional',async({page})=>{
  await page.getByRole('searchbox',{name:'Tìm giống'}).fill('OM 5451');
  await expect(page.getByRole('button',{name:'OM5451',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'RVT',exact:true})).toHaveCount(0);
  const examples=page.getByText('Ví dụ câu hỏi',{exact:true});
  await examples.click();
  await expect(page.getByText('Giống nào kháng rầy nâu?',{exact:true})).toBeVisible();
});
test('unknown varieties get a data-coverage message, never a borrowed answer',async({page})=>{
  await ask(page,'So sánh OM5451 và ST25 về năng suất');
  await expect(page.getByRole('heading',{name:'Chưa có dữ liệu cho ST25',exact:true})).toBeVisible();
  await expect(page.getByRole('table')).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Xem nguồn WikiCrop',exact:true})).toHaveCount(0);
});
test('missing named-pest evidence does not display accentless parser text as Vietnamese copy',async({page})=>{
  await ask(page,'Giống này kháng bệnh đốm vằn không?');
  await expect(page.getByRole('heading',{name:'Chưa có thông tin trích xuất cho mục này',exact:true})).toBeVisible();
  await expect(page.getByRole('region',{name:'Tra cứu'})).not.toContainText('benh dom van');
  await expect(page.getByRole('button',{name:'Xem bài gốc',exact:true})).toBeVisible();
});
test('numeric result messages read naturally and use familiar unit symbols',async({page})=>{
  await ask(page,'Giống nào cao dưới 1,2 mét?');
  await expect(page.getByRole('region',{name:'Tra cứu'})).toContainText('Điều kiện: < 1,2 m');
  await expect(page.getByRole('cell',{name:'Cả khoảng đều đạt',exact:true})).toHaveCount(3);
  await ask(page,'Giống nào sinh trưởng dưới 90 ngày?');
  await expect(page.getByRole('cell',{name:'Cả khoảng đều không đạt',exact:true})).toHaveCount(3);
});
