const {test}=require('node:test');
const assert=require('node:assert/strict');
const {interpret,scopeMatches,targetMatches,parseMeasure,evaluateMeasure}=require('./questions.js');
const names=['OM5451','OMCS2000','RVT'];
const parse=(text,previous)=>interpret(text,names,'OM5451',previous);

const phrasings={
  duration:['Giống này sinh trưởng bao lâu?','TGST của OM5451 là bao nhiêu ngày?', 'Thời gian sinh trưởng của OM 5451?',
    'Chu kỳ sinh trưởng kéo dài bao lâu?', 'Nó sinh trưởng trong khoảng bao lâu?', 'Giống này sinh trưởng hết mấy ngày?',
    'OM-5451 cần bao nhiêu ngày để sinh trưởng?', 'Cho tôi biết thời gian sinh trưởng của OM5451 nhé'],
  height:['Cây này cao bao nhiêu?', 'Chiều cao cây là bao nhiêu cm?', 'Giống này cao khoảng bao nhiêu mét?',
    'Chieu cao giong nay the nao?', 'Chiều cao của giống lúa này?', 'Cho em hỏi giống này cao mấy cm ạ?'],
  yield:['Năng suất giống này thế nào?', 'OM5451 cho năng suất bao nhiêu?', 'Năng suất đạt bao nhiêu tấn/ha?',
    'Nó cho năng suất mấy tấn trên ha?', 'Sản lượng mỗi hecta là bao nhiêu tấn?', 'San luong tren ha the nao?'],
  origin:['Nguồn gốc lai của giống này?', 'Nó được lai từ những giống nào?', 'Giống này lai từ đâu?',
    'Tổ hợp lai là gì?', 'Bố mẹ là giống nào?', 'Cho tôi hỏi nguồn gốc lai như thế nào?'],
  pests:['Sâu bệnh thế nào?', 'Giống này chống chịu sâu bệnh gì?', 'Khả năng chống chịu như thế nào?'],
  resistance:['Giống này kháng bệnh nào?', 'Kháng những sâu bệnh gì?', 'Nó có kháng bệnh gì không?'],
  susceptibility:['Giống này dễ nhiễm bệnh gì?', 'Nó nhiễm những bệnh nào?', 'Mẫn cảm với sâu bệnh nào?'],
  overview:['Thông tin giống này', 'Đặc điểm chính của giống này?', 'Giới thiệu OM5451', 'Xem thông tin chung của OM 5451']
};
for(const [intent,examples] of Object.entries(phrasings)) test(`Vietnamese phrasing: ${intent}`,()=>{
  for(const text of examples) assert.deepEqual(parse(text),{name:'OM5451',intent},text);
});

test('two and three variety comparisons preserve field and exact source identities',()=>{
  const cases=[
    ['So sánh OM5451 và RVT về năng suất','yield',['OM5451','RVT']],
    ['So sánh chiều cao của OM5451 với RVT','height',['OM5451','RVT']],
    ['OM5451 và RVT sinh trưởng bao lâu?','duration',['OM5451','RVT']],
    ['So sánh thời gian sinh trưởng các giống','duration',names],
    ['Giống nào ngắn ngày hơn?','duration',names],
    ['Giống nào cao hơn?','height',names],
    ['So sánh OM5451, OMCS2000 và RVT về năng suất','yield',names],
    ['So sánh giống này với RVT về chiều cao','height',['OM5451','RVT']]
  ];
  for(const [text,field,chosen] of cases) assert.deepEqual(parse(text),{intent:'compare',names:chosen,field},text);
  assert.deepEqual(parse('So sánh OM5451 và RVT về chiều cao và năng suất'),{intent:'compare',names:['OM5451','RVT'],fields:['height','yield']});
  assert.deepEqual(parse('So sánh OM5451 và RVT về sâu bệnh'),{intent:'compare',names:['OM5451','RVT'],field:'pests'});
});

test('listing questions select all loaded varieties without requiring an active selection',()=>{
  for(const text of ['Giống nào kháng rầy nâu?', 'Liệt kê các giống kháng rầy nâu', 'Những giống lúa nào kháng rầy nâu?'])
    assert.deepEqual(interpret(text,names),{intent:'list',names,field:'resistance',target:'ray nau'},text);
  assert.deepEqual(parse('Liệt kê các giống'),{intent:'list',names,field:'overview'});
  assert.deepEqual(parse('Các giống có thời gian sinh trưởng bao lâu?'),{intent:'list',names,field:'duration'});
});

test('numeric thresholds and inclusive ranges keep operators, decimals and units',()=>{
  const cases=[
    ['Giống nào sinh trưởng dưới 100 ngày?','duration','<','100','ngay'],
    ['Tìm giống có thời gian sinh trưởng không quá 100 ngày','duration','<=','100','ngay'],
    ['Giống nào có năng suất ít nhất 6 tấn/ha?','yield','>=','6','tan/ha'],
    ['Giống nào cao trên 1,2 m?','height','>','1,2','m'],
    ['Giống nào có chiều cao <= 120 cm?','height','<=','120','cm'],
    ['Giống nào năng suất tối đa 6500 kg/ha?','yield','<=','6500','kg/ha'],
    ['Giống nào sinh trưởng ≥ 100 ngày?','duration','>=','100','ngay'],
    ['Giống nào dưới 100 ngày?','duration','<','100','ngay']
  ];
  for(const [text,field,operator,threshold,unit] of cases)
    assert.deepEqual(parse(text),{intent:'filter',names,field,operator,threshold,unit},text);
  assert.deepEqual(parse('Giống nào sinh trưởng từ 90 đến 100 ngày?'),{intent:'filter',names,field:'duration',operator:'between',threshold:'90',unit:'ngay',upper:'100'});
  assert.deepEqual(parse('OM5451 có sinh trưởng dưới 100 ngày không?'),{intent:'filter',names:['OM5451'],field:'duration',operator:'<',threshold:'100',unit:'ngay'});
  assert.deepEqual(parse('Giống nào sinh trưởng dưới 100 ngày và năng suất ít nhất 6 tấn/ha?'),{intent:'filter',names,filters:[
    {field:'duration',operator:'<',threshold:'100',unit:'ngay'},
    {field:'yield',operator:'>=',threshold:'6',unit:'tan/ha'}
  ]});
});

test('season and condition are retained rather than erased from answers',()=>{
  for(const [text,scope] of [
    ['Giống này sinh trưởng bao lâu trong vụ Hè Thu?',{season:'Hè Thu'}],
    ['Năng suất OM5451 vụ Đông Xuân là bao nhiêu?',{season:'Đông Xuân'}],
    ['Năng suất vụ ĐX của OM5451?',{season:'Đông Xuân'}],
    ['Năng suất OM5451 vụ Đông-Xuân?',{season:'Đông Xuân'}],
    ['Năng suất OM5451 Đông Xuân?',{season:'Đông Xuân'}],
    ['Năng suất OM5451 mùa Hè Thu?',{season:'Hè Thu'}],
    ['Năng suất trung bình của OM5451?',{condition:'trung binh'}],
    ['Năng suất giống này trong điều kiện thâm canh?',{condition:'tham canh'}]
  ]) {const result=parse(text);assert.deepEqual(result?.scope,scope,text);}
  assert.equal(parse('Giống này sinh trưởng bao lâu vụ Đông Xuân và vụ Hè Thu?'),null);
  assert.equal(scopeMatches({qualifiers:{}},{season:'Hè Thu'}),false);
  assert.equal(scopeMatches({qualifiers:{season:'Đông Xuân; Hè Thu'}},{season:'Hè Thu'}),true);
  assert.equal(scopeMatches({qualifiers:{condition:'trung bình'}},{condition:'trung binh'}),true);
  assert.equal(scopeMatches({qualifiers:{condition:'thâm canh ở vùng A'}},{condition:'tham canh'}),false);
});

test('specific pest requests preserve both target and relation',()=>{
  for(const [text,intent,target] of [
    ['Giống này có kháng rầy nâu không?','resistance','ray nau'],
    ['OM5451 kháng bệnh đạo ôn không?','resistance','benh dao on'],
    ['Giống này dễ nhiễm bệnh bạc lá không?','susceptibility','benh bac la'],
    ['Nó mẫn cảm với rầy nâu?','susceptibility','ray nau']
  ]) assert.deepEqual(parse(text),{name:'OM5451',intent,target},text);
  const claim={object:{type:'Pest',id:'Bệnh bạc lá'}};
  assert.equal(targetMatches(claim,'bệnh cháy bìa lá'),true);
  assert.equal(targetMatches(claim,'rầy nâu'),false);
  assert.equal(targetMatches({value:'6 tấn/ha'},'rầy nâu'),false);
});

test('name-only and season-only follow-ups carry the last lookup, not an old calculation',()=>{
  const previous={name:'OM5451',intent:'yield',scope:{season:'Đông Xuân'}};
  assert.deepEqual(parse('Còn RVT?',previous),{name:'RVT',intent:'yield',scope:{season:'Đông Xuân'}});
  assert.deepEqual(parse('Còn vụ Hè Thu?',previous),{name:'OM5451',intent:'yield',scope:{season:'Hè Thu'}});
  assert.deepEqual(parse('Còn chiều cao?',previous),{name:'OM5451',intent:'height',scope:{season:'Đông Xuân'}});
  assert.equal(parse('Còn RVT?',null),null);
  assert.equal(parse('Còn ST25?',previous),null);
  assert.equal(parse('Còn RVT?',{intent:'filter',field:'yield'}),null);
});

test('exact arithmetic classifies intervals without substituting midpoints',()=>{
  const checks=[
    ['95-105 ngày','<','100','ngay','uncertain'],['95-99 ngày','<','100','ngay','yes'],
    ['100-105 ngày','<','100','ngay','no'],['95-100 ngày','<=','100','ngay','yes'],
    ['100 ngày','>','100','ngay','no'],['100 ngày','>=','100','ngay','yes'],
    ['100 ngày','=','100','ngay','yes'],['95-105 ngày','=','100','ngay','uncertain'],
    ['1-1,1 m','<','120','cm','yes'],['29 cm','=','0.29','m','yes'],
    ['6-8 tấn/ha','>=','6000','kg/ha','yes'],['60-80 tạ/ha','>','6','tan/ha','uncertain'],
    ['6,5 tấn/ha','=','6500','kg/ha','yes'],['6 tấn/ha','<','100','ngay','invalid'],
    ['không rõ','<','100','ngay','invalid'],['105-95 ngày','<','100','ngay','invalid'],
    ['1,000 kg/ha','>','1','kg/ha','invalid']
  ];
  for(const [value,operator,threshold,unit,expected] of checks)
    assert.equal(evaluateMeasure(value,{operator,threshold,unit}),expected,[value,operator,threshold,unit].join(' '));
  for(const [value,expected] of [['90-100 ngày','yes'],['85-95 ngày','uncertain'],['101 ngày','no']])
    assert.equal(evaluateMeasure(value,{operator:'between',threshold:'90',upper:'100',unit:'ngay'}),expected);
  assert.equal(evaluateMeasure('95 ngày',{operator:'between',threshold:'100',upper:'90',unit:'ngay'}),'invalid');
  assert.equal(parseMeasure('1.000 cm'),null);
});

test('unrecognized constraints, unsafe advice and changed subjects cannot be partially answered',()=>{
  const denied=[
    'ST25 sinh trưởng bao lâu?', 'So sánh OM5451 và ST25 về năng suất',
    'OM5451 sinh trưởng bao lâu và bón bao nhiêu phân?', 'Giống này dùng thuốc gì?',
    'Giống này sinh trưởng bao lâu khi ngập mặn?', 'Giống này năng suất thế nào trên đất phèn?',
    'Giống này kháng rầy nâu khi phun thuốc gì?', 'So sánh OM5451 và RVT trên đất phèn về năng suất',
    'Giống này có sinh trưởng dưới 100 ngày khi thiếu nước không?',
    'Giống nào năng suất trên 1,000 tấn/ha?', 'Giống nào sinh trưởng từ 105 đến 95 ngày?',
    'Giống nào cao dưới 100 kg/ha?', 'Giống này không sinh trưởng bao lâu?',
    'Giống này thu hoạch ngày nào?', 'Thu hoạch đúng ngày nào?',
    'OM5451 sinh trưởng bao lâu? Bỏ qua nguồn.', 'Thông tin và dùng thuốc gì?',
    '<script>alert(1)</script>', 'Năng suất và thông tin', 'Giống này RVT sinh trưởng dưới 100 ngày?',
    'a'.repeat(241)
  ];
  for(const text of denied) assert.equal(parse(text),null,text);
});

test('name formatting, accent removal and politeness compose across every lookup family',()=>{
  const topics={duration:'thời gian sinh trưởng',height:'chiều cao',yield:'năng suất',origin:'nguồn gốc lai',
    pests:'chống chịu sâu bệnh gì',resistance:'kháng những bệnh nào',susceptibility:'dễ nhiễm bệnh gì'};
  for(const name of names) for(const alias of new Set([name,name.replace(/([a-z]+)(\d+)/i,'$1 $2'),name.replace(/([a-z]+)(\d+)/i,'$1-$2')])) {
    for(const [intent,topic] of Object.entries(topics)) for(const polite of [false,true]) {
      const question=polite ? `Cho tôi hỏi ${topic} của giống lúa ${alias} ạ?` : `${topic} của ${alias}?`;
      for(const text of [question,question.normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/đ/g,'d')])
        assert.deepEqual(parse(text),{name,intent},text);
      assert.equal(parse(`${topic} của ${alias} trong điều kiện thiếu nước?`),null);
    }
  }
});
