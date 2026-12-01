// Browser-only measurements. No page data, drafts, paths or agent output enter the report.
function observeFrontendMetrics(){
  const data={supported:[],lcp:0,cls:0,longTasks:[],interactions:[],shifts:[]};
  let start=0,last=0,total=0;
  const observe=(type,callback,options={})=>{
    if(!PerformanceObserver.supportedEntryTypes?.includes(type))return;
    data.supported.push(type);
    new PerformanceObserver(list=>list.getEntries().forEach(callback)).observe({type,buffered:true,...options});
  };
  observe('largest-contentful-paint',e=>{data.lcp=e.startTime});
  observe('layout-shift',e=>{
    if(e.hadRecentInput)return;
    if(e.startTime-last>1000||e.startTime-start>5000){start=e.startTime;total=0}
    last=e.startTime;total+=e.value;data.cls=Math.max(data.cls,total);
    data.shifts.push({at:e.startTime,value:e.value});
  });
  observe('longtask',e=>data.longTasks.push({at:e.startTime,duration:e.duration}));
  observe('event',e=>{if(e.interactionId)data.interactions.push({id:e.interactionId,duration:e.duration})},{durationThreshold:16});
  window.__frontendMetrics=()=>{
    const interactions=new Map();
    for(const event of data.interactions)interactions.set(event.id,Math.max(interactions.get(event.id)||0,event.duration));
    const durations=[...interactions.values()].sort((a,b)=>b-a);
    return {...data,interactionP98:durations[Math.floor(durations.length/50)]||0,interactionCount:durations.length,
      navigation:performance.getEntriesByType('navigation').map(e=>({domContentLoaded:e.domContentLoadedEventEnd,load:e.loadEventEnd}))};
  };
}
module.exports={observeFrontendMetrics};
