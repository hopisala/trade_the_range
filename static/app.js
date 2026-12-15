"use strict";
const $ = id => document.getElementById(id);
const boards = {sh:"沪市主板", sz:"深市主板", gem:"创业板", star:"科创板", bj:"北交所"};
for(const [id,name] of Object.entries(boards)){
  $("all").insertAdjacentHTML("beforebegin", `<label><input type="checkbox" id="${id}" checked>${name}</label>`);
}
const ids = ["n","score","cap","lowOnly","below","amp","bonus","step","depth", ...Object.keys(boards)];
function settings(){
  return Object.fromEntries(ids.map(id=>[id, $(id).type==="checkbox" ? $(id).checked : Number($(id).value)]));
}
const escapeText = s => String(s).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
const percent = v => v==null ? "未形成" : v.toFixed(1)+"%";
const date = v=>v.slice(0,4)+"-"+v.slice(4,6)+"-"+v.slice(6);
let data, params, selected, results=[], page=0, order="score", direction=-1, query="", version=0;
const size=9;
function notice(s){
  $("notice").textContent=s;
  $("notice").hidden=!s;
}
async function api(url,body){
  const res=await fetch(url,body ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)} : {});
  if(!res.headers.get("content-type")?.includes("application/json")) throw Error("服务异常，请检查本地终端");
  const json=await res.json();
  if(json.error && !res.ok) throw Error(json.error);
  return json;
}
async function scan(){
  const token=++version;
  const p=settings(), demo=$("source").value;
  const q=new URLSearchParams({demo,n:p.n,step:p.step,depth:p.depth,amp:p.amp,bonus:+p.bonus}).toString();
  try {
    $("apply").disabled=true;
    if(q!==query){
      const next=await api("/api/scan?"+q);
      if(token!==version)return;
      data=next;
      query=q;
    }
    params=p;
    localStorage.setItem("range-settings",JSON.stringify(p));
    $("status").textContent=`${data.message}　${date(data.dates.at(-1))}　·　${p.n} 日　·　已计算 ${data.items.length} 只　·　缺数据或停牌 ${data.skipped} 只`;
    notice(demo==="1" ? "当前为模拟数据，仅演示筛选。点击「同步行情」获取真实 A 股数据，首次下载 20 日约需 5 分钟。" : data.warnings.join(" · "));
    filter();
  }catch(error){
    if(token!==version)return;
    $("status").textContent="未加载结果";
    data=null;query="";results=[];page=0;render();notice(error.message);
  }finally{if(token===version)$("apply").disabled=false;}
}
function filter(){
  if(!data)return;
  const p=params, search=$("search").value.trim().toLowerCase();
  results=data.items.filter(r=>p[r.board] && r.score>=p.score &&
    (!p.lowOnly || (r.position!=null && (p.below || r.position>=0) && r.position<=p.cap+1e-8)) &&
    (r.symbol+r.name).toLowerCase().includes(search));
  const val=r=>order==="turns"?r.pivots.length:r[order];
  results.sort((a,b)=>val(a)==null ? +(val(b)!=null) : val(b)==null ? -1 : direction*(val(a)-val(b)));
  page=0;
  render();
}
function trend(candles){
  const prices=candles.map(c=>c[3]);
  const min=Math.min(...prices), span=Math.max(...prices)-min;
  const points=prices.map((v,i)=>[i*84/(prices.length-1),span ? 26-(v-min)*24/span : 14]);
  return `<svg viewBox="-1 0 86 28" aria-label="观察期收盘价走势">
    <polyline points="${points.join(" ")}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>
  </svg>`;
}
function render(){
  const rows=results.slice(page*size,(page+1)*size);
  $("count").textContent=results.length+" 只";
  $("paging").textContent=`第 ${rows.length?page+1:0} / ${Math.ceil(results.length/size)} 页`;
  $("prev").disabled=page===0;
  $("next").disabled=(page+1)*size>=results.length;
  $("download").disabled=!results.length;
  const tbody=document.querySelector("tbody");
  tbody.innerHTML=rows.map((r,i)=>`<tr tabindex="0">
    <td>${page*size+i+1}</td>
    <td><b>${escapeText(r.name)}</b><small>${escapeText(r.symbol)}</small></td>
    <td class="trend">${trend(r.candles)}</td>
    <td><em>${r.score.toFixed(1)}</em></td><td>${r.price.toFixed(2)}</td>
    <td>${percent(r.position)}</td><td>${r.pivots.length}</td>
    <td><span class="up">${r.up}</span> / <span class="down">${r.down}</span></td></tr>`).join("") ||
    '<tr><td colspan="8" class="empty">暂无结果，请检查行情、降低评分门槛或关闭低位筛选。</td></tr>';
  if(!rows.length){
    $("detail").innerHTML='<div class="empty">选中股票后查看区间和评分</div>';
    return;
  }
  [...tbody.rows].forEach((tr,i)=>{
    tr.onclick=()=>{
      tbody.querySelector(".picked")?.classList.remove("picked");
      tr.classList.add("picked");
      selected=rows[i].symbol;
      chart(rows[i]);
    };
    tr.onkeydown=e=>{if(e.key==="Enter")tr.click()};
  });
  tbody.rows[Math.max(0,rows.findIndex(r=>r.symbol===selected))].click();
}
function chart(r){
  const w=500,h=245,c=r.candles,dx=436/c.length;
  const hi=Math.max(...c.map(b=>b[1])),lo=Math.min(...c.map(b=>b[2]));
  const x=i=>10+(i+.5)*dx,y=v=>22+190*(hi-v)/(hi-lo||1);
  let svg="";
  if(r.position!=null){
    svg+=`<rect x="10" width="436" y="${y(r.high)}" height="${y(r.low)-y(r.high)}" fill="#fff1ef"/>`;
    for(const v of [r.low,r.high])svg+=`<path d="M10 ${y(v)}h436" stroke="#d5807c" stroke-dasharray="4 3"/>`;
  }
  for(let i=0;i<=4;i++){
    const v=hi-(hi-lo)*i/4;
    svg+=`<path d="M10 ${y(v)}h436" stroke="#dadbde" opacity=".55"/><text x="498" y="${y(v)+4}" text-anchor="end">${v.toFixed(2)}</text>`;
  }
  const bw=Math.min(dx*.58,16);
  c.forEach(([o,high,low,close],i)=>{
    const color=close>=o?"var(--up)":"var(--down)";
    svg+=`<path stroke="${color}" stroke-width="1.4" d="M${x(i)} ${y(high)}V${y(low)}"/><rect x="${x(i)-bw/2}" width="${bw}" y="${y(Math.max(o,close))}" height="${Math.max(1.5,Math.abs(y(o)-y(close)))}" fill="${close>=o?"white":color}" stroke="${color}" stroke-width="1.3"/>`;
    if(r.limits[i])svg+=`<circle cx="${x(i)}" cy="${r.limits[i]>0?y(high)-7:y(low)+7}" r="3.5" fill="${r.limits[i]>0?"var(--up)":"var(--down)"}"/>`;
  });
  const pivots=r.pivots.slice(-params.depth);
  svg+=`<polyline fill="none" stroke="#343640" stroke-width="1.5" stroke-linejoin="round" points="${pivots.map(i=>x(i)+","+y(c[i][3])).join(" ")}"/>`;
  for(const i of pivots)svg+=`<circle cx="${x(i)}" cy="${y(c[i][3])}" r="3.3" stroke="#343640" stroke-width="2" fill="white"/>`;
  for(let i=0;i<=4;i++){
    const j=Math.round(i*(c.length-1)/4);
    svg+=`<text x="${Math.max(20,x(j))}" y="240" text-anchor="middle">${date(data.dates[j]).slice(5)}</text>`;
  }
  const metric=(t,v)=>`<div><small>${t}</small><b>${v}</b></div>`;
  $("detail").innerHTML=`
    <div class="stock"><div><h2>${escapeText(r.name)}</h2><small>${escapeText(r.symbol)} · ${boards[r.board]}</small></div>
    <strong>${r.price.toFixed(2)}</strong><b class="${r.change>0?"up":r.change<0?"down":""}">${r.change>0?"+":""}${r.change.toFixed(2)}%</b></div>
    <div class="legend"><b>日 K · ${params.n} 日</b><span>○ 区间拐点　<span class="up">● 涨停</span>　<span class="down">● 跌停</span></span></div>
    <svg id="graph" viewBox="0 0 ${w} ${h}" fill="#73757c" font-size="12" aria-label="日K线与最近确认拐点">${svg}</svg>
    <div id="readout"></div>
    <div class="range"><div>区间位置 <b>${percent(r.position)}</b></div>
    ${r.position==null?"<small>至少需要两个已确认拐点</small>":`
    <div class="track"><i style="width:${params.lowOnly?params.cap:0}%"></i><b style="left:${Math.max(0,Math.min(100,r.position))}%"></b></div>
    <div><small>下沿 ${r.low.toFixed(2)}</small><small>上沿 ${r.high.toFixed(2)}</small></div>`}</div>
    <h2 class="total">评分明细 <em>${r.score.toFixed(1)}</em></h2>
    <div class="metrics">${metric("往返波动",r.parts[0])}${metric("振幅贡献",r.parts[1])}${metric("封板奖励",r.parts[2])}
    ${metric("有效反转",r.pivots.length+" 次")}${metric("往返占比",r.balance+"%")}${metric("平均振幅",r.amplitude+"%")}</div>`;
  function show(i){
    $("readout").textContent=date(data.dates[i])+"　"+c[i].map((v,k)=>"开高低收"[k]+" "+v.toFixed(2)).join("　");
  }
  $("graph").onpointermove=e=>{
    const box=$("graph").getBoundingClientRect();
    show(Math.min(c.length-1,Math.max(0,Math.floor(((e.clientX-box.left)*w/box.width-10)/dx))));
  };
  $("graph").onpointerleave=()=>show(c.length-1);
  show(c.length-1);
}
async function sync(start){
  $("refresh").disabled=true;
  try{
    let s=await api(start?"/api/refresh":"/api/status",start?{n:settings().n}:null);
    while(s.running){
      notice(s.message+"　·　首次同步需等待数分钟，已下载的日线会保留。");
      await new Promise(done=>setTimeout(done,1500));
      s=await api("/api/status");
    }
    if(s.error)throw Error(s.error);
    $("source").value="0";
    query="";
    await scan();
  }catch(e){notice(e.message)}
  finally{$("refresh").disabled=false;}
}
$("config").onsubmit=e=>{e.preventDefault();scan()};
$("refresh").onclick=()=>{if($("config").reportValidity())sync(true)};
$("source").onchange=scan;
$("lowOnly").onchange=()=>{$("below").disabled=$("cap").disabled=!$("lowOnly").checked};
$("all").onclick=()=>Object.keys(boards).forEach(id=>$(id).checked=true);
$("defaults").onclick=()=>{$("config").reset();$("lowOnly").onchange();$("search").value="";scan()};
$("prev").onclick=()=>{page--;render()};
$("next").onclick=()=>{page++;render()};
$("search").oninput=filter;
$("help").onclick=()=>$("about").showModal();
$("tune").onclick=()=>{
  $("advanced").hidden=!$("advanced").hidden;
  $("tune").setAttribute("aria-expanded",String(!$("advanced").hidden));
};
document.querySelectorAll("th[data-key]").forEach(th=>th.onclick=()=>{
  direction=order===th.dataset.key?-direction:th.dataset.key==="position"?1:-1;
  order=th.dataset.key;
  document.querySelectorAll("th[data-key]").forEach(h=>h.textContent=h.textContent.split(" ")[0]);
  th.textContent+=direction===1?" ↑":" ↓";
  filter();
});
$("download").onclick=()=>{
  const cell=v=>'"'+String(v??"").replace(/^[=+@-](?=\D)/,"'$&").replaceAll('"','""')+'"';
  const csv=[["行情","日期","代码","名称","板块","评分","价格","区间位置%","区间下沿","区间上沿","反转","平均振幅%","收盘涨停","收盘跌停"],
    ...results.map(r=>[data.message,data.dates.at(-1),r.symbol,r.name,boards[r.board],r.score,r.price,r.position?.toFixed(2),r.low,r.high,r.pivots.length,r.amplitude,r.up,r.down])];
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob(["\uFEFF"+csv.map(line=>line.map(cell).join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"}));
  a.download="range-"+data.dates.at(-1)+".csv";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
async function init(){
  try{
    const saved=JSON.parse(localStorage.getItem("range-settings")||"{}");
    for(const id of ids)if(id in saved)$(id)[$(id).type==="checkbox"?"checked":"value"]=saved[id];
    $("lowOnly").onchange();
    const s=await api("/api/status");
    $("source").value=s.cached?"0":"1";
    await scan();
    if(s.running)await sync(false);
  }catch(e){notice(e.message)}
}
init();
