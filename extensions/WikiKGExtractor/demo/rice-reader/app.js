/* Deterministic source display. No generation, network, storage or review writes. */
"use strict";
const {normalize, interpret, scopeMatches, targetMatches, evaluateMeasure} = typeof module !== "undefined" ? require("./questions.js") : RiceQuestions;
const LABELS = {
  growth_duration: "Thời gian sinh trưởng", plant_height: "Chiều cao cây",
  yield_amount: "Năng suất", RESISTANT_TO: "Chống chịu",
  SUSCEPTIBLE_TO: "Nhiễm", crossbred_from: "Nguồn gốc lai",
  HAS_VARIETY: "Có giống", AFFECTED_BY: "Bị ảnh hưởng bởi",
  family: "Họ thực vật", genus: "Chi", kingdom: "Giới", taxon_order: "Bộ"
};
const TOPICS = {duration:"Thời gian sinh trưởng", height:"Chiều cao", yield:"Năng suất", pests:"Sâu bệnh", origin:"Nguồn gốc lai", resistance:"Khả năng chống chịu", susceptibility:"Sâu bệnh dễ nhiễm"};
const GROUPS = {
  duration: ["growth_duration"], height: ["plant_height"], yield: ["yield_amount"],
  pests: ["RESISTANT_TO", "SUSCEPTIBLE_TO"], origin: ["crossbred_from"],
  resistance: ["RESISTANT_TO"], susceptibility: ["SUSCEPTIBLE_TO"],
  overview: ["growth_duration", "plant_height", "yield_amount", "crossbred_from", "RESISTANT_TO", "SUSCEPTIBLE_TO"],
  taxonomy: ["family", "genus", "kingdom", "taxon_order"]
};
function questions(name) {
  return [
    ["duration", `${name} sinh trưởng bao nhiêu ngày?`],
    ["height", `${name} cao bao nhiêu?`],
    ["yield", `Năng suất ${name} là bao nhiêu?`],
    ["pests", `${name} chống chịu sâu bệnh gì?`],
    ["origin", `${name} có nguồn gốc lai như thế nào?`]
  ];
}
function selectClaims(data, name, intent) {
  const predicates = GROUPS[intent] || [];
  return data.claims.filter(c => c.subject.type === "Variety" && c.subject.id === name && predicates.includes(c.predicate))
    .sort((a,b) => predicates.indexOf(a.predicate) - predicates.indexOf(b.predicate));
}
if (typeof module !== "undefined") module.exports = {normalize, questions, interpret, selectClaims};

if (typeof document !== "undefined") {
  const data = JSON.parse(document.getElementById("demo-data").textContent);
  const pages = new Map(data.pages.map(p => [p.page_id, p]));
  const varieties = data.pages.filter(p => p.kind === "variety").map(p => p.title.replace(/^Lúa /, ""));
  let selected = varieties[0];
  let previous = null;
  const $ = id => document.getElementById(id);
  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
  }
  function button(text, action, className="text-button") {
    const element = node("button", text, className);
    element.type = "button";
    element.addEventListener("click", action);
    return element;
  }
  function qualifiers(claim) {
    const labels = {season:"Vụ", condition:"Điều kiện", level:"Mức độ"};
    return Object.entries(claim.qualifiers).map(([key,value]) => `${labels[key] || key}: ${value}`).join(" · ");
  }
  function showSource(claim) {
    const body = $("source-body");
    body.replaceChildren();
    $("source-title").textContent = "Nguồn WikiCrop";
    const code = claim.object ? `Mã quan hệ: ${claim.predicate}` : `Mã thuộc tính: ${claim.predicate}`;
    body.append(node("p", "Đang chờ duyệt · Chưa xác nhận tính đúng đắn nông học", "muted"),
      node("h3", "Từ đoạn nguồn đến đồ thị"),
      node("p", claim.object
        ? `${claim.subject.id} → ${LABELS[claim.predicate] || claim.predicate} → ${claim.object.id}`
        : `${claim.subject.id} · ${LABELS[claim.predicate] || claim.predicate}: ${claim.value}`),
      node("p", code, "identity"),
      node("p", claim.object ? "Bộ quy tắc nhận diện chủ thể, quan hệ và đối tượng dưới đây; cạnh nối hai nút tương ứng." : "Bộ quy tắc nhận diện giá trị dưới đây; giá trị được lưu là thuộc tính của chủ thể, không phải cạnh.", "muted"),
      node("p", qualifiers(claim), "qualifier"));
    for (const evidence of claim.evidence) {
      const page = pages.get(evidence.page_id);
      body.append(node("h3", page.title), node("p", `Phiên bản ${page.revision_id}`, "identity"));
      body.append(node("blockquote", evidence.supporting_span));
      const details = node("details");
      details.append(node("summary", "Xem trong bài gốc"));
      const pre = node("pre");
      const start = evidence.source_offset_start;
      const end = evidence.source_offset_end;
      // Worker offsets are Unicode codepoints, not JS UTF-16 code units.
      const chars = Array.from(page.text);
      pre.append(document.createTextNode(chars.slice(0,start).join("")),
        node("mark", chars.slice(start,end).join("")), document.createTextNode(chars.slice(end).join("")));
      details.append(pre);
      details.addEventListener("toggle", () => {
        if (!details.open) return;
        const dialog=$("source-dialog");
        const overflow=pre.getBoundingClientRect().bottom-dialog.getBoundingClientRect().bottom+24;
        if(overflow>0) dialog.scrollTop+=overflow;
        const mark=pre.querySelector("mark");
        const passage=mark.getBoundingClientRect(), article=pre.getBoundingClientRect();
        // Center the passage inside the article after fitting it into the dialog.
        pre.scrollTop += passage.top - article.top - (pre.clientHeight - passage.height) / 2;
      });
      body.append(details);
      const link = node("a", "Mở bài WikiCrop trên mạng");
      link.href = page.url; link.target = "_blank"; link.rel = "noopener noreferrer";
      body.append(link);
      const technical = node("details");
      technical.append(node("summary", "Chi tiết trích xuất"),
        node("p", `page ID ${page.page_id} · revision ${page.revision_id} · SHA-256 ${page.content_hash}`, "identity"),
        node("p", `Unicode offset [${start}, ${end}) · claim ID ${claim.claim_id}`, "identity"));
      body.append(technical);
    }
    $("source-dialog").showModal();
  }
  function showPage(page) {
    $("source-body").replaceChildren(node("h3",page.title),node("p",`Phiên bản ${page.revision_id}`,"identity"),node("pre",page.text));
    $("source-dialog").showModal();
  }
  function fact(claim, showLabel) {
    const row = node("div", undefined, "fact");
    if (showLabel) row.append(node("p", LABELS[claim.predicate] || claim.predicate, "fact-label"));
    row.append(node("p", claim.value || claim.object.id, "fact-value"));
    const context = qualifiers(claim);
    if (context) row.append(node("p", context, "qualifier"));
    row.append(button("Xem nguồn WikiCrop", () => showSource(claim)));
    return row;
  }
  function emptyBlock(title, text) {
    const section = node("div",undefined,"empty");
    section.append(node("h3",title),node("p",text));
    return section;
  }
  function empty(title, text) {
    $("answer").replaceChildren(emptyBlock(title,text));
  }
  function answerBlock(name, intent, showMissingTopic, request={}) {
    const claims = selectClaims(data, name, intent).filter(c=>scopeMatches(c,request.scope) &&
      (!request.target || !["pests","resistance","susceptibility"].includes(intent) || targetMatches(c,request.target)));
    if (!claims.length) {
      const section = emptyBlock("Chưa có thông tin trích xuất cho mục này", "Mở bài gốc để kiểm tra.");
      if (showMissingTopic) section.prepend(node("p",TOPICS[intent],"fact-label"));
      const label=requestLabel(request);
      if (label) section.append(node("p", label, "muted"));
      const page = data.pages.find(p => p.title === `Lúa ${name}`);
      if (page) section.append(button("Xem bài gốc",()=>showPage(page)));
      return section;
    }
    const section = node("div",undefined,"result");
    if (intent !== "overview") section.append(node("h3", TOPICS[intent] || "Thông tin"));
    const label=requestLabel(request);
    if (label) section.append(node("p",label,"muted"));
    for (const claim of claims) section.append(fact(claim, ["overview", "pests", "resistance", "susceptibility"].includes(intent)));
    return section;
  }
  function requestLabel(request) {
    const target=request.target && data.claims.find(c=>targetMatches(c,request.target))?.object?.id;
    const condition={"tham canh":"Thâm canh","trung binh":"Trung bình","ly thuyet":"Lý thuyết"}[request.scope?.condition] || request.scope?.condition;
    return [target, request.scope?.season && "Vụ " + request.scope.season, condition].filter(Boolean).join(" · ");
  }
  function answer(name, intent, request={}) {
    const intents = Array.isArray(intent) ? intent : [intent];
    const blocks = intents.map(key=>answerBlock(name,key,intents.length > 1,request));
    $("answer").replaceChildren(...blocks);
    previous = {name, ...(intents.length===1 ? {intent:intents[0]} : {intents}), ...request};
  }
  function navigation() {
    const focusedName = $("varieties").contains(document.activeElement) ? document.activeElement.textContent : null;
    const filter = normalize($("variety-search").value).replace(/[\s-]/g,"");
    const visible = varieties.filter(name=>normalize(name).replace(/[\s-]/g,"").includes(filter));
    $("varieties").replaceChildren(...visible.map(name=>{
      const b = button(name,()=>choose(name),"");
      b.setAttribute("aria-pressed",String(selected===name));return b;
    }));
    if (!visible.length) $("varieties").append(node("p","Không tìm thấy giống này.","muted"));
    if (focusedName) Array.from($("varieties").querySelectorAll("button")).find(b=>b.textContent===focusedName)?.focus();
  }
  function choose(name) {
    selected = name;
    $("selected-title").textContent = `Lúa ${name}`;
    $("question").value = "";
    $("question").placeholder = `${name} sinh trưởng bao nhiêu ngày?`;
    if (!normalize(name).replace(/[\s-]/g,"").includes(normalize($("variety-search").value).replace(/[\s-]/g,""))) $("variety-search").value = "";
    $("suggestions").replaceChildren(...questions(name).map(([intent,text])=>button(TOPICS[intent],()=>{
      $("question").value=text;answer(name,intent);
    })));
    navigation();answer(name,"overview");
  }
  function comparisonBlock(request) {
    const section = node("div",undefined,"result");
    section.append(node("h3",TOPICS[request.field] || "Thông tin"));
    if(request.scope) section.append(node("p",requestLabel(request),"muted"));
    const wrap=node("div",undefined,"table-wrap");const table=node("table");
    const head=node("tr");
    const columns=request.intent==="filter" ? ["Giống","Thông tin từ bài viết","Kết quả","Nguồn"] : ["Giống","Thông tin từ bài viết","Nguồn"];
    for(const text of columns) {const th=node("th",text);th.scope="col";head.append(th);}
    const thead=node("thead");thead.append(head);table.append(thead);
    const tbody=node("tbody");
    const unit={ngay:"ngày",day:"ngày",days:"ngày",met:"m","tan/ha":"tấn/ha","tan tren ha":"tấn/ha","tan moi ha":"tấn/ha","ta/ha":"tạ/ha"}[request.unit] || request.unit;
    if(request.intent==="filter") section.append(node("p",request.operator==="between" ? `Điều kiện: từ ${request.threshold} đến ${request.upper} ${unit}` : `Điều kiện: ${request.operator} ${request.threshold} ${unit}`,"muted"));
    for (const name of request.names) {
      const claims=selectClaims(data,name,request.field).filter(c=>scopeMatches(c,request.scope) && (!request.target || targetMatches(c,request.target)));
      if(!claims.length){const tr=node("tr");tr.append(node("td",name),node("td","Chưa có thông tin cho yêu cầu này"));if(request.intent==="filter")tr.append(node("td","Chưa xác định"));const source=node("td");const page=data.pages.find(p=>p.title===`Lúa ${name}`);source.append(button("Xem bài gốc",()=>showPage(page)));tr.append(source);tbody.append(tr);}
      for(const claim of claims){
        const tr=node("tr"), value=node("td",claim.value || claim.object.id), source=node("td");
        if(claim.object || request.field==="overview") value.prepend(node("p",LABELS[claim.predicate],"muted"));
        value.append(node("p",qualifiers(claim),"muted"));source.append(button("Xem nguồn",()=>showSource(claim)));tr.append(node("td",name),value);
        if(request.intent==="filter") {const verdict=evaluateMeasure(claim.value,request);tr.append(node("td",{yes:"Cả khoảng đều đạt",no:"Cả khoảng đều không đạt",uncertain:"Chưa thể kết luận cho cả khoảng",invalid:"Chưa đủ số liệu để so sánh"}[verdict]));}
        tr.append(source);tbody.append(tr);
      }
    }
    table.append(tbody);wrap.append(table);section.append(wrap);return section;
  }
  function compare(request={intent:"compare", names:varieties, field:"duration"}) {
    $("selected-title").textContent=request.intent==="filter" ? (request.filters ? "Kiểm tra từng điều kiện" : "Kiểm tra điều kiện") : request.intent==="list" ? "Các giống đang có dữ liệu" : "So sánh giống lúa";
    const requests=request.filters ? request.filters.map(filter=>({...request,...filter})) : (request.fields || [request.field]).map(field=>({...request,field}));
    const blocks=requests.map(comparisonBlock);
    if(requests.some(item=>["duration","height","yield"].includes(item.field))) blocks.unshift(node("p","Các số liệu có thể thuộc vụ mùa hoặc điều kiện khác nhau.","muted"));
    $("answer").replaceChildren(...blocks);
  }
  $("question-form").addEventListener("submit",event=>{
    event.preventDefault();const parsed=interpret($("question").value,varieties,selected,previous);
    if(!parsed){
      const codes=$("question").value.match(/\b(?:OMCS|OM|ST|IR|VNR|SR)[\s-]*\d+\b/gi) || [];
      const missing=codes.find(code=>!varieties.some(name=>normalize(name).replace(/[\s-]/g,"")===normalize(code).replace(/[\s-]/g,"")));
      if(missing) empty(`Chưa có dữ liệu cho ${missing.toUpperCase().replace(/[\s-]/g,"")}`,`Có thể tra cứu các giống: ${varieties.join(", ")}.`);
      else empty("Chưa hỗ trợ câu hỏi này", "Chọn một mục bên trên để tra cứu.");
      return;
    }
    const text=$("question").value;
    if(["compare","filter","list"].includes(parsed.intent)) {compare(parsed);previous=null;return;}
    choose(parsed.name);$("question").value=text;answer(parsed.name,parsed.intents || parsed.intent,{...(parsed.scope && {scope:parsed.scope}),...(parsed.target && {target:parsed.target})});
  });
  $("variety-search").addEventListener("input",navigation);
  $("compare").addEventListener("click",()=>{compare();previous=null;});
  $("root").addEventListener("click",()=>showPage(data.pages.find(p=>p.title==="Lúa")));
  $("close-source").addEventListener("click",()=>$("source-dialog").close());
  const method=$("method");
  const list=node("ol");
  for (const text of [
    "Đọc các bài đã chọn trong bản sao dữ liệu SQL. Giữ lại page ID, revision và SHA-256 để đối chiếu nguồn.",
    `Bộ quy tắc trích xuất ${data.extractor_version} tìm các trường thông tin, số đo, đơn vị và quan hệ trong bài. Kết quả giữ nguyên khoảng giá trị, vụ mùa và điều kiện đi kèm.`,
    "Mỗi kết quả đều gắn với một đoạn trích trong bài gốc. Vị trí ký tự Unicode và SHA-256 dùng để kiểm tra đoạn trích. Có thể xem claim ID và định danh nguồn trong Chi tiết trích xuất."
  ]) list.append(node("li",text));
  method.append(list);
  const linkage=node("ul");for(const row of data.linkage)linkage.append(node("li",`${row.title}: ${row.linked_from_root ? "có liên kết từ bài Lúa" : "chưa thấy liên kết từ bài Lúa"}.`));method.append(linkage);
  choose(selected);
  RiceGraph.mount(data, showSource, LABELS, qualifiers);
}
