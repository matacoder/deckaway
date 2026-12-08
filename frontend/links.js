// Links without Tailscale (integrations/tunnel.py): a computer dials this server's public https address
// and keeps the connection, so neither Tailscale nor an open port is needed. This server makes one-time codes;
// the panel of the computer that should dial pastes one. Bundled before app.js.
let tunnelSeq=0;

// What a link row says. Pure for tests.
function tunnelState(link,translate){
  if(link.refused)return {text:translate("Сервер больше не знает этот компьютер"),tone:"bad"};
  if(link.connected)return {text:translate("На связи"),tone:"ok"};
  return {text:link.error?translate("Нет связи: {0}",[link.error]):translate("Подключается…"),tone:"warn"};
}

async function loadTunnels(){
  const seq=++tunnelSeq;
  try{
    const data=await gatewayApi("/api/tunnels");
    if(seq===tunnelSeq)renderTunnels(data.links||[]);
  }catch(e){if(seq===tunnelSeq)$("tunnel_links").replaceChildren()}
}
function renderTunnels(links){
  $("tunnel_links").replaceChildren(...links.map(link=>{
    const state=tunnelState(link,tr),meta=[hostPort(link.url).replace(/:80$|:443$/,""),link.via&&tr("через {0}",[link.via])].filter(Boolean).join(" · ");
    return hubRow({title:link.name||hostPort(link.url),meta,status:state.text,tone:state.tone,
      actions:[labelledButton(tr("Отключить"),"",()=>forgetTunnel(link),link.name||link.url)]});
  }));
}
async function makeTunnelCode(){
  const button=$("tunnel_invite");button.disabled=true;
  try{
    const {code}=await gatewayApi("/api/tunnel_invite",{origin:location.origin});
    $("tunnel_code").value=code;$("tunnel_code_row").hidden=false;$("tunnel_code").select();
  }catch(e){toast(e.message)}finally{button.disabled=false}
}
async function joinServer(){
  const button=$("tunnel_join_save");button.disabled=true;
  try{
    const data=await gatewayApi("/api/tunnel_connect",{code:$("tunnel_join_code").value.trim(),via:$("tunnel_via").value.trim()});
    $("tunnel_join_code").value="";renderTunnels(data.links||[]);toast(tr("Компьютер подключён к серверу"),"success");
    setTimeout(loadTunnels,3000);
  }catch(e){toast(e.message)}finally{button.disabled=false}
}
async function forgetTunnel(link){
  if(!await confirmAction(tr("Отключить от «{0}»?",[link.name||link.url]),{text:tr("Сервер перестанет видеть этот компьютер через интернет; другие пути к нему останутся."),confirm:tr("Отключить"),danger:true}))return;
  try{renderTunnels((await gatewayApi("/api/tunnel_forget",{id:link.id})).links||[])}catch(e){toast(e.message)}
}
// A computer this server already reaches (by Tailscale) gets its own link too, from here in one step.
async function linkDeck(deck){
  try{await gatewayApi("/api/decks_link",{id:deck.id,origin:location.origin});toast(tr("«{0}» теперь связан и без Tailscale",[deck.name]),"success");setTimeout(loadDeckSettings,3000)}
  catch(e){toast(e.message)}
}
function deckHasLink(deck){return [deck.url,...(deck.urls||[])].some(u=>String(u).startsWith("tunnel://"))}

if(typeof module!=="undefined")module.exports={tunnelState,deckHasLink};
