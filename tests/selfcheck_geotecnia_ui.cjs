const {chromium}=require('playwright');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const fixture=JSON.parse(execFileSync('py',['-3.12','-c',`import runpy,json
from sincal.stratigraphy import StratigraphyReport
from sincal.web.services import Services
h=runpy.run_path('tests/test_stratigraphy_geotecnia_model.py')['record']()
r=StratigraphyReport('GCH','',[h])
print(json.dumps({'report':r.to_dict(),**Services.describe_stratigraphy(r)}))`],{encoding:'utf8'}));
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});try{
 const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',route=>{const name=new URL(route.request().url()).pathname.slice(1);const file=path.resolve(__dirname,'../sincal/web/static',name);return route.fulfill({body:name?fs.readFileSync(file):'<main id="main"></main>',contentType:name?'text/javascript':'text/html'});});
 await page.goto('http://sincal.test/');
 await page.evaluate(async fixture=>{
 const {renderStratigraphy}=await import('/stratigraphy.js');
 const node=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;};
 const project={stratigraphy:fixture,prospecciones:{report:{profiles:[],source:'geophysical fixture'}}};
 await renderStratigraphy({project,node,button:(text,fn)=>{const b=node('button',text);b.onclick=fn;return b;},section:()=>{const s=node('section');document.querySelector('main').append(s);return s;},api:async()=>fixture,notify:()=>{},changed:()=>{},current:()=>true});
 },fixture);
 await page.getByText('Pasadas y recuperación — no son los límites de los estratos',{exact:true}).click();
 assert(await page.getByText('Recuperación no publicada. No se completa con cero ni se calcula desde fotografías.').isVisible());
 assert(await page.getByRole('button',{name:'Insertar este sondaje en AutoCAD / ZWCAD'}).isDisabled());
 const pending=page.waitForEvent('download');await page.getByRole('button',{name:'Guardar reconocimiento'}).click();
 const stream=await(await pending).createReadStream(),chunks=[];for await(const c of stream)chunks.push(c);
 const saved=JSON.parse(Buffer.concat(chunks));assert.equal(saved.geophysics.source,'geophysical fixture');assert.equal(saved.reports[0].boreholes[0].tests[0].recovered,'');assert.deepEqual(errors,[]);
 console.log('OK: missing recovery, review gate and joint export.');
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
