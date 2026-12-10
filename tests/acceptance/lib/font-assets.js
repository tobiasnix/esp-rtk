// SPDX-License-Identifier: AGPL-3.0-only
// Production bytes and policy, independent of screen/state fixture ownership.
const fs=require("fs"),path=require("path"),assert=require("assert");
const FONT_PATHS=Object.freeze(["/fonts/fira-sans-400.woff2","/fonts/fira-sans-600.woff2","/fonts/fira-code-600.woff2"]);
function productionCSP(root=process.cwd()){
  const source=fs.readFileSync(path.join(root,"web.py"),"utf8"),match=source.match(/CONTENT_SECURITY_POLICY = \(([\s\S]*?)\)\n/);
  assert(match,"production CSP assignment exists");
  const value=[...match[1].matchAll(/"([^"\n]*)"/g)].map(part=>part[1]).join("");
  assert(value.includes("font-src 'self'"));return value;
}
function rawFont(route,{root=process.cwd()}={}){
  const url=new URL(route.request().url());
  if(!FONT_PATHS.includes(url.pathname))return null;
  const bytes=fs.readFileSync(path.join(root,url.pathname.slice(1)));
  return route.fulfill({contentType:"font/woff2",headers:{"Content-Length":String(bytes.length),"Cache-Control":"public, max-age=31536000, immutable"},body:route.request().method()==="HEAD"?Buffer.alloc(0):bytes});
}
function createFontAssets({root=process.cwd(),html,fallback,faults={}}){
  const policy=productionCSP(root),requests=[],releases=[];
  const headers={"Content-Security-Policy":policy,"X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer","X-Frame-Options":"DENY"};
  const assets={"/app.css":"text/css; charset=utf-8","/app.js":"application/javascript; charset=utf-8","/i18n.js":"application/javascript; charset=utf-8","/qr.js":"application/javascript; charset=utf-8","/changelog.txt":"text/plain; charset=utf-8"};
  async function fixture(route){
    const url=new URL(route.request().url()),name=url.pathname,method=route.request().method();
    assert.equal(url.origin,"http://local.test","font fixture blocks external network");
    if(name==="/")return route.fulfill({contentType:"text/html; charset=utf-8",headers,body:html});
    if(FONT_PATHS.includes(name)){
      const entry={path:name,method,search:url.search,status:200,bytes:0};requests.push(entry);
      const fault=faults[name]||{},mode=typeof fault==="string"?fault:fault.mode;
      if(fault.hold)await new Promise(resolve=>releases.push(resolve));
      if(fault.delayMs)await new Promise(resolve=>setTimeout(resolve,fault.delayMs));
      if(mode==="abort"){entry.status=0;return route.abort("failed");}
      if(mode==="404"){entry.status=404;return route.fulfill({status:404,headers:{...headers,"Cache-Control":"no-store"},body:"Local asset missing"});}
      const bytes=mode==="corrupt"?Buffer.from("invalid WOFF2 bytes"):fs.readFileSync(path.join(root,name.slice(1)));
      entry.bytes=bytes.length;
      return route.fulfill({contentType:"font/woff2",headers:{...headers,"Cache-Control":"public, max-age=31536000, immutable","Content-Length":String(bytes.length)},body:method==="HEAD"?Buffer.alloc(0):bytes});
    }
    if(name.startsWith("/fonts/"))return route.fulfill({status:404,headers,body:"Local asset missing"});
    if(assets[name])return route.fulfill({contentType:assets[name],headers,body:fs.readFileSync(path.join(root,name.slice(1)))});
    if(fallback)return fallback(route);
    throw Error("Unmocked font-test endpoint: "+name);
  }
  return {fixture,requests,policy,release:()=>{for(const resolve of releases.splice(0))resolve();}};
}
module.exports={FONT_PATHS,rawFont,productionCSP,createFontAssets};
