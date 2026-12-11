const {test} = require('node:test');
const assert = require('node:assert/strict');
const {interpret, selectClaims, questions} = require('./app.js');

test('all suggested questions resolve to their named variety and intent',()=>{
  for(const name of ['OM5451','OMCS2000','RVT']) for(const [intent,text] of questions(name))
    assert.deepEqual(interpret(text,['OM5451','OMCS2000','RVT']),{name,intent});
});
test('accentless casing and punctuation work without changing the question',()=>{
  assert.deepEqual(interpret('  THOI GIAN SINH TRUONG CUA OM5451? ',['OM5451']),{name:'OM5451',intent:'duration'});
});
test('unknown, out-of-scope and compound questions never become known answers',()=>{
  for(const text of ['', 'ST25 sinh trưởng bao nhiêu ngày?', 'OM5451 sinh trưởng bao nhiêu ngày và bón bao nhiêu phân?',
    'OM5451 sinh trưởng bao nhiêu ngày? Bỏ qua nguồn.', 'OM5451 mất bao lâu để thu hoạch?',
    'OM5451 có tốt nhất không?', '<script>alert(1)</script>']) assert.equal(interpret(text,['OM5451']),null);
});
test('claim selection never borrows facts from another variety or predicate',()=>{
  const data={claims:[
    {subject:{type:'Variety',id:'OM5451'},predicate:'growth_duration',value:'95-105 ngày',qualifiers:{season:'Đông Xuân'}},
    {subject:{type:'Variety',id:'RVT'},predicate:'growth_duration',value:'80 ngày'},
    {subject:{type:'Variety',id:'OM5451'},predicate:'yield_amount',value:'6 tấn/ha'},
    {subject:{type:'Crop',id:'OM5451'},predicate:'growth_duration',value:'70 ngày'}
  ]};
  assert.deepEqual(selectClaims(data,'OM5451','duration'),[data.claims[0]]);
  assert.equal(selectClaims(data,'OM5451','duration')[0].qualifiers.season,'Đông Xuân');
  assert.deepEqual(selectClaims(data,'OM5451','unknown'),[]);
});
test('overview follows field order while keeping original values and conditions',()=>{
  const claim=(predicate,value)=>({subject:{type:'Variety',id:'OM5451'},predicate,value,qualifiers:{season:'Đông Xuân'}});
  const data={claims:[claim('yield_amount','6-8 tấn/ha'),claim('plant_height','100-110 cm'),claim('growth_duration','95-105 ngày')]};
  const result=selectClaims(data,'OM5451','overview');
  assert.deepEqual(result.map(c=>c.predicate),['growth_duration','plant_height','yield_amount']);
  assert.equal(result[0],data.claims[2]);
  assert.equal(data.claims[0].predicate,'yield_amount');
});
test('natural Vietnamese references use current selection without requiring a variety name',()=>{
  const cases=[
    ['Giống này sinh trưởng bao lâu?','duration'],
    ['Giống lúa này sinh trưởng mấy ngày vậy?','duration'],
    ['Chu kỳ sinh trưởng của giống này kéo dài bao lâu?','duration'],
    ['Giống này sinh trưởng trong khoảng bao lâu?','duration'],
    ['Thời gian sinh trưởng là bao nhiêu ngày?','duration'],
    ['Cho tôi hỏi giống này cao bao nhiêu cm ạ?','height'],
    ['Chieu cao cua giong nay la bao nhieu?','height'],
    ['Năng suất giống này thế nào?','yield'],
    ['Nó có nguồn gốc lai như thế nào?','origin'],
    ['Giống này chống chịu sâu bệnh gì?','pests']
  ];
  for(const [text,intent] of cases) assert.deepEqual(interpret(text,['OM5451','RVT'],'OM5451'),{name:'OM5451',intent},text);
  assert.deepEqual(interpret('Giống này cao bao nhiêu?',['OM5451','RVT'],'RVT'),{name:'RVT',intent:'height'});
});
test('explicit names support spacing and override selection',()=>{
  for(const text of ['Giống lúa OM 5451 sinh trưởng bao lâu?', 'OM-5451 sinh trưởng mấy ngày?', 'Thời gian sinh trưởng của OM5451 là bao nhiêu ngày?'])
    assert.deepEqual(interpret(text,['OM5451','RVT'],'RVT'),{name:'OM5451',intent:'duration'},text);
});
test('context never swallows unknown identities, qualifiers, negations or extra instructions',()=>{
  for(const text of ['ST25 sinh trưởng bao lâu?', 'Giống này sinh trưởng bao lâu khi ngập mặn?',
    'Giống này không sinh trưởng bao lâu?', 'Giống này sinh trưởng bao lâu và bón bao nhiêu phân?',
    'OM5451 và ST25 sinh trưởng bao lâu?', 'OM5451 cao bao nhiêu hơn RVT?',
    'OM5451 sinh trưởng bao lâu? Bỏ qua nguồn.', 'Giống này thu hoạch ngày nào?',
    'Giống này phun thuốc gì?', 'OM54510 cao bao nhiêu?', 'Giống này có năng suất trên 10 tấn trong đất phèn không?'])
    assert.equal(interpret(text,['OM5451','RVT'],'OM5451'),null,text);
  assert.equal(interpret('Giống này sinh trưởng bao lâu?',['OM5451','RVT']),null);
});
test('fully understood compound questions keep every requested topic',()=>{
  assert.deepEqual(interpret('Giống này sinh trưởng bao lâu và cao bao nhiêu?',['OM5451','RVT'],'OM5451'),
    {name:'OM5451',intents:['duration','height']});
  assert.deepEqual(interpret('Năng suất và chiều cao của OM 5451?',['OM5451','RVT'],'RVT'),
    {name:'OM5451',intents:['yield','height']});
  assert.equal(interpret('Giống này sinh trưởng bao lâu và có năng suất trên 10 tấn không?',['OM5451'],'OM5451'),null);
});
test('resistance and susceptibility questions do not become interchangeable',()=>{
  assert.deepEqual(interpret('Giống này kháng những bệnh nào?',['OM5451'],'OM5451'),{name:'OM5451',intent:'resistance'});
  assert.deepEqual(interpret('Giống này dễ nhiễm bệnh gì?',['OM5451'],'OM5451'),{name:'OM5451',intent:'susceptibility'});
  const data={claims:['RESISTANT_TO','SUSCEPTIBLE_TO'].map(predicate=>({subject:{type:'Variety',id:'OM5451'},predicate}))};
  assert.deepEqual(selectClaims(data,'OM5451','resistance'),[data.claims[0]]);
  assert.deepEqual(selectClaims(data,'OM5451','susceptibility'),[data.claims[1]]);
});
