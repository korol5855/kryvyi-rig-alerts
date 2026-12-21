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
  return value;
}
export async function onRequestGet({env}){
  if(!env.SITE_SETTINGS)return json({settings:DEFAULTS});
  try{
    const raw=await env.SITE_SETTINGS.get(KEY);
    return json({settings:raw?normalize(JSON.parse(raw)):DEFAULTS});
  }catch{return json({error:"appearance_read_failed"},500)}
}