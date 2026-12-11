const {test}=require('node:test');
const assert=require('node:assert/strict');
const {model,key}=require('./graph.js');
const crop={type:'Crop',id:'Lúa'},variety={type:'Variety',id:'Demo'},pest={type:'Pest',id:'Demo'};
const claim=(id,subject,predicate,object,value=null)=>({claim_id:id,subject,predicate,object,value,qualifiers:{season:'Đông Xuân'},review:{status:'pending'}});
test('every object claim becomes exactly one directed edge and scalars stay properties',()=>{
  const claims=[claim('a',crop,'HAS_VARIETY',variety),claim('b',variety,'RESISTANT_TO',pest),claim('c',variety,'SUSCEPTIBLE_TO',pest),claim('d',variety,'yield_amount',null,'6-8 tấn/ha'),claim('e',variety,'crossbred_from',null,'A / B')];
  const data={pages:[{kind:'crop',title:'Lúa'},{kind:'variety',title:'Lúa Demo'}],claims};
  const before=JSON.stringify(data),g=model(data);
  assert.equal(g.nodes.length,3);assert.equal(g.edges.length,3);
  assert.deepEqual(g.edges.map(e=>e.claim),claims.slice(0,3));
  assert.equal(g.edges[0].from,key(crop));assert.equal(g.edges[0].to,key(variety));
  assert.deepEqual(g.nodes.find(n=>n.key===key(variety)).properties,claims.slice(3));
  assert.notEqual(key(variety),key(pest));
  assert.equal(JSON.stringify(data),before);
});
test('no links, memberships or parent edges are invented from pages, linkage or text',()=>{
  const data={pages:[{kind:'crop',title:'Lúa'},{kind:'variety',title:'Lúa Demo'}],linkage:[{title:'Lúa Demo',linked_from_root:true}],claims:[]};
  const g=model(data);assert.equal(g.nodes.length,2);assert.deepEqual(g.edges,[]);
});
test('all qualifiers, separate observations and source references retain identity',()=>{
  const a=claim('a',variety,'yield_amount',null,'6 tấn/ha');
  const b={...a,claim_id:'b',qualifiers:{season:'Hè Thu'},evidence:[{supporting_span:'demo'}]};
  const g=model({pages:[],claims:[a,b]});
  assert.deepEqual(g.nodes[0].properties,[a,b]);assert.equal(g.nodes[0].properties[1],b);
});
