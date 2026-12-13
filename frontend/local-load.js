// The load of the selected computer's local models: what runs now and the last hour or day by minute.
const LOAD_RANGES={60:1,1440:15};  // range in minutes -> minutes per bar
const localLoad={range:60,data:null,timer:0,pick:-1,busy:false};

// Bars over the range ending now; a day is cut into quarters of an hour so a phone still shows each bar.
function loadSeries(data,range){
  const step=LOAD_RANGES[range]||1,count=Math.ceil(range/step),end=data.minute+1;
  const bars=Array.from({length:count},(_,i)=>({start:end-(count-i)*step,requests:0,output:0,input:0,peak:0}));
  for(const [minute,requests,output,input,peak] of data.minutes||[]){
    const index=Math.floor((minute-(end-count*step))/step);
    const bar=bars[index];
    if(!bar)continue;
    bar.requests+=requests;bar.output+=output;bar.input+=input;bar.peak=Math.max(bar.peak,peak);
  }
  for(const bar of bars)bar.perMinute=bar.output/step;
  return {step,bars};
}
function loadTotals(bars){
  return bars.reduce((t,b)=>({requests:t.requests+b.requests,output:t.output+b.output,peak:Math.max(t.peak,b.peak)}),{requests:0,output:0,peak:0});
}
function loadTile(label,value,unit){
  const tile=el("div","load-tile");
  const number=el("span","load-value",value);
  if(unit)number.append(el("small","",unit));
  tile.append(number,el("span","load-label",label));
  return tile;
}
function loadTime(minute){
  return new Intl.DateTimeFormat(I18N.language,{hour:"2-digit",minute:"2-digit"}).format(new Date(minute*60000));
}
function loadNumber(value){return compactTokens(Math.round(value),I18N.language)}
function renderLoadTiles(now,totals){
  const day=localLoad.range===1440;
  $("local_load_tiles").replaceChildren(
    loadTile(tr("Генерирует сейчас"),new Intl.NumberFormat(I18N.language,{maximumFractionDigits:0}).format(now.tokens_per_second||0),tr("ток/с")),
    loadTile(tr("Запросов сейчас"),String(now.requests||0)),
    loadTile(tr("Агентов сейчас"),String(now.agents||0)),
    loadTile(tr(day?"Токенов за сутки":"Токенов за час"),loadNumber(totals.output)),
    loadTile(tr(day?"Запросов за сутки":"Запросов за час"),loadNumber(totals.requests)),
    loadTile(tr("Пик одновременно"),String(totals.peak))
  );
}
// One single-series bar chart: bars from the baseline, the top value named once at the left.
function loadChart(svg,bars,value,format){
  const width=Math.max(svg.clientWidth||svg.parentNode.clientWidth||300,120),height=72,top=12;
  const max=Math.max(1,...bars.map(value)),gap=bars.length>60?1:2,slot=width/bars.length;
  const ns="http://www.w3.org/2000/svg",node=(name,attrs)=>{const n=document.createElementNS(ns,name);for(const k in attrs)n.setAttribute(k,attrs[k]);return n};
  svg.setAttribute("viewBox",`0 0 ${width} ${height}`);svg.setAttribute("height",height);
  const parts=[node("line",{x1:0,x2:width,y1:top,y2:top,class:"load-grid"}),node("line",{x1:0,x2:width,y1:height-.5,y2:height-.5,class:"load-base"})];
  const label=node("text",{x:2,y:top-3,class:"load-axis"});label.textContent=format(max);parts.push(label);
  bars.forEach((bar,i)=>{
    const h=value(bar)?Math.max(2,(height-top)*value(bar)/max):0;
    if(!h)return;
    parts.push(node("rect",{x:i*slot+gap/2,y:height-h,width:Math.max(1,slot-gap),height:h,rx:Math.min(2,slot/3),
      class:"load-bar"+(i===localLoad.pick?" picked":"")}));
  });
  svg.replaceChildren(...parts);
}
function renderLoadReadout(series){
  const bar=series.bars[localLoad.pick];
  if(!bar){localText("local_load_readout",tr("Наведите или нажмите на столбик, чтобы увидеть минуту."));return}
  const when=series.step>1?loadTime(bar.start)+"–"+loadTime(bar.start+series.step):loadTime(bar.start);
  localText("local_load_readout",tr("{0} · {1} ток/мин · {2} запросов · до {3} одновременно",
    [when,loadNumber(bar.perMinute),bar.requests,bar.peak]));
}
function renderLocalLoad(){
  const data=localLoad.data,card=$("local_load_card");
  card.hidden=!data;
  if(!data)return;
  const now=data.now||{},series=loadSeries(data,localLoad.range);
  localText("local_load_status",now.requests||now.leases?tr("Работает: {0}",[(now.models||[]).join(", ")||"—"]):tr("Сейчас простаивает"));
  $("local_load_status").className="card-status "+(now.requests||now.leases?"ok":"idle");
  for(const b of card.querySelectorAll("[data-range]"))b.setAttribute("aria-pressed",String(Number(b.dataset.range)===localLoad.range));
  renderLoadTiles(now,loadTotals(series.bars));
  loadChart($("local_load_tokens"),series.bars,b=>b.perMinute,loadNumber);
  loadChart($("local_load_parallel"),series.bars,b=>b.peak,String);
  localText("local_load_from",loadTime(series.bars[0].start));
  renderLoadReadout(series);
}
function localLoadRange(range){localLoad.range=range;localLoad.pick=-1;renderLocalLoad()}
function localLoadPoint(event){
  const svg=event.currentTarget,box=svg.getBoundingClientRect(),data=localLoad.data;
  if(!data||!box.width)return;
  const count=loadSeries(data,localLoad.range).bars.length;
  localLoad.pick=Math.min(count-1,Math.max(0,Math.floor((event.clientX-box.left)/box.width*count)));
  renderLocalLoad();
}
async function refreshLocalLoad(){
  clearTimeout(localLoad.timer);
  if(!localSetupVisible()||localLoad.busy)return;
  const deck=selectedDeck;
  localLoad.busy=true;
  try{
    const data=await api("/api/local_load");
    if(deck!==selectedDeck)return;
    const used=data.minutes?.length||data.now?.requests||data.now?.leases;
    localLoad.data=used?data:null;
  }catch{if(deck===selectedDeck)localLoad.data=null}
  finally{localLoad.busy=false}
  renderLocalLoad();
  // A running answer changes every second; an idle model is looked at again less often.
  if(localSetupVisible())localLoad.timer=setTimeout(refreshLocalLoad,localLoad.data?.now?.requests?2000:10000);
}
function resetLocalLoad(){clearTimeout(localLoad.timer);localLoad.data=null;localLoad.pick=-1;renderLocalLoad()}
if(typeof module!=="undefined")module.exports={loadSeries,loadTotals};
