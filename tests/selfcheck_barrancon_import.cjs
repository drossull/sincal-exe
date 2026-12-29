// Real saved recognition + real Services previews; native dialogs/CAD are not used.
// SINCAL_TEST_BARRANCON points to the locally supplied recognition JSON.
const {chromium}=require('playwright');
const fs=require('fs'),path=require('path'),assert=require('assert'),{spawnSync}=require('child_process');
const appRoot=path.resolve(process.env.SINCAL_TEST_APP_ROOT||path.join(__dirname,'..'));
const source=process.env.SINCAL_TEST_BARRANCON;
assert(source&&fs.existsSync(source),'Set SINCAL_TEST_BARRANCON to the saved Barrancon recognition');
const python=String.raw`
import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from sincal.stratigraphy import StratigraphyReport
from sincal.prospecciones import VsReport
from sincal.web.services import Services
sys.stdout.reconfigure(encoding='utf-8')
bundle=json.loads(Path(sys.argv[2]).read_text(encoding='utf-8-sig'))
reports=bundle['reports']
previews={r['sha256']:Services.describe_stratigraphy(StratigraphyReport.from_dict(r)) for r in reports}
geophysics=Services.describe_report(VsReport.from_dict(bundle['geophysics']))
print(json.dumps(dict(bundle=bundle,previews=previews,geophysics=geophysics),ensure_ascii=False))
`;
const backend=spawnSync('py',['-3.12','-c',python,appRoot,source],{encoding:'utf8',maxBuffer:40*1024*1024,windowsHide:true});
assert.equal(backend.status,0,backend.stderr);
const fixture=JSON.parse(backend.stdout),fileName=path.basename(source);

(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:1100}}),errors=[],calls=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('dialog',d=>d.accept());
  await page.route('**/*',async route=>{
   const p=new URL(route.request().url()).pathname;
   if(p.startsWith('/api/')){
    calls.push(p);let data={};
    if(p==='/api/preferences')data={theme:'dark',palette:'sincal',zoom:'100'};
    else if(['/api/palettes','/api/jobs','/api/maps','/api/dwgprops/engines'].includes(p))data=[];
    else if(p==='/api/shell-selection')data={selection:null};
    else if(p==='/api/files/choose'){
     assert.equal(route.request().postDataJSON().kind,'folder');
     data=[{id:'folder',name:'Barrancon',path:path.dirname(source)}];
    }else if(p==='/api/files/project')data={root:{id:'folder',name:'Barrancon',path:path.dirname(source)},entries:[
     {name:fileName,relative:fileName,path:source,grants:{session:'recognition'}}]};
    else if(p==='/api/files/json')data={name:fileName,value:fixture.bundle};
    else if(p==='/api/stratigraphy/preview'){
     const payload=route.request().postDataJSON();
     assert.equal(payload.table,false);
     data=fixture.previews[payload.report.sha256];assert(data,'Unknown source report');
    }else if(p==='/api/prospect/preview')data=fixture.geophysics;
    else if(p.startsWith('/api/cad/'))throw Error('This selfcheck must not access CAD');
    await route.fulfill({json:data});return;
   }
   const name=p==='/'?'index.html':p.slice(1),file=path.resolve(appRoot,'sincal/web/static',name);
   if(fs.existsSync(file)&&fs.statSync(file).isFile())await route.fulfill({body:fs.readFileSync(file),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
   else await route.fulfill({status:404,body:''});
  });
  await page.goto('http://sincal.test/#token=test');
  await page.locator('[data-page="project"]').click();
  await page.getByRole('button',{name:'Abrir carpeta de proyecto',exact:true}).click();
  await page.locator('#archivos-proyecto').getByText(fileName,{exact:true}).waitFor();
  await page.getByRole('button',{name:'Usar JSON',exact:true}).click();
  await page.locator('#notice').filter({hasText:/Reconocimiento incorporado|4 sondajes, 20 tramos Vs y 2 perfiles/}).waitFor();
  assert(calls.includes('/api/stratigraphy/preview')&&calls.includes('/api/prospect/preview'));
  await page.locator('[data-page="prospecciones"]').click();
  await page.locator('[data-page="stratigraphy"]').click();
  const select=page.locator('#estratigrafia-revision > label > select');
  try{await select.waitFor({timeout:10000});}catch(e){console.error({errors,body:(await page.locator('body').innerText()).slice(-6000)});throw e;}
  const choices=await select.locator('option').allTextContents();
  assert.equal(choices.length,4);
  assert.deepEqual(choices.map(s=>s.split(' · ')[0]),['S-34','S-34/35','S-35','S-7']);
  const observations=[];
  for(const hole of fixture.bundle.reports[0].boreholes){
   await page.locator('#estratigrafia-revision > label > select').selectOption(hole.key);
   const svg=page.locator('svg.stratigraphy-preview'),hasPreview=await svg.count();
   if(hole.name!=='S-7'||process.env.SINCAL_EXPECT_S7_PREVIEW==='1')assert.equal(hasPreview,1,`${hole.name}: missing preview`);
   const vs=page.locator('#estratigrafia-revision > details').filter({has:page.locator('summary',{hasText:'Vs por tramo — valores y rangos de la figura'})});
   await vs.locator('summary').click();
   assert.equal(await vs.locator('tbody tr').count(),hole.vs_bands.length);
   if(hasPreview){
    const texts=await svg.locator('text').allTextContents();
    for(const band of hole.vs_bands)assert(texts.some(t=>t.toUpperCase().includes(`VS = ${band.low}`)),`${hole.name}: Vs ${band.low} absent from drawing`);
   }
   const check=fixture.previews[fixture.bundle.reports[0].sha256].checks.find(c=>c.key===hole.key);
   observations.push({name:hole.name,preview:Boolean(hasPreview),vsBands:hole.vs_bands.length,errors:check.errors});
  }
  await page.locator('[data-page="prospect"]').click();
  await page.getByRole('heading',{name:'Perfiles geofísicos',exact:true}).waitFor();
  const details=page.locator('#arreglos > details');
  await details.first().waitFor();
  assert.equal(await details.count(),2);
  const summaries=await details.locator(':scope > summary').allTextContents();
  for(let i=0;i<2;i++){
   const part=details.nth(i),profile=fixture.bundle.geophysics.profiles[i];
   assert(summaries[i].startsWith(profile.name+' · '));
   assert.equal(await part.locator('svg.profile-preview').isVisible(),false);
   await part.locator(':scope > summary').click();
   assert.equal(await part.locator('svg.profile-preview').isVisible(),true);
   assert.equal(await part.locator('svg.profile-preview polyline').count(),1);
   assert.equal(await part.locator(':scope > .table-wrap tbody tr').count(),profile.layers.length);
   assert(await part.getByText(`Vs,30 oficial: ${profile.official_vs30}`,{exact:true}).isVisible());
  }
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({ok:true,appRoot,source,holes:observations,profiles:summaries,headless:true,screenshots:false,cadAccess:false},null,2));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
