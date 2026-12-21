import { isAdminRequest } from "../../_auth.js";

const KEY = "krr:site-appearance:v1";
const MAX_BODY = 100000;
const DEFAULT_SETTINGS = {
  bg:"#080d16",panel:"#101a29",text:"#edf5ff",muted:"#91a4ba",
  accent:"#53d3ff",line:"#26384d",on:"#34e3a4",off:"#ff5a6a",
  font:"system",fontSize:15,headingSize:38,radius:16,contentWidth:1100,
  cardOpacity:100,shadow:"soft",customCss:"",css:"",html:"",htmlEnabled:false
};
const COLOR = /^#[0-9a-f]{6}$/i;
const FONT = new Set(["system","Inter","Manrope","Arial","Roboto"]);
const SHADOW = new Set(["none","soft","strong"]);
const json = (body,status=200) => Response.json(body,{status,headers:{"Cache-Control":"no-store","Pragma":"no-cache"}});
function text(value,max){return typeof value==="string"?value.slice(0,max):""}
function number(value,min,max,fallback){const n=Number(value);return Number.isFinite(n)?Math.min(max,Math.max(min,Math.round(n))):fallback}
function sanitizeHtml(value){
  return text(value,20000)
    .replace(/<!--[\s\S]*?-->/g,"")
    .replace(/<\s*(script|style|iframe|object|embed|form|input|button|textarea|select|link|meta|base|svg|math)\b[^>]*>[\s\S]*?<\s*\/\s*\1\s*>/gi,"")
    .replace(/<\s*(script|style|iframe|object|embed|form|input|button|textarea|select|link|meta|base|svg|math)\b[^>]*\/?>/gi,"")
    .replace(/\s+on[a-z]+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi,"")
    .replace(/\s+(href|src|srcdoc|action|formaction)\s*=\s*("|')\s*(javascript:|data:|vbscript:)[\s\S]*?\2/gi,"")
    .replace(/\s+style\s*=\s*("[^"]*"|'[^']*')/gi,"");
}
const GRAPH_DEFAULTS={"mainClock":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5},"mainTwelve":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5},"mainTimeline":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5},"mainAgenda":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5},"mainDtekGrid":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5},"mainWeather":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5},"dailyTimeline":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5},"dailyIntervals":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5},"dailyUpcoming":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5},"dailyHeatmap":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5},"dailyGroups":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5},"dailyDtek18":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5},"dailyForecast18":{"bg":"#101a29","text":"#edf5ff","muted":"#91a4ba","accent":"#53d3ff","on":"#34e3a4","off":"#ff5a6a","border":"#26384d","fontSize":14,"labelSize":12,"radius":10,"gap":5}};
function normalizeGraphs(input){const out={};for(const [key,base] of Object.entries(GRAPH_DEFAULTS)){const raw=input&&input[key]&&typeof input[key]==="object"?input[key]:{};const legacyFull=["bg","text","muted","accent","on","off","border","fontSize","labelSize","radius","gap"].every(name=>Object.prototype.hasOwnProperty.call(raw,name));const v={};for(const c of ["bg","text","muted","accent","on","off","border"]){const value=raw[c];if(typeof value==="string"&&/^#[0-9a-f]{6}$/i.test(value)&&(!legacyFull||value.toLowerCase()!==base[c].toLowerCase()))v[c]=value}for(const [n,min,max] of [["fontSize",10,24],["labelSize",9,20],["radius",0,24],["gap",0,20]]){const x=Number(raw[n]);if(Number.isFinite(x)){const value=Math.max(min,Math.min(max,Math.round(x)));if(!legacyFull||value!==base[n])v[n]=value}}if(Object.keys(v).length)out[key]=v}return out}
function normalize(input){
  if(!input||typeof input!=="object"||Array.isArray(input))throw new Error("invalid_settings");
  const result={};
  for(const key of ["bg","panel","text","muted","accent","line","on","off"]){
    const value=input[key];
    if(value!==undefined&&(typeof value!=="string"||!COLOR.test(value)))throw new Error("invalid_color_"+key);
    result[key]=value||DEFAULT_SETTINGS[key];
  }
  result.font=FONT.has(input.font)?input.font:DEFAULT_SETTINGS.font;
  result.shadow=SHADOW.has(input.shadow)?input.shadow:DEFAULT_SETTINGS.shadow;
  result.fontSize=number(input.fontSize,12,20,15);
  result.headingSize=number(input.headingSize,24,52,38);
  result.radius=number(input.radius,0,28,16);
  result.contentWidth=number(input.contentWidth,760,1500,1100);
  result.cardOpacity=number(input.cardOpacity,50,100,100);
  result.customCss=text(input.customCss,20000);
  result.css=text(input.css,50000);
  result.html=sanitizeHtml(input.html);
  result.htmlEnabled=input.htmlEnabled===true;
  result.graphs=normalizeGraphs(input.graphs);
  return result;
}
async function readSettings(env){
  if(!env.SITE_SETTINGS)return {...DEFAULT_SETTINGS};
  const stored=await env.SITE_SETTINGS.get(KEY);
  if(!stored)return {...DEFAULT_SETTINGS};
  try{return {...DEFAULT_SETTINGS,...normalize(JSON.parse(stored))}}catch{return {...DEFAULT_SETTINGS}}
}
export async function onRequestGet({request,env}){
  if(!await isAdminRequest(request,env))return json({error:"admin_auth_required"},401);
  try{return json({settings:await readSettings(env)})}
  catch{return json({error:"settings_read_failed"},500)}
}
export async function onRequestPut({request,env}){
  if(!await isAdminRequest(request,env))return json({error:"admin_auth_required"},401);
  if(!env.SITE_SETTINGS||typeof env.SITE_SETTINGS.put!=="function")return json({error:"SITE_SETTINGS_binding_missing"},503);
  const origin=request.headers.get("Origin");
  if(origin){try{if(new URL(origin).host!==new URL(request.url).host)return json({error:"origin_not_allowed"},403)}catch{return json({error:"origin_not_allowed"},403)}}
  if(Number(request.headers.get("Content-Length")||0)>MAX_BODY)return json({error:"payload_too_large"},413);
  try{
    const raw=await request.text();
    if(raw.length>MAX_BODY)return json({error:"payload_too_large"},413);
    const settings=normalize(JSON.parse(raw));
    await env.SITE_SETTINGS.put(KEY,JSON.stringify(settings));
    return json({ok:true,settings});
  }catch(error){
    const invalid=error.message==="invalid_settings"||String(error.message).startsWith("invalid_color_");
    return json({error:invalid?"invalid_settings":"settings_write_failed"},invalid?400:500);
  }
}