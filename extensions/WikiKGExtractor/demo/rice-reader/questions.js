/* Bounded Vietnamese query interpretation and exact interval comparisons.
 * This module selects existing evidence; it never supplies agricultural facts.
 */
"use strict";
const RiceQuestions = (() => {
  const fold = text => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g,"d").replace(/Đ/g,"D").toLowerCase();
  const normalize = text => fold(text).replace(/[?!]/g," ").replace(/\.(?!\d)/g," ").replace(/\s+/g," ").trim();
  const fields = {
    duration: /^(?:(?:co |thoi gian |chu ky |tgst )*(?:sinh truong|tgst)(?: la| mat| trong| keo dai| het)?(?: (?:khoang |tam )?(?:bao lau|bao nhieu(?: ngay)?|may ngay|the nao|nhu the nao))?|(?:mat|can) (?:bao nhieu|may) ngay de sinh truong|bao lau (?:thi )?sinh truong)$/,
    height: /^(?:(?:co )?chieu cao(?: cay)?(?: la| khoang| tam)?(?: bao nhieu(?: cm| m| met)?| the nao| nhu the nao)?|(?:cay )?cao (?:khoang |tam )?(?:bao nhieu|may)(?: cm| m| met)?)$/,
    yield: /^(?:(?:co |cho )?nang suat(?: la| dat| khoang)?(?: (?:bao nhieu|may)(?: tan(?:\/ha| tren ha| moi ha)?)?| the nao| nhu the nao)?|san luong (?:tren|moi) (?:ha|hecta)(?: la)?(?: bao nhieu(?: tan)?| the nao)?)$/,
    pests: /^(?:(?:co )?(?:kha nang )?chong chiu(?: duoc)?(?: sau benh| sau| benh)?(?: gi| nao| the nao| nhu the nao)?|sau benh(?: the nao| nhu the nao)?)$/,
    resistance: /^(?:co )?(?:khang|chong chiu)(?: duoc)?(?: nhung| cac)? (?:sau benh|sau|benh)(?: gi| nao)?(?: khong)?$/,
    susceptibility: /^(?:de |co |bi )?(?:nhiem|man cam voi)(?: nhung| cac)? (?:sau benh|sau|benh)(?: gi| nao)?(?: khong)?$/,
    origin: /^(?:(?:co )?nguon goc lai(?: la)?(?: gi| the nao| nhu the nao)?|(?:duoc )?lai tu (?:nhung )?(?:giong nao|dau)|to hop lai(?: la)?(?: gi| the nao)?|bo me(?: la)? (?:giong nao|gi))$/,
    overview: /^(?:(?:xem |cho biet )?(?:thong tin|dac diem)(?: chung| chinh| noi bat)?|gioi thieu)$/
  };
  const metricNames = {
    duration: /^(?:(?:co )?(?:thoi gian |chu ky )?sinh truong|tgst|ngan ngay|dai ngay)$/,
    height: /^(?:(?:co )?chieu cao(?: cay)?|cao)$/,
    yield: /^(?:(?:co |cho )?nang suat|san luong(?: moi ha| tren ha)?)$/
  };
  const listPrefix = /^(?:hay )?(?:(?:co |nhung |cac )?(?:giong lua nao|giong nao)|(?:liet ke|tim)(?: cac| nhung)? giong(?: lua)?|cac giong(?: lua)?|nhung giong(?: lua)?)\b/;
  const seasons = {"dong xuan":"Đông Xuân", "he thu":"Hè Thu", "thu dong":"Thu Đông", "mua":"Mùa", "dx":"Đông Xuân", "ht":"Hè Thu", "td":"Thu Đông"};
  const number = "(?:\\d+(?:[.,]\\d{1,6})?)";
  const units = "(?:ngay|days?|cm|met|m|tan(?:/ha| tren ha| moi ha)|ta/ha|kg/ha)";
  const operators = {"duoi":"<", "it hon":"<", "nho hon":"<", "ngan hon":"<", "thap hon":"<", "<":"<",
    "tren":">", "hon":">", "lon hon":">", "cao hon":">", ">":">",
    "khong qua":"<=", "toi da":"<=", "khong vuot qua":"<=", "<=":"<=", "≤":"<=",
    "it nhat":">=", "toi thieu":">=", "khong duoi":">=", ">=":">=", "≥":">=", "bang":"=", "=":"="};
  const opPattern = Object.keys(operators).sort((a,b)=>b.length-a.length).map(s=>s.replace(/[.*+?^${}()|[\]\\]/g,"\\$&")).join("|");

  function scopeFrom(text) {
    const scope = {};
    let invalid = false;
    text = text.replace(/\b(?:(?:trong|vao|o|cho|cua)\s+)?(?:(?:vu|mua)\s+)?(dong[ –—-]xuan|he[ –—-]thu|thu[ –—-]dong)\b|\b(?:(?:trong|vao|o|cho|cua)\s+)?vu\s+(mua|dx|ht|td)\b/g, (_,full,short)=>{
      const key=(full || short).replace(/[–—-]/g," ");
      if (scope.season && scope.season !== seasons[key]) invalid = true;
      scope.season = seasons[key]; return " ";
    });
    text = text.replace(/\b(?:(?:trong|voi)\s+(?:dieu kien|che do)\s+)?(tham canh|trung binh|ly thuyet)\b/g, (_,key)=>{
      if (scope.condition && scope.condition !== key) invalid = true;
      scope.condition = key; return " ";
    });
    return {text:normalize(text), scope, invalid};
  }
  function scopeMatches(claim, scope={}) {
    return Object.entries(scope).every(([key,value]) => String(claim.qualifiers?.[key] || "")
      .split(/;/).map(normalize).includes(normalize(value)));
  }
  function pestKey(text) {
    const key = normalize(text).replace(/^benh /, "");
    return ({"chay bia la":"bac la", "brown planthopper":"ray nau"})[key] || key;
  }
  function targetMatches(claim, target) {
    return !target || (claim.object?.type === "Pest" && pestKey(claim.object.id) === pestKey(target));
  }
  function metric(text) {
    return Object.keys(metricNames).find(key=>metricNames[key].test(text));
  }
  function polite(text) {
    return text.replace(/^(?:da\s+)?(?:cho (?:(?:toi|minh|em|tui) )?(?:hoi|biet|xem)|(?:toi|minh|em|tui) muon (?:hoi|biet|xem)|xin hoi|vui long cho toi biet)\s*[, :]?\s*/, "")
      .replace(/(?:\s+(?:a|nhe|nha|vay|giup toi|giup minh|voi))+$/, "").trim();
  }
  function comparison(text, named, names, selected) {
    let field;
    const quick = {"ngan ngay hon":"duration", "dai ngay hon":"duration", "cao hon":"height", "nang suat cao hon":"yield"};
    for (const [phrase,key] of Object.entries(quick).sort((a,b)=>b[0].length-a[0].length)) {
      if (text.includes(phrase)) {field=key; text=text.replace(phrase," ");break;}
    }
    text = text.replace(/@(?:\s*(?:,|va|voi|hay)\s*@)+/g," ");
    text = text.replace(/\b(?:so sanh|khac nhau the nao|khac nhau|giua|voi nhau|so voi|voi|hay|cua|ve|cac giong lua|cac giong|nhung giong|giong lua nao|giong nao|cai nao|tat ca)\b/g," ").replace(/@/g," ");
    text = normalize(text);
    const topics=field ? [field] : [];
    if (text) for(const part of text.split(/\s+va\s+|[,;]/)) {
      const found=metric(part.trim()) || Object.keys(fields).find(key=>key!=="overview" && fields[key].test(part.trim()));
      if(!found) return null;
      if(!topics.includes(found)) topics.push(found);
    }
    if (!topics.length) return null;
    const chosen = named.length ? named : names;
    if (chosen.length < 2) return null;
    return {intent:"compare", names:chosen, ...(topics.length===1 ? {field:topics[0]} : {fields:topics})};
  }
  function numeric(text, named, names, selected) {
    const all = listPrefix.test(text);
    text = normalize(text.replace(listPrefix," ").replace(/@/g," ").replace(/^(?:co )/," ").replace(/ khong$/,""));
    const range = text.match(new RegExp(`^(.*?)\\s*tu\\s+(${number})\\s*(?:den|toi)\\s+(${number})\\s*(${units})$`));
    const bound = text.match(new RegExp(`^(.*?)\\s*(${opPattern})\\s*(${number})\\s*(${units})$`));
    if (!range && !bound) return null;
    const prefix = (range || bound)[1].trim();
    const unit = (range || bound)[4];
    const dimension = parseMeasure("1 " + unit)?.dimension;
    const inferred = {time:"duration",length:"height",yield:"yield"}[dimension];
    const field = prefix ? metric(prefix) : inferred;
    if (!field || field !== inferred || (!all && !named.length && !names.includes(selected))) return null;
    if (named.length > 1 && !all) return null;
    const result = {intent:"filter", names:all ? (named.length ? named : names) : (named.length ? named : [selected]), field,
      operator:range ? "between" : operators[bound[2]], threshold:range ? range[2] : bound[3], unit};
    if (range) result.upper = range[3];
    if (evaluateMeasure(result.threshold+" "+unit, result) === "invalid") return null;
    return result;
  }
  function interpret(text, names, selected, previous=null) {
    if (typeof text!=="string" || !text.trim() || text.length>240) return null;
    let request = polite(normalize(text));
    const named=[];
    const subjects=names.map(name=>({name, pattern:new RegExp(`\\b(?:(?:giong(?: lua)?|cay lua|lua)\\s+)?${normalize(name).replace(/[^a-z0-9]/g,"").split("").join("[\\s-]*")}\\b`,"g")}));
    for (const subject of subjects) if (subject.pattern.test(request)) named.push(subject.name);
    const refs=/\b(?:giong(?: lua)? (?:nay|do)|cay(?: lua)? (?:nay|do)|no)\b/g;
    const hasReference=refs.test(request);
    if(hasReference && !names.includes(selected)) return null;
    for (const subject of subjects) request=request.replace(subject.pattern," @ ");
    request=request.replace(refs," @ ");
    const scoped=scopeFrom(request);
    if(scoped.invalid) return null;
    request=scoped.text;
    const withScope=result => result && (Object.keys(scoped.scope).length ? {...result,scope:scoped.scope} : result);
    const filtered=hasReference && named.length && named.some(name=>name!==selected) ? null : numeric(request,named,names,selected);
    if(filtered) return withScope(filtered);
    const numericParts=request.split(/\s+va\s+/);
    if(numericParts.length>1 && numericParts.length<=5 && (!hasReference || !named.length || named.every(name=>name===selected))) {
      const all=listPrefix.test(request);
      const filters=numericParts.map((part,index)=>numeric(all && index ? "giong nao "+part : part,named,names,selected));
      if(filters.every(Boolean) && filters.every(item=>JSON.stringify(item.names)===JSON.stringify(filters[0].names))) {
        return withScope({intent:"filter",names:filters[0].names,filters:filters.map(({names,intent,...filter})=>filter)});
      }
    }
    const isComparison=/\b(?:so sanh|khac nhau|ngan ngay hon|dai ngay hon|cao hon|nang suat cao hon)\b/.test(request) || named.length>1;
    if(isComparison) return withScope(comparison(request,hasReference ? [...new Set([selected,...named])] : named,names,selected));
    const listing=listPrefix.test(request);
    if(listing) request=normalize(request.replace(listPrefix," "));
    const name=named[0] || selected;
    if((!listing && !names.includes(name)) || (hasReference && (!selected || (named.length && selected!==name)))) return null;
    request=normalize(request.replace(/\b(?:cua|ve)\s+@/g," ").replace(/@/g," "));
    if(listing && !request) return withScope({intent:"list",names,field:"overview"});
    // A scoped/name-only follow-up carries the last successful lookup, not an old filter.
    if (/^(?:con|the con|vay con)?$/.test(request)) {
      if (!previous || !previous.name || (!named.length && !Object.keys(scoped.scope).length)) return null;
      const carried={name,...(previous.intents ? {intents:previous.intents} : {intent:previous.intent})};
      if(previous.target) carried.target=previous.target;
      if(previous.scope && !Object.keys(scoped.scope).length) carried.scope=previous.scope;
      return withScope(carried);
    }
    const topicFollowup=/^(?:con|the con)\s+/.test(request);
    request=request.replace(/^(?:con|the con)\s+/,"");
    const parts=request.split(/\s+(?:va|dong thoi)\s+|(?<!\d),(?!\d)|;/).map(s=>s.trim());
    const intents=[];
    let target;
    for(const part of parts) {
      let intent=Object.keys(fields).find(key=>fields[key].test(part));
      if(!intent) {
        const pest=part.match(/^(?:co |de |bi )?(khang|chong chiu|nhiem|man cam voi)(?: duoc)? (.+?)(?: khong)?$/);
        if(pest && !/\b(?:khi|neu|tren|duoi|voi|o|hon|khong|bo qua|bao nhieu|gi|nao)\b/.test(pest[2])) {
          intent=/^(?:khang|chong chiu)$/.test(pest[1]) ? "resistance" : "susceptibility";
          if(target && target!==pest[2]) return null;
          target=pest[2];
        }
      }
      if(!intent) return null;
      if(!intents.includes(intent)) intents.push(intent);
    }
    // Do not let a generic overview erase requested restrictions or specific topics.
    if(intents.includes("overview") && intents.length>1) return null;
    const result=listing ? {intent:"list",names,...(intents.length===1 ? {field:intents[0]} : {fields:intents})}
      : intents.length===1 ? {name,intent:intents[0]} : {name,intents};
    if(target) result.target=target;
    if(topicFollowup && previous?.scope && !Object.keys(scoped.scope).length) result.scope=previous.scope;
    return withScope(result);
  }

  function rational(text) {
    const parts=text.replace(",",".").split(".");
    return {n:BigInt(parts.join("")),d:10n ** BigInt(parts[1]?.length || 0)};
  }
  const compareNumber=(a,b)=>a.n*b.d < b.n*a.d ? -1 : a.n*b.d > b.n*a.d ? 1 : 0;
  function parseMeasure(text) {
    if(typeof text!=="string") return null;
    const value=normalize(text);
    const match=value.match(new RegExp(`^(${number})(?:\\s*(?:-|–|—|den|to)\\s*(${number}))?\\s*(${units})$`));
    if(!match) return null;
    // A single thousands-shaped separator is ambiguous in Vietnamese sources.
    if([match[1],match[2]].filter(Boolean).some(raw=>/^[1-9]\d*[.,]\d{3}$/.test(raw))) return null;
    const unit=match[3];
    const dimension=/^(?:ngay|days?)$/.test(unit) ? "time" : /^(?:cm|m|met)$/.test(unit) ? "length" : "yield";
    const factor=/^(?:m|met)$/.test(unit) ? [100n,1n] : /^kg/.test(unit) ? [1n,1000n] : /^ta\//.test(unit) ? [1n,10n] : [1n,1n];
    const scale=raw=>{const r=rational(raw);return {n:r.n*factor[0],d:r.d*factor[1]};};
    const low=scale(match[1]), high=scale(match[2] || match[1]);
    if(compareNumber(low,high)>0) return null;
    return {dimension,low,high};
  }
  function evaluateMeasure(value, request) {
    const source=parseMeasure(value), threshold=parseMeasure(request.threshold+" "+request.unit);
    if(!source || !threshold || source.dimension!==threshold.dimension) return "invalid";
    const lo=compareNumber(source.low,threshold.low), hi=compareNumber(source.high,threshold.low);
    switch(request.operator) {
      case "<": return hi<0 ? "yes" : lo>=0 ? "no" : "uncertain";
      case "<=": return hi<=0 ? "yes" : lo>0 ? "no" : "uncertain";
      case ">": return lo>0 ? "yes" : hi<=0 ? "no" : "uncertain";
      case ">=": return lo>=0 ? "yes" : hi<0 ? "no" : "uncertain";
      case "=": return lo===0 && hi===0 ? "yes" : lo>0 || hi<0 ? "no" : "uncertain";
      case "between": {
        const upper=parseMeasure(request.upper+" "+request.unit);
        if(!upper || compareNumber(threshold.low,upper.low)>0) return "invalid";
        return lo>=0 && compareNumber(source.high,upper.low)<=0 ? "yes" : hi<0 || compareNumber(source.low,upper.low)>0 ? "no" : "uncertain";
      }
      default:return "invalid";
    }
  }
  return {normalize,interpret,scopeMatches,targetMatches,parseMeasure,evaluateMeasure};
})();
if(typeof module!=="undefined") module.exports=RiceQuestions;
