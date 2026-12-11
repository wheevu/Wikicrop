/* A view of the existing candidate document, not a second extractor or graph store. */
"use strict";
const RiceGraph = (() => {
  const TYPES = {Crop:"Cây trồng", Variety:"Giống", Pest:"Sâu bệnh"};
  const RELATIONS = {HAS_VARIETY:"Có giống", RESISTANT_TO:"Chống chịu", SUSCEPTIBLE_TO:"Nhiễm", AFFECTED_BY:"Bị ảnh hưởng bởi"};
  const key = entity => JSON.stringify([entity.type, entity.id]);
  function model(data) {
    const nodes = new Map(), edges = [];
    function add(entity) {
      const id = key(entity);
      if (!nodes.has(id)) nodes.set(id, {key:id, entity, properties:[]});
      return nodes.get(id);
    }
    for (const page of data.pages) add({type:page.kind === "variety" ? "Variety" : "Crop", id:page.title.replace(/^Lúa /, "")});
    for (const claim of data.claims) {
      const subject = add(claim.subject);
      if (claim.object) edges.push({from:subject.key, to:add(claim.object).key, claim});
      else subject.properties.push(claim);
    }
    return {nodes:[...nodes.values()].sort((a,b)=>a.key.localeCompare(b.key,"vi")), edges};
  }
  function mount(data, showSource, labels, context) {
    const graph = model(data), $ = id => document.getElementById(id);
    const byKey = new Map(graph.nodes.map(n=>[n.key,n]));
    const svg = $("graph-map"), pane = $("graph-detail");
    function el(tag, text, className) {
      const e = document.createElement(tag);
      if (text !== undefined) e.textContent = text;
      if (className) e.className = className;
      return e;
    }
    function action(text, fn) {
      const b = el("button",text,"text-button"); b.type="button"; b.addEventListener("click",fn); return b;
    }
    function se(tag, attrs, text) {
      const e = document.createElementNS("http://www.w3.org/2000/svg",tag);
      for (const [k,v] of Object.entries(attrs)) e.setAttribute(k,v);
      if (text !== undefined) e.textContent=text;
      return e;
    }
    function activate(e, fn) {
      e.addEventListener("click",fn);
      e.addEventListener("keydown",event=>{if (["Enter"," "].includes(event.key)) {event.preventDefault();fn();}});
    }
    const columns = ["Crop","Variety","Pest"];
    const groups = columns.map(type=>graph.nodes.filter(n=>n.entity.type===type));
    const height = Math.max(360, ...groups.map(g=>g.length*66+80));
    const positions = new Map();
    groups.forEach((group,col)=>group.forEach((n,i)=>positions.set(n.key,{x:110+col*280,y:70+(i+0.5)*(height-100)/group.length})));
    svg.setAttribute("viewBox",`0 0 800 ${height}`);
    const defs = se("defs",{}), marker = se("marker",{id:"graph-arrow",viewBox:"0 0 10 10",refX:9,refY:5,markerWidth:6,markerHeight:6,orient:"auto-start-reverse"});
    marker.append(se("path",{d:"M 0 0 L 10 5 L 0 10 z",fill:"#63756a"}));defs.append(marker);svg.append(defs);
    columns.forEach((type,col)=>svg.append(se("text",{x:110+col*280,y:25,"text-anchor":"middle",class:"graph-column"},TYPES[type])));
    const columnOf=new Map(graph.nodes.map(n=>[n.key,columns.indexOf(n.entity.type)]));
    // An edge that skips a column still connects the same two claims; the detour only keeps it clear of that column's node band.
    const varietyYs=graph.nodes.filter(n=>n.entity.type==="Variety").map(n=>positions.get(n.key).y);
    const bandTop=(varietyYs.length ? Math.min(...varietyYs) : 0)-23;
    const bandBottom=(varietyYs.length ? Math.max(...varietyYs) : 0)+23;
    const crossY=new Map(), over=[], under=[];
    let alternate=true;
    for(const edge of graph.edges) {
      const from=positions.get(edge.from),to=positions.get(edge.to);
      if(Math.abs(columnOf.get(edge.to)-columnOf.get(edge.from))!==2) continue;
      const above=to.y===from.y ? (alternate=!alternate) : to.y<from.y;
      (above ? over : under).push({edge,y:to.y});
    }
    const spread=(list,start,end)=>list.forEach((item,i)=>crossY.set(item.edge,list.length===1 ? start : start+i*(end-start)/(list.length-1)));
    spread(over.sort((a,b)=>a.y-b.y),32,Math.max(32,bandTop-12));
    spread(under.sort((a,b)=>b.y-a.y),Math.min(height-32,bandBottom+12),height-32);
    const edgeElements=[];
    graph.edges.forEach((edge,i)=>{
      const from=positions.get(edge.from),to=positions.get(edge.to);
      // Alternate lanes keep parallel predicates visible without changing topology.
      const siblings=graph.edges.filter(e=>e.from===edge.from && e.to===edge.to);
      const lane=siblings.indexOf(edge)-(siblings.length-1)/2;
      const x1=from.x+76,x2=to.x-82,mid=(x1+x2)/2, bend=lane*36;
      const route=crossY.get(edge);
      const d=route===undefined ? `M ${x1} ${from.y} C ${mid} ${from.y+bend}, ${mid} ${to.y+bend}, ${x2} ${to.y}`
        : `M ${x1} ${from.y} C ${x1+46} ${from.y}, ${x1+46} ${route}, ${x1+70} ${route} L ${x2-56} ${route} C ${x2-24} ${route}, ${x2-24} ${to.y}, ${x2} ${to.y}`;
      const attrs={d,class:"graph-edge","marker-end":"url(#graph-arrow)",tabindex:0,role:"button","aria-label":`${edge.claim.subject.id} → ${RELATIONS[edge.claim.predicate] || edge.claim.predicate} → ${edge.claim.object.id}`,"data-claim-id":edge.claim.claim_id};
      if(route!==undefined) attrs["data-cross"]="true";
      const path=se("path",attrs);
      path.append(se("title",{},`${i+1}. ${edge.claim.predicate} · Đang chờ duyệt`));
      activate(path,()=>showSource(edge.claim));svg.append(path);edgeElements.push({edge,path});
    });
    const nodeElements=[];
    for (const n of graph.nodes) {
      const p=positions.get(n.key),g=se("g",{class:`graph-node graph-${n.entity.type}`,tabindex:0,role:"button","aria-label":`${TYPES[n.entity.type]}: ${n.entity.id}`,"aria-pressed":"false"});
      g.append(se("rect",{x:p.x-76,y:p.y-23,width:152,height:46,rx:3}));
      // Keep long identifiers accessible in full, and wrap their visible label.
      const words=n.entity.id.split(" "),lines=[""];
      for(const word of words) {if((lines.at(-1)+word).length>18 && lines.length<2) lines.push("");lines[lines.length-1]+=(lines.at(-1)?" ":"")+word;}
      const text=se("text",{x:p.x,y:p.y-(lines.length-1)*8+5,"text-anchor":"middle"});
      lines.forEach((line,i)=>text.append(se("tspan",{x:p.x,dy:i?16:0},line)));
      g.append(text);activate(g,()=>select(n.key));svg.append(g);nodeElements.push({n,g});
    }
    function select(id) {
      const chosen=byKey.get(id), edges=graph.edges.filter(e=>!chosen || e.from===id || e.to===id);
      const connected=new Set(edges.flatMap(e=>[e.from,e.to]));
      for(const {n,g} of nodeElements) {g.setAttribute("aria-pressed",String(n.key===id));g.classList.toggle("graph-muted",!!chosen && n.key!==id && !connected.has(n.key));}
      for(const {edge,path} of edgeElements) path.classList.toggle("graph-muted",!!chosen && edge.from!==id && edge.to!==id);
      $("graph-selection").textContent=chosen ? `Đang chọn: ${chosen.entity.id} · ${edges.length} quan hệ liên kết` : `Đang xem toàn bộ đồ thị · ${edges.length} quan hệ`;
      pane.replaceChildren(el("h3",chosen ? chosen.entity.id : "Toàn bộ đồ thị"),el("p",`${edges.length} quan hệ · Đang chờ duyệt`,"muted"));
      pane.scrollTop=0;
      const properties=chosen ? chosen.properties : graph.nodes.flatMap(n=>n.properties);
      if (properties.length) {
        pane.append(el("h4","Thuộc tính"));
        for(const claim of properties) {
          const row=el("div",undefined,"graph-record");
          row.dataset.claimId=claim.claim_id;
          row.append(el("p",`${chosen ? "" : claim.subject.id+" · "}${labels[claim.predicate] || claim.predicate}: ${claim.value}`),el("p",context(claim),"qualifier"),action("Nguồn thuộc tính",()=>showSource(claim)));pane.append(row);
        }
      }
      pane.append(el("h4","Các quan hệ liên kết"));
      if(!edges.length) pane.append(el("p","Chưa có quan hệ trích xuất cho nút này. Không có cạnh không có nghĩa là không có quan hệ trong thực tế.","muted"));
      const sorted=[...edges].sort((a,b)=>(a.claim.predicate!=="HAS_VARIETY")-(b.claim.predicate!=="HAS_VARIETY"));
      for(const edge of sorted) {
        const c=edge.claim,row=el("div",undefined,"graph-record");row.dataset.claimId=c.claim_id;
        const subject=action(c.subject.id,()=>select(edge.from)),object=action(c.object.id,()=>select(edge.to));
        subject.setAttribute("aria-label",`Xem nút ${c.subject.id}`);object.setAttribute("aria-label",`Xem nút ${c.object.id}`);
        row.append(subject,el("span",` → ${RELATIONS[c.predicate] || c.predicate} → `),object,el("p",context(c),"qualifier"),action("Nguồn quan hệ",()=>showSource(c)));
        const code=el("small",c.predicate,"identity");row.append(code);pane.append(row);
      }
      if(chosen && !properties.length) pane.append(el("p","Chưa có thuộc tính trích xuất cho nút này.","muted"));
    }
    $("graph-summary").textContent=`${graph.nodes.length} nút · ${graph.edges.length} quan hệ · ${graph.nodes.reduce((sum,n)=>sum+n.properties.length,0)} thuộc tính · ${data.pages.length} bài nguồn`;
    const excluded=data.excluded_counts||{};
    const held=excluded.total ?? data.extraction_count-data.claims.length;
    const table=excluded.crop_table_row ? `, ${excluded.crop_table_row} dòng bảng so sánh giống` : "";
    const missing=excluded.missing_span ? `, ${excluded.missing_span} thiếu đoạn nguồn` : "";
    $("graph-coverage").textContent=`Hiển thị ${data.claims.length}/${data.extraction_count} ứng viên có bằng chứng khớp chủ thể, đối tượng và qualifier; ${held} ứng viên bị giữ lại${table}${missing}. Bốn bài nguồn, tất cả đang chờ duyệt; chưa nạp vào Neo4j và không phải toàn bộ WikiCrop.`;
    $("graph-sources").replaceChildren(...data.pages.map(p=>el("li",`${p.title} · revision ${p.revision_id} · SHA-256 ${p.content_hash}`)));
    $("graph-reset").addEventListener("click",()=>select(null));
    select(key({type:"Crop",id:"Lúa"}));
    return graph;
  }
  return {model,mount,key};
})();
if (typeof module !== "undefined") module.exports=RiceGraph;
