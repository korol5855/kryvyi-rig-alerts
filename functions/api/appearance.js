const KEY = "krr:site-appearance:v1";
const DEFAULTS = {
  bg:"#080d16",panel:"#101a29",text:"#edf5ff",muted:"#91a4ba",
  accent:"#53d3ff",line:"#26384d",on:"#34e3a4",off:"#ff5a6a",
  font:"system",fontSize:15,headingSize:38,radius:16,contentWidth:1100,
  cardOpacity:100,shadow:"soft",customCss:"",css:"",html:"",htmlEnabled:false
};
const json=(body,status=200)=>Response.json(body,{status,headers:{"Cache-Control":"no-store","Pragma":"no-cache"}});
function sanitizeHtml(value){
  return String(value||"").slice(0,20000)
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
  if(!input||typeof input!=="object"||Array.isArray(input))return DEFAULTS;
  const value={...DEFAULTS};
  for(const key of ["bg","panel","text","muted","accent","line","on","off"]){if(typeof input[key]==="string"&&/^#[0-9a-f]{6}$/i.test(input[key]))value[key]=input[key]}
  if(["system","Inter","Manrope","Arial","Roboto"].includes(input.font))value.font=input.font;
  if(["none","soft","strong"].includes(input.shadow))value.shadow=input.shadow;
  for(const [key,min,max] of [["fontSize",12,20],["headingSize",24,52],["radius",0,28],["contentWidth",760,1500],["cardOpacity",50,100]]){const n=Number(input[key]);if(Number.isFinite(n))value[key]=Math.min(max,Math.max(min,Math.round(n)))}
  value.customCss=typeof input.customCss==="string"?input.customCss.slice(0,20000):"";
  value.css=typeof input.css==="string"?input.css.slice(0,50000):"";
  value.html=sanitizeHtml(input.html);
  value.htmlEnabled=input.htmlEnabled===true;
  value.graphs=normalizeGraphs(input.graphs);
  return value;
}
export async function onRequestGet({env}){
  if(!env.SITE_SETTINGS)return json({settings:DEFAULTS});
  try{
    const raw=await env.SITE_SETTINGS.get(KEY);
    return json({settings:raw?normalize(JSON.parse(raw)):DEFAULTS});
  }catch{return json({error:"appearance_read_failed"},500)}
}