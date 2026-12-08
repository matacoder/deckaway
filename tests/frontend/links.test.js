const {tunnelState,deckHasLink}=require("../../frontend/links.js");
const t=(text,args=[])=>text.replace(/\{(\d)\}/g,(_,i)=>args[i]);

test("a link row says whether the computer holds its connection to the server",()=>{
  expect(tunnelState({connected:true},t)).toEqual({text:"На связи",tone:"ok"});
  expect(tunnelState({connected:false,error:"TimeoutError"},t)).toEqual({text:"Нет связи: TimeoutError",tone:"warn"});
  expect(tunnelState({connected:false,error:""},t).text).toBe("Подключается…");
  expect(tunnelState({connected:true,refused:true},t).tone).toBe("bad");
});

test("only a computer without its own link is offered one",()=>{
  expect(deckHasLink({url:"http://100.68.39.62:8790",urls:["http://100.68.39.62:8790"]})).toBe(false);
  expect(deckHasLink({url:"http://100.68.39.62:8790",urls:["tunnel://"+"a".repeat(16)]})).toBe(true);
  expect(deckHasLink({url:"tunnel://"+"a".repeat(16)})).toBe(true);
});
