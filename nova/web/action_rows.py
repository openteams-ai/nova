"""An action's settings, parameters and outputs, the records it may ask for, change and move, and the places it may fetch from,
as rows on its form (``action_pages.py``). Each block is still the
textarea the form posts: the script draws rows from its text and writes back to it, so without the script, or under "Edit as
text", the form is what it was. What a row has no control for is kept in the text and said on the row."""

from __future__ import annotations

import html
import json

from ..fields import TABLE_COLUMNS
from .picker import Choice, option

e = html.escape

# the kinds a row offers: those that need nothing more said; any other that a text holds stays on its row
KINDS = (("string", "Short text"), ("text", "Long text"), ("number", "Whole number"), ("decimal", "Number with decimals"),
         ("boolean", "Yes or no"), ("date", "Date"), ("datetime", "Date and time"), ("member", "A person or agent"), ("list", "List"))
# a parameter may also be one of these (``fields.PARAM_ONLY_TYPES``)
PARAM_KINDS = (("record", "A record"), ("ref", "A record's address"), ("object", "Names and values"), ("json", "Any value, as JSON"))


def block(name: str, title: str, help_: str, add: str, text: str, brought: bool = False) -> str:
    """One block: ``name`` is what the form posts (``output``, ``asks``...), ``text`` its JSON. ``brought``: a version of a module's action, whose parameters
    may be of the kinds only a module declares."""
    return (f'<fieldset class="ac-rows" data-rows="{name}"{" data-brought" if brought else ""}><legend>{title}</legend><p class="muted">{help_}</p>'
            f'<p class="ac-rows-said muted" role="status"></p><div class="ac-rows-list"></div>'
            f'<textarea name="{name}" rows="4" class="code" spellcheck="false" aria-label="{e(title)} (JSON)">{e(text)}</textarea>'
            f'<div class="filters ac-rows-tools" hidden><button type="button" class="secondary" data-add>{add}</button>'
            f'<button type="button" class="subtle" data-undo disabled>Undo</button>'
            f'<button type="button" class="subtle" data-text aria-pressed="false">Edit as text</button></div></fieldset>')


def script(types: list[Choice]) -> str:
    """The rows' script. ``types``: the record types the reader may name."""
    options = "".join(option(c) for c in types)
    return f'<template id="ac-types">{options}</template>{STYLE}<script>{SCRIPT.replace("__KINDS__", json.dumps(KINDS)).replace("__PARAM_KINDS__", json.dumps(PARAM_KINDS)).replace("__COLUMNS__", json.dumps(TABLE_COLUMNS))}</script>'


STYLE = """<style>
.ac-rows{border:0;padding:0;margin:0 0 16px;min-width:0}
.ac-rows>legend{padding:0;font-weight:600;font-size:.86rem}
.ac-rows textarea{width:100%}
.ac-row{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:end;padding:8px 0;border-bottom:1px solid var(--line,#ddd)}
.ac-row>label{flex:1 1 11rem;margin:0;min-width:0}
.ac-row>label.ac-fields{flex:2 1 16rem}
.ac-row>label[hidden]{display:none}
.ac-row>label.ac-tick{flex:0 0 auto;align-self:center}
.ac-row>.ac-kept{flex:1 0 100%;margin:0}
.ac-row>.ac-values{display:flex;flex:1 0 100%;flex-wrap:wrap;gap:8px 12px}.ac-values>label{flex:1 1 11rem;margin:0;min-width:0}
.ac-values:empty,.ac-values>label[hidden]{display:none}
</style>"""

SCRIPT = r"""window.addEventListener("load",function(){
const KINDS=__KINDS__,PARAM_KINDS=__PARAM_KINDS__,COLUMNS=__COLUMNS__,found={};
const LISTS=["output","params","settings","fetches"],HOLE=/\{([a-z][a-z0-9_]{0,31})\}/g,WHOLE=/^\{([a-z][a-z0-9_]{0,31})\}$/;
const el=(tag,attrs,...kids)=>{const n=document.createElement(tag);for(const k in attrs||{}){if(attrs[k]!==null&&attrs[k]!==false)n.setAttribute(k,attrs[k]===true?"":attrs[k])}
  n.append(...kids.filter((x)=>x!==null));return n};
const isObject=(x)=>!!x&&typeof x==="object"&&!Array.isArray(x);
const fieldsOf=(type)=>found[type]||(found[type]=fetch("/api/actions/words?type="+encodeURIComponent(type),{credentials:"same-origin"})
  .then((r)=>r.json()).catch(()=>{delete found[type];return {}}));
document.querySelectorAll("[data-rows]").forEach((block)=>{
  const kind=block.dataset.rows,ta=block.querySelector("textarea"),list=block.querySelector(".ac-rows-list"),said=block.querySelector(".ac-rows-said"),
    tools=block.querySelector(".ac-rows-tools"),add=tools.querySelector("[data-add]"),undo=tools.querySelector("[data-undo]"),asText=tools.querySelector("[data-text]");
  let past=[],held=ta.value,text=false,forced=false,rest={},serial=0;
  const listed=LISTS.includes(kind),empty=listed?"[]":"{}";
  const read=()=>{let v;try{v=JSON.parse(ta.value.trim()||empty)}catch(x){return {why:"it is not valid JSON"}}
    if(listed)return Array.isArray(v)&&v.every(isObject)?{v}:{why:"it is not a list of "+{output:"outputs",params:"parameters",settings:"settings",fetches:"places"}[kind]};
    return isObject(v)&&Object.keys(v).every((k)=>k==="remark"||(kind==="asks"?names(v[k]):strings(v[k])))?{v}
      :{why:"it is not record types, each with a list of "+(kind==="move"?"states":"fields")}};
  const strings=(v)=>Array.isArray(v)&&v.every((f)=>typeof f==="string");
  const names=(v)=>strings(v)||isObject(v)&&strings(v.fields)&&Object.keys(v).every((k)=>k==="fields"||k==="leaves_out"&&typeof v[k]==="boolean");
  const changed=()=>{past.push(held);held=ta.value;undo.disabled=false};
  const commit=(value)=>{const next=JSON.stringify(value);let now;try{now=JSON.stringify(JSON.parse(ta.value.trim()||empty))}catch(x){}
    if(next!==now){ta.value=next;changed()}};
  const labelled=(words,control,cls)=>{control.id="ac-"+kind+"-"+(++serial);return el("label",{class:cls||null},words,control)};
  const kept=(row,words)=>row.append(el("p",{class:"ac-kept muted"},words));
  const remover=(row,what)=>{const b=el("button",{type:"button",class:"subtle"},"Remove");b.setAttribute("aria-label","Remove this "+what);
    b.addEventListener("click",()=>{row.remove();write();add.focus()});return b};
  // ---- outputs
  function outputRow(spec){
    const row=el("div",{class:"ac-row",role:"group","aria-label":"Output"}),name=el("input",{type:"text",value:spec.name||"",spellcheck:"false"}),
      label=el("input",{type:"text",value:spec.label||""}),type=el("select",{"data-plain":true}),req=el("input",{type:"checkbox"});
    const has=spec.type||"string";
    const cols=el("input",{type:"text",spellcheck:"false","data-columns":true});
    cols.value=(Array.isArray(spec.columns)?spec.columns:[]).map((c)=>(c.name||"")+": "+(c.type||"string")).join(", ");
    const colsLabel=labelled("Columns, as name: kind, with commas ("+COLUMNS.join(", ")+")",cols,"ac-fields");
    const kinds=KINDS.concat([["table","Table of rows"]]);
    kinds.concat(kinds.some((k)=>k[0]===has)?[]:[[has,has]]).forEach(([v,w])=>type.append(el("option",{value:v},w)));
    type.value=has;req.checked=!!spec.required;row.spec=spec;
    row.read=()=>{if(!name.value.trim()&&!label.value.trim())return null;const out=Object.assign({},row.spec);
      out.name=name.value.trim();
      if(label.value.trim())out.label=label.value.trim();else delete out.label;
      if(type.value!=="string"||"type" in out)out.type=type.value;
      if(req.checked)out.required=true;else delete out.required;
      if(type.value==="table"){const was=Array.isArray(row.spec.columns)?row.spec.columns:[];
        out.columns=cols.value.split(",").filter((l)=>l.trim()).map((l)=>{const at=l.indexOf(":"),n=(at<0?l:l.slice(0,at)).trim();
          return Object.assign({},was.find((c)=>c.name===n),{name:n,type:(at<0?"":l.slice(at+1).trim())||"string"})})}
      else delete out.columns;
      return out};
    label.addEventListener("change",()=>{if(!name.value.trim())name.value=label.value.toLowerCase().replace(/[^a-z0-9]+/g,"_").replace(/^[_0-9]+|_+$/g,"")});
    row.append(labelled("Name (the code uses it)",name),labelled("Label (people read it)",label),labelled("Kind",type),
      el("label",{class:"ac-tick"},req," Required"),colsLabel,remover(row,"output"));
    const show=()=>{colsLabel.hidden=type.value!=="table"};type.addEventListener("change",show);show();
    const other=Object.keys(spec).filter((k)=>!["name","label","type","required","columns"].includes(k));
    if(other.length)kept(row,"It also says "+other.join(", ")+": kept as it is. Choose Edit as text to change that.");
    return row}
  // ---- parameters and settings. A key is written only when its control was changed: what a row shows it keeps to the letter.
  const typeSelect=(has,kinds)=>{const type=el("select",{"data-plain":true});
    kinds.concat(kinds.some((k)=>k[0]===has)?[]:[[has,has]]).forEach(([v,w])=>type.append(el("option",{value:v},w)));type.value=has;return type};
  const also=(row,spec,known)=>{const other=Object.keys(spec).filter((k)=>!known.includes(k));
    if(other.length)kept(row,"It also says "+other.join(", ")+": kept as it is. Choose Edit as text to change that.")};
  const asShown=(v)=>v===undefined?"":Array.isArray(v)?v.map(String).join("\n"):isObject(v)?JSON.stringify(v):String(v);
  const typed=(raw,kind,was)=>{if(kind==="boolean")return raw==="true"?true:raw==="false"?false:raw;
    if(kind==="number")return /^-?\d+(\.\d+)?$/.test(raw.trim())?Number(raw):raw;
    if(kind==="list"){const numbers=Array.isArray(was)&&was.length&&was.every((x)=>typeof x==="number");
      return raw.split("\n").map((x)=>x.trim()).filter(Boolean).map((x)=>numbers&&/^-?\d+(\.\d+)?$/.test(x)?Number(x):x)}
    return raw};
  function valueRow(spec){
    const setting=kind==="settings",what=setting?"setting":"parameter",row=el("div",{class:"ac-row",role:"group","aria-label":setting?"Setting":"Parameter"}),
      name=el("input",{type:"text",value:spec.name||"",spellcheck:"false"}),label=el("input",{type:"text",value:spec.label||""}),
      type=typeSelect(spec.type||"string","brought" in block.dataset?KINDS.concat(PARAM_KINDS):KINDS),req=el("input",{type:"checkbox"});
    req.checked=!!spec.required;
    row.append(labelled("Name (the code uses it)",name),labelled("Label (people read it)",label),labelled("Kind",type));
    let value=null,of=null,shown="",picked="";
    const valueLabel=el("label"),ofLabel=el("label",{class:"ac-fields"});
    function drawValue(){
      const k=type.value;
      value=k==="boolean"?el("select",{"data-plain":true},el("option",{value:""},"not set"),el("option",{value:"true"},"yes"),el("option",{value:"false"},"no"))
        :k==="list"?el("textarea",{rows:"2",spellcheck:"false"}):el("input",{type:k==="date"?"date":"text",spellcheck:"false"});
      value.value=asShown(spec.default);
      if(value.value!==asShown(spec.default)&&k!=="boolean"){value=el("input",{type:"text",spellcheck:"false"});value.value=asShown(spec.default)}
      shown=value.value;value.id="ac-value-"+(++serial);
      valueLabel.replaceChildren(k==="list"?"Value: one on each line":"Value",value)}
    if(setting){drawValue();row.append(valueLabel)}
    else{row.append(el("label",{class:"ac-tick"},req," Required"));
      of=el("select",{multiple:true,"data-picker":true,size:"4"});
      const were=spec.of===undefined?[]:Array.isArray(spec.of)?spec.of:[spec.of];
      of.append(el("option",{value:"*"},"Any type"));typeOptions().forEach((o)=>of.append(o.cloneNode(true)));
      were.filter((t)=>![...of.options].some((o)=>o.value===t)).forEach((t)=>of.append(el("option",{value:t},t+" (kept: not a type you can choose)")));
      [...of.options].forEach((o)=>{o.selected=were.includes(o.value)});
      of.id="ac-of-"+(++serial);ofLabel.append("Of which record types",of);
      picked=[...of.selectedOptions].map((o)=>o.value).join();row.append(ofLabel)}
    row.append(remover(row,what));
    const show=()=>{ofLabel.hidden=type.value!=="record"};
    type.addEventListener("change",()=>{if(setting)drawValue();else show()});if(!setting)show();
    row.read=()=>{const out=Object.assign({},spec),is=name.value.trim(),said=label.value.trim();
      if(!Object.keys(spec).length&&!is&&!said)return null;
      if(is!==(spec.name||""))out.name=is;
      if(said!==(spec.label||"")){if(said)out.label=said;else delete out.label}
      if(type.value!==(spec.type||"string")){out.type=type.value;if(type.value==="decimal"&&!("scale" in out))out.scale=2;
        if(type.value!=="decimal")delete out.scale;if(type.value!=="record")delete out.of}
      if(setting){if(value.value!==shown||type.value!==(spec.type||"string")&&"default" in spec){
          if(value.value==="")delete out.default;else out.default=typed(value.value,type.value,spec.default)}}
      else{if(req.checked!==!!spec.required){if(req.checked)out.required=true;else delete out.required}
        const now=[...of.selectedOptions].map((o)=>o.value);
        if(type.value==="record"&&now.join()!==picked){if(!now.length)delete out.of;else out.of=now.length===1&&!Array.isArray(spec.of)?now[0]:now}}
      return out};
    label.addEventListener("change",()=>{if(!name.value.trim())name.value=label.value.toLowerCase().replace(/[^a-z0-9]+/g,"_").replace(/^[_0-9]+|_+$/g,"")});
    also(row,spec,["name","label","type","required"].concat(setting?["default"]:["of"]));
    return row}
  // ---- the places it may fetch from
  const listSettings=()=>{try{return JSON.parse(document.querySelector("[name=settings]").value||"[]").filter((s)=>s.type==="list"||s.list).map((s)=>s.name)}
    catch(x){return []}};
  const holes=(address,send)=>{const out=[...String(address||"").matchAll(HOLE)].map((m)=>m[1]);
    Object.values(isObject(send)?send:{}).forEach((t)=>{const m=WHOLE.exec(String(t));if(m)out.push(m[1])});return out};
  function placeRow(spec){
    const row=el("div",{class:"ac-row",role:"group","aria-label":"Place it may fetch from"}),id=el("input",{type:"text",value:spec.id||"",spellcheck:"false"}),
      address=el("input",{type:"text",value:spec.address||"",spellcheck:"false",placeholder:"https://"}),why=el("input",{type:"text",value:spec.why||""}),
      values=el("div",{class:"ac-values"}),was=isObject(spec.values)?spec.values:{};
    let now=Object.assign({},was),had=holes(spec.address,spec.send);
    function valueControl(name){
      const said=now[name],one=isObject(said)&&Object.keys(said).length===1?said:{},
        has=said===undefined?"":one.type==="integer"||one.type==="date"?one.type:Array.isArray(one.one_of)?"one_of":typeof one.setting==="string"?"setting":"other";
      const pick=el("select",{"data-plain":true,"data-value":name});
      [["","Choose"],["integer","A whole number"],["date","A date"],["one_of","One of a list"],["setting","One of a setting's list"]]
        .concat(has==="other"?[["other","As written"]]:[]).forEach(([v,w])=>pick.append(el("option",{value:v},w)));
      pick.value=has;
      const out=[labelled("What {"+name+"} may be",pick)];
      if(has==="one_of"){const t=el("input",{type:"text",value:one.one_of.map(String).join(", "),spellcheck:"false","data-list":name});
        t.addEventListener("change",()=>{const numbers=one.one_of.length&&one.one_of.every((x)=>typeof x==="number");
          now[name]={one_of:t.value.split(",").map((x)=>x.trim()).filter(Boolean).map((x)=>numbers&&/^-?\d+$/.test(x)?Number(x):x)}});
        out.push(labelled("The list for {"+name+"}, with commas",t))}
      if(has==="setting"){const s=el("select",{"data-plain":true,"data-setting":name});
        const offer=()=>{const is=(now[name]||{}).setting||"",offered=listSettings();s.replaceChildren(el("option",{value:""},"Choose a setting"));
          offered.concat(!is||offered.includes(is)?[]:[is]).forEach((v)=>s.append(el("option",{value:v},v)));s.value=is};
        offer();s.addEventListener("focus",offer);s.addEventListener("change",()=>{now[name]={setting:s.value}});out.push(labelled("The setting for {"+name+"}",s))}
      pick.addEventListener("change",()=>{const v=pick.value;
        if(!v)delete now[name];else if(v!=="other")now[name]=v==="one_of"?{one_of:[]}:v==="setting"?{setting:""}:{type:v};
        drawValues();const to=values.querySelector('[data-value="'+name+'"]');if(to)to.focus()});
      return out}
    function drawValues(){values.replaceChildren(...[...new Set(holes(address.value,spec.send).concat(Object.keys(now)))].flatMap(valueControl))}
    address.addEventListener("change",()=>{const is=holes(address.value,spec.send);had.filter((n)=>!is.includes(n)).forEach((n)=>delete now[n]);had=is;drawValues()});
    row.read=()=>{const out=Object.assign({},spec);
      if(!Object.keys(spec).length&&!id.value.trim()&&!address.value.trim()&&!why.value.trim())return null;
      for(const [k,c] of [["id",id],["address",address],["why",why]])if(c.value.trim()!==String(spec[k]||"").trim())out[k]=c.value.trim();
      if(JSON.stringify(now)!==JSON.stringify(was)){if(Object.keys(now).length)out.values=now;else delete out.values}
      return out};
    row.append(labelled("Name (the code uses it)",id),labelled("Address (https)",address,"ac-fields"),labelled("Why it is fetched",why,"ac-fields"),values,
      remover(row,"place"));
    drawValues();also(row,spec,["id","address","why","values"]);
    return row}
  // ---- the records it may ask for, change or move
  const SAYS={asks:["Records it may ask for","Fields it is given"],change:["Records it may change","Fields it changes"],move:["Records it may move","States it is moved to"]}[kind];
  const typeOptions=()=>document.getElementById("ac-types").content.querySelectorAll("option");
  function takenElsewhere(){const rows=[...list.children];rows.forEach((row)=>{const others=rows.filter((r)=>r!==row).map((r)=>r.type.value);
    [...row.type.options].forEach((o)=>{if(!o.value)return;const off=others.includes(o.value);o.disabled=off;if(off)o.dataset.off="already in";else delete o.dataset.off})})}
  function asksRow(type,said){
    const names=Array.isArray(said)?said:said.fields,left=el("input",{type:"checkbox"});left.checked=!Array.isArray(said)&&said.leaves_out===true;
    const row=el("div",{class:"ac-row",role:"group","aria-label":SAYS[0]}),pick=el("select",{"data-picker":true}),
      fields=el("select",{multiple:true,"data-picker":true,size:"6"});
    pick.append(el("option",{value:""},"Choose a record type"));
    typeOptions().forEach((o)=>pick.append(o.cloneNode(true)));
    if(type&&![...pick.options].some((o)=>o.value===type))pick.append(el("option",{value:type},type+" (not a type you can choose)"));
    pick.value=type;row.type=pick;row.names=names;
    row.read=()=>pick.value?[pick.value,left.checked?{fields:row.names,leaves_out:true}:row.names]:null;
    const fieldsLabel=labelled(SAYS[1],fields,"ac-fields");
    async function fill(){const t=pick.value,got=t?await fieldsOf(t):{},offered=(kind==="move"?got.states:got.asked)||[];if(t!==pick.value)return;
      fields.textContent="";offered.forEach(([v,w])=>fields.append(el("option",{value:v,"data-line":v},w)));
      row.names.filter((n)=>!offered.some((o)=>o[0]===n)).forEach((n)=>fields.append(el("option",{value:n},n+" (kept: not "+(kind==="move"?"a state":"a field")+" offered here)")));
      [...fields.options].forEach((o)=>{o.selected=row.names.includes(o.value)});
      }
    pick.addEventListener("change",()=>{const next=asksRow(pick.value,left.checked?{fields:[],leaves_out:true}:[]);row.replaceWith(next);if(window.PH)window.PH.pickers(next);
      write();const to=next.querySelector("input");if(to)to.focus()});
    fields.addEventListener("change",()=>{const now=[...fields.selectedOptions].map((o)=>o.value);
      row.names=row.names.filter((n)=>now.includes(n)).concat(now.filter((n)=>!row.names.includes(n)));write()});
    left.addEventListener("change",()=>write());
    row.append(labelled("Record type",pick),fieldsLabel,...(kind==="asks"?[el("label",{class:"ac-tick"},left," Leave out, unsaid, those it may not be given")]:[]),
      remover(row,"record type"));
    row.ready=fill();return row}
  const listRow={output:outputRow,params:valueRow,settings:valueRow,fetches:placeRow}[kind];
  function write(){
    if(listed)commit([...list.children].map((r)=>r.read()).filter(Boolean));
    else{const out=Object.assign({},rest);[...list.children].forEach((r)=>{const got=r.read();if(got)out[got[0]]=got[1]});takenElsewhere();commit(out)}}
  async function draw(){
    const got=read();list.textContent="";said.textContent="";
    if(got.why){text=forced=true;said.textContent="Rows cannot show this text: "+got.why+". Put it right here."}
    else if(forced)text=forced=false;
    ta.hidden=!text;list.hidden=text;add.hidden=text;asText.textContent=text?"Show as rows":"Edit as text";asText.setAttribute("aria-pressed",String(text));
    if(text)return;
    if(listed)got.v.forEach((spec)=>list.append(listRow(spec)));
    else{rest={};for(const k in got.v){if(k==="remark")rest[k]=got.v[k];else list.append(asksRow(k,got.v[k]))}
      if(rest.remark)said.textContent="The text also holds a remark: kept as it is.";
      await Promise.all([...list.children].map((r)=>r.ready));takenElsewhere()}
    if(window.PH)window.PH.pickers(list)}
  list.addEventListener("change",()=>{if(listed)write()});
  add.addEventListener("click",()=>{const row=listed?listRow({}):asksRow("",[]);list.append(row);if(window.PH)window.PH.pickers(row);
    if(!listed)takenElsewhere();(row.querySelector("input:not([type=hidden]),select")).focus()});
  undo.addEventListener("click",()=>{if(!past.length)return;ta.value=held=past.pop();undo.disabled=!past.length;if(undo.disabled)(text?ta:add).focus();draw()});
  ta.addEventListener("change",()=>{if(ta.value!==held)changed()});
  asText.addEventListener("click",()=>{if(ta.value!==held)changed();text=!text;draw()});
  tools.hidden=false;draw()});
});"""
