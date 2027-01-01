// Precompute, for "how many A fit in B": outlines in km on an equal-area
// projection, true area ratio, and B split into equal patches the size of A.
import {createRequire} from "module"; import fs from "fs";
import {geoArea,geoCentroid,geoDistance,geoAzimuthalEqualArea,geoPath} from "d3-geo"; import {feature} from "topojson-client";
const require=createRequire(import.meta.url); const R=6371;
const world=feature(require("world-atlas/countries-50m.json"),require("world-atlas/countries-50m.json").objects.countries);
function load(name){const f=world.features.find(f=>f.properties.name===name); if(!f) throw Error("no "+name);
  let ps=(f.geometry.type==="Polygon"?[f.geometry.coordinates]:f.geometry.coordinates).map(c=>({type:"Polygon",coordinates:c}));
  ps.sort((a,b)=>geoArea(b)-geoArea(a)); const c=geoCentroid(ps[0]), r=Math.sqrt(geoArea(ps[0])/Math.PI);
  ps=ps.filter(p=>geoDistance(geoCentroid(p),c)<r*2+0.12);           // drop far overseas territory
  const g={type:"MultiPolygon",coordinates:ps.map(p=>p.coordinates)}; const gc=geoCentroid(g);
  const proj=geoAzimuthalEqualArea().rotate([-gc[0],-gc[1]]).translate([0,0]).scale(R).precision(1);
  const path=geoPath(proj).digits(0); const [[x0,y0],[x1,y1]]=path.bounds(g);
  const rings=g.coordinates.flat().map(r=>r.map(p=>proj(p)));
  return {name,d:path(g),area:geoArea(g)*R*R,box:[x0,y0,x1,y1],rings};}
const inside=(rings,x,y)=>{let k=false;for(const r of rings)for(let i=0,j=r.length-1;i<r.length;j=i++){const[a,b]=r[i],[c,d]=r[j];if((b>y)!==(d>y)&&x<(c-a)*(y-b)/(d-b)+a)k=!k}return k;};
const LAND={"United Kingdom":241930,France:549970,Greenland:2166086,Australia:7682300,Russia:16377742};
export function build(a,b,out){const A=load(a),B=load(b);A.area=LAND[a];B.area=LAND[b];const ratio=B.area/A.area,step=Math.sqrt(B.area/2200),cells=[];
  for(let y=B.box[1]+step/2;y<B.box[3];y+=step)for(let x=B.box[0]+step/2;x<B.box[2];x+=step)if(inside(B.rings,x,y))cells.push([x,y]);
  const n=Math.ceil(ratio-0.05),per=cells.length/ratio;
  let seeds=[cells[0]];while(seeds.length<n){let best=null,bd=-1;for(const c of cells){const d=Math.min(...seeds.map(s=>(s[0]-c[0])**2+(s[1]-c[1])**2));if(d>bd){bd=d;best=c}}seeds.push(best)}
  let own;for(let it=0;it<25;it++){const cap=seeds.map((_,i)=>Math.round((i+1)*per)-Math.round(i*per));own=Array(cells.length).fill(-1);
    const pr=[];cells.forEach((c,i)=>seeds.forEach((s,j)=>pr.push([(s[0]-c[0])**2+(s[1]-c[1])**2,i,j])));pr.sort((p,q)=>p[0]-q[0]);
    for(const[,i,j]of pr)if(own[i]<0&&cap[j]>0){own[i]=j;cap[j]--}
    cells.forEach((c,i)=>{if(own[i]<0)own[i]=n-1});
    seeds=seeds.map((s,j)=>{const m=cells.filter((_,i)=>own[i]===j);return m.length?[m.reduce((t,c)=>t+c[0],0)/m.length,m.reduce((t,c)=>t+c[1],0)/m.length]:s})}
  const order=seeds.map((s,i)=>i).sort((p,q)=>(seeds[p][1]-seeds[q][1])||0),rank=[];order.forEach((o,i)=>rank[o]=i);
  const r0=v=>Math.round(v);
  fs.writeFileSync(out,JSON.stringify({a:{name:a,d:A.d,box:A.box.map(r0),area:r0(A.area)},b:{name:b,d:B.d,box:B.box.map(r0),area:r0(B.area)},ratio:+ratio.toFixed(2),step:+step.toFixed(1),seeds:order.map(i=>seeds[i].map(r0)),cells:cells.map((c,i)=>[r0(c[0]),r0(c[1]),rank[own[i]]])}));
  console.log(a,r0(A.area),b,r0(B.area),"ratio",ratio.toFixed(2),"cells",cells.length)}
const D=process.argv[2]; for(const b of ["France","Greenland","Australia","Russia"]) build("United Kingdom",b,`${D}/uk-${b.toLowerCase()}.json`);
