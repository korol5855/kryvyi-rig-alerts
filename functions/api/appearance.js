const KEY="krr:site-appearance:v1";
const FALLBACK={};
const json=(body,status=200)=>Response.json(body,{status,headers:{"Cache-Control":"no-store","Pragma":"no-cache"}});
function cleanSettings(input){
  if(!input||typeof input!=="object"||Array.isArray(input))return FALLBACK;
  const colors=["bg","panel","text","muted","accent","line","on","off"];
  const output={};
  for(const key of colors){const value=input[key];if(typeof value==="string"&&/^#[0-9a-f]{6}$/i.test(value))output[key]=value}
  if(["system","Inter","Manrope","Arial","Roboto"].includes(input.font))output.font=input.font;
  if(["none","soft","strong"].includes(input.shadow))output.shadow=input.shadow;
  for(const [key,min,max] of [["fontSize",12,20],["headingSize",24,52],["radius",0,28],["contentWidth",760,1500],["cardOpacity",50,100]]){
    const value=Number(input[key]);if(Number.isFinite(value))output[key]=Math.min(max,Math.max(min,Math.round(value)));
  }
  for(const [key,max] of [["css",50000],["customCss",20000],["html",20000]]){
    if(typeof input[key]==="string")output[key]=input[key].slice(0,max);
  }
  output.htmlEnabled=input.htmlEnabled===true;
  return output;
}
export async function onRequestGet({env}){
  if(!env.SITE_SETTINGS)return json({settings:FALLBACK});
  try{
    const raw=await env.SITE_SETTINGS.get(KEY);
    if(!raw)return json({settings:FALLBACK});
    return json({settings:cleanSettings(JSON.parse(raw))});
  }catch{return json({error:"appearance_read_failed"},500)}
}