// Baja de Overture Maps (datos abiertos) los locales de hostelería de España → es.ndjson.  (2026-12-04)
// Coge siempre la última publicación. Lee solo los trozos del fichero que caen en España.
import {asyncBufferFromUrl,parquetMetadataAsync,parquetReadObjects} from 'hyparquet'
import zlib from 'zlib'; import fs from 'fs'
const B='https://overturemaps-us-west-2.s3.amazonaws.com/', T=async u=>(await fetch(B+u)).text()
const rel=[...(await T('?list-type=2&delimiter=/&prefix=release/')).matchAll(/<Prefix>(release\/\d{4}[^<]+)<\/Prefix>/g)].map(m=>m[1]).sort().pop()
console.log('Publicación',rel)
const ks=[...(await T('?list-type=2&prefix='+rel+'theme=places/type=place/')).matchAll(/<Key>([^<]+)<\/Key><LastModified>[^<]*<\/LastModified>.*?<Size>(\d+)/g)].map(m=>[m[1],+m[2]])
const E=[[-9.6,35.1,4.4,43.9],[-18.4,27.5,-13.3,29.5]], compressors={ZSTD:i=>new Uint8Array(zlib.zstdDecompressSync(i))}
const M={}, sel=[]
for(const [k,s] of ks){ const f=await asyncBufferFromUrl({url:B+k,byteLength:s}), m=await parquetMetadataAsync(f); M[k]={f,m}; let row=0
  for(const g of m.row_groups){ const st=p=>g.columns.find(c=>c.meta_data.path_in_schema.join('.')===p)?.meta_data.statistics
    const a=['bbox.xmin','bbox.ymin','bbox.xmax','bbox.ymax'].map(st), R=Number(g.num_rows)
    if(E.some(e=>a[0].min_value<=e[2]&&a[2].max_value>=e[0]&&a[1].min_value<=e[3]&&a[3].max_value>=e[1]))sel.push([k,row,row+R]); row+=R } }
const out=fs.createWriteStream(process.argv[2]||'es.ndjson'); let n=0,i=0,fallos=0
const columns=['id','confidence','websites','emails','phones','addresses','names','operating_status','taxonomy','bbox','brand']
async function w(){ while(i<sel.length){ const [k,a,b]=sel[i++]; let rows
  for(let z=0;z<4;z++){try{rows=await parquetReadObjects({file:M[k].f,metadata:M[k].m,columns,rowStart:a,rowEnd:b,compressors});break}catch(e){if(z==3){fallos++;console.log('FALLO',a,e.message)}await new Promise(r=>setTimeout(r,2000))}}
  for(const r of rows||[]){ const d=r.addresses?.[0], h=r.taxonomy?.hierarchy||[]; if(d?.country!=='ES'||h[0]!=='food_and_drink')continue; n++
    out.write(JSON.stringify({id:r.id,c:r.confidence,w:r.websites,e:r.emails,p:r.phones,d,n:r.names?.primary,o:r.operating_status,h,x:r.bbox?.xmin,y:r.bbox?.ymin,m:r.brand?.names?.primary})+'\n') } } }
await Promise.all(Array.from({length:8},w)); await new Promise(r=>out.end(r)); console.log('Locales',n,'fallos',fallos)
if(n<100000||fallos>3)process.exit(2)
