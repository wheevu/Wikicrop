// Charter: an offline supervisor opens the whole candidate graph, selects Lúa,
// follows a real extracted edge and verifies its original evidence, then checks
// all edges/properties against the pinned document. Stop at local inspection.
// Default fixture is fictional. Explicit WIKICROP_HANDOFF_DIR uses that exact
// private release; no SQL discovery, network, review decisions or graph writes.
const {test,expect}=require('@playwright/test');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {pathToFileURL}=require('node:url');
const {model,key}=require('./graph.js');
let directory,owned,snapshot,graph;
test.beforeAll(()=>{
  if(process.env.WIKICROP_HANDOFF_DIR) directory=path.resolve(process.env.WIKICROP_HANDOFF_DIR);
  else {
    const files=JSON.parse(execFileSync('python3',['-B','-m','unittest','discover','-s',path.resolve(__dirname,'../../tests/python'),'-p','test_rice_reader.py','-k','exported_file_fixture'],{env:{...process.env,RICE_READER_BROWSER_STDOUT:'1'},encoding:'utf8',maxBuffer:8*1024*1024}));
    const parent=path.join(os.tmpdir(),'opencode');fs.mkdirSync(parent,{recursive:true});directory=fs.mkdtempSync(path.join(parent,'rice-graph-'));owned=directory;
    for(const [name,content] of Object.entries(files))fs.writeFileSync(path.join(directory,name),Buffer.from(content,'base64'),{mode:0o600});
  }
  snapshot=JSON.parse(fs.readFileSync(path.join(directory,'WikiCrop-demo.html'),'utf8').match(/<script type="application\/json" id="demo-data">([\s\S]*?)<\/script>/)[1]);graph=model(snapshot);
});
test.afterAll(()=>{if(owned)fs.rmSync(owned,{recursive:true});});
test.beforeEach(async({page,context})=>{await context.setOffline(true);await page.goto(pathToFileURL(path.join(directory,'WikiCrop-demo.html')).href);});
test('graph opens first with every candidate edge, scalar count and explicit scope',async({page},info)=>{
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await expect(page.getByRole('heading',{name:'Đồ thị tri thức Lúa',exact:true})).toBeVisible();
  await expect(page.locator('#graph-summary')).toHaveText(`${graph.nodes.length} nút · ${graph.edges.length} quan hệ · ${snapshot.claims.length-graph.edges.length} thuộc tính · 4 bài nguồn`);
  await expect(page.locator('#graph-coverage')).toContainText('không phải toàn bộ WikiCrop');
  await expect(page.locator('#graph-coverage')).toContainText('chưa nạp vào Neo4j');
  await expect(page.locator('#graph-map .graph-edge')).toHaveCount(snapshot.claims.filter(c=>c.object).length);
  await expect(page.locator('#graph-map .graph-node')).toHaveCount(graph.nodes.length);
  const cropKey=key({type:'Crop',id:'Lúa'});
  await expect(page.locator('#graph-selection')).toHaveText(`Đang chọn: Lúa · ${graph.edges.filter(e=>e.from===cropKey||e.to===cropKey).length} quan hệ liên kết`);
  await page.getByRole('button',{name:'Toàn bộ đồ thị',exact:true}).click();
  await expect(page.locator('#graph-selection')).toHaveText(`Đang xem toàn bộ đồ thị · ${graph.edges.length} quan hệ`);
  await expect(page.locator('#graph-detail .graph-record')).toHaveCount(snapshot.claims.length);
  await page.screenshot({path:info.outputPath('graph-overview.png'),fullPage:true});expect(errors).toEqual([]);
});
test('edges that skip a column route outside the variety nodes and keep their evidence link',async({page})=>{
  const cross=page.locator('#graph-map [data-cross="true"]');
  const count=await cross.count();
  test.skip(count===0,'this fixture has no edge that skips a column');
  const ready=await cross.evaluateAll(paths=>paths.every(path=>path.getAttribute('role')==='button' && path.getAttribute('tabindex')==='0' && path.getAttribute('aria-label') && path.dataset.claimId && path.querySelector('title')));
  expect(ready).toBe(true);
  const inside=await page.evaluate(()=>{
    const boxes=[...document.querySelectorAll('#graph-map .graph-Variety rect')]
      .map(rect=>({x:+rect.getAttribute('x'),y:+rect.getAttribute('y'),w:+rect.getAttribute('width'),h:+rect.getAttribute('height')}));
    const hits=[];
    for(const path of document.querySelectorAll('#graph-map [data-cross="true"]')) {
      const total=path.getTotalLength();
      for(let i=0;i<=80;i++) {
        const point=path.getPointAtLength(total*i/80);
        if(boxes.some(box=>point.x>box.x && point.x<box.x+box.w && point.y>box.y && point.y<box.y+box.h)) hits.push(path.dataset.claimId);
      }
    }
    return hits;
  });
  expect(inside).toEqual([]);
});
test('Lúa reveals linked varieties and each edge opens its own construction evidence',async({page},info)=>{
  test.slow();
  await page.getByRole('button',{name:'Cây trồng: Lúa',exact:true}).click();
  const detail=page.getByRole('region',{name:'Chi tiết nút',exact:true});
  for(const name of ['OM5451','OMCS2000','RVT']) {
    const membership=snapshot.claims.find(c=>c.predicate==='HAS_VARIETY' && c.object.id===name);
    if(membership) await expect(detail.getByRole('button',{name:`Xem nút ${name}`,exact:true})).toBeVisible();
  }
  for(const edge of graph.edges) {
    await page.getByRole('button',{name:'Toàn bộ đồ thị',exact:true}).click();
    const record=page.locator('#graph-detail .graph-record').filter({has:page.getByText(edge.claim.predicate,{exact:true})}).filter({has:page.getByRole('button',{name:`Xem nút ${edge.claim.subject.id}`,exact:true})}).filter({has:page.getByRole('button',{name:`Xem nút ${edge.claim.object.id}`,exact:true})});
    // Qualifier-distinct duplicate triples still bind to separate claim IDs.
    const row=record.locator(`xpath=self::*[@data-claim-id="${edge.claim.claim_id}"]`);
    await row.getByRole('button',{name:'Nguồn quan hệ',exact:true}).click();
    const dialog=page.getByRole('dialog');await expect(dialog).toContainText(edge.claim.predicate);
    await expect(dialog).toContainText('Đang chờ duyệt');
    await expect(dialog.locator('blockquote')).toHaveText(edge.claim.evidence.map(e=>e.supporting_span));
    await dialog.getByText('Xem trong bài gốc',{exact:true}).first().click();
    await expect(dialog.locator('mark').first()).toHaveText(edge.claim.evidence[0].supporting_span);
    await page.keyboard.press('Escape');
  }
  await page.getByRole('button',{name:'Giống: OM5451',exact:true}).click();
  await expect(detail.getByRole('heading',{name:'OM5451',exact:true})).toBeVisible();
  const properties=snapshot.claims.filter(c=>!c.object && c.subject.type==='Variety' && c.subject.id==='OM5451');
  for(const c of properties) await expect(detail).toContainText(c.value);
  await page.screenshot({path:info.outputPath('graph-variety.png'),fullPage:true});
});
test('keyboard and small screens retain graph navigation with reduced motion',async({page},info)=>{
  await page.setViewportSize({width:390,height:844});await page.emulateMedia({reducedMotion:'reduce'});
  const root=page.getByRole('button',{name:'Cây trồng: Lúa',exact:true});await root.focus();await page.keyboard.press('Enter');await expect(root).toBeFocused();
  await expect(root).toHaveAttribute('aria-pressed','true');
  await page.getByRole('button',{name:'Giống: OM5451',exact:true}).focus();await page.keyboard.press('Space');
  await expect(page.getByRole('region',{name:'Chi tiết nút'}).getByRole('heading',{name:'OM5451',exact:true})).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.screenshot({path:info.outputPath('graph-mobile.png'),fullPage:true});
});
test('drawn edges open evidence by pointer and keyboard, and changing nodes resets detail scroll',async({page},info)=>{
  const edge=graph.edges.find(e=>e.claim.predicate==='HAS_VARIETY');
  expect(edge).toBeTruthy();
  const path=page.locator('#graph-map .graph-edge').filter({has:page.locator('title')}).locator(`xpath=self::*[@data-claim-id="${edge.claim.claim_id}"]`);
  await path.scrollIntoViewIfNeeded();
  const point=await path.evaluate(e=>{const p=e.getPointAtLength(e.getTotalLength()*.8);const screen=new DOMPoint(p.x,p.y).matrixTransform(e.getScreenCTM());return {x:screen.x,y:screen.y};});
  await page.mouse.click(point.x,point.y);await expect(page.getByRole('dialog')).toContainText('HAS_VARIETY');
  await expect(page.getByRole('dialog')).toContainText(edge.claim.object.id);
  await page.screenshot({path:info.outputPath('graph-edge-construction.png')});
  await page.keyboard.press('Escape');
  await path.focus();await page.keyboard.press('Enter');await expect(page.getByRole('dialog')).toContainText(edge.claim.evidence[0].supporting_span);await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Toàn bộ đồ thị',exact:true}).click();
  await page.locator('#graph-detail').evaluate(e=>{e.scrollTop=e.scrollHeight;});
  await page.getByRole('button',{name:'Giống: OM5451',exact:true}).click();
  await expect(page.getByRole('region',{name:'Chi tiết nút'}).getByRole('heading',{name:'OM5451',exact:true})).toBeInViewport();
});
test('every scalar remains a property with its own qualifiers and exact source',async({page})=>{
  test.slow();
  await page.getByRole('button',{name:'Toàn bộ đồ thị',exact:true}).click();
  for(const c of snapshot.claims.filter(c=>!c.object)) {
    const record=page.locator('#graph-detail .graph-record').filter({hasText:`${c.subject.id} · `}).filter({hasText:c.value});
    // Distinguish repeated scalar values without losing their original claim.
    const candidates=await record.all();let matching=null;
    for(const row of candidates) {
      if(await row.getAttribute('data-claim-id')===c.claim_id) matching=row;
    }
    expect(matching).not.toBeNull();
    for(const value of Object.values(c.qualifiers))await expect(matching).toContainText(value);
    await matching.getByRole('button',{name:'Nguồn thuộc tính',exact:true}).click();
    const dialog=page.getByRole('dialog');await expect(dialog).toContainText('không phải cạnh');
    await expect(dialog.locator('blockquote')).toHaveText(c.evidence.map(e=>e.supporting_span));
    await page.keyboard.press('Escape');
  }
});
