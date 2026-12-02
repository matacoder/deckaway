const {boxTable}=require('../../frontend/screen');

// As Claude Code draws a Markdown table: a centred header, a cell going on over two lines of its row.
const TABLE=[
  "  Где расходятся:",
  "  ┌──────────────┬──────────┬────────┐",
  "  │    Вопрос    │  Fable   │ Codex  │",
  "  ├──────────────┼──────────┼────────┤",
  "  │ Поисковик,   │ Typesense│ Open   │",
  "  │ когда растём │          │ Search │",
  "  ├──────────────┼──────────┼────────┤",
  "  │ Нагрузка     │ ~150/с   │ ~830/с │",
  "  └──────────────┴──────────┴────────┘",
  "  Вопросы к тебе:",
];

test("a box table is read back into rows, a wrapped cell joined into one",()=>{
  expect(boxTable(TABLE,0)).toBeNull();
  expect(boxTable(TABLE,1)).toEqual({end:8,rows:[
    ["Вопрос","Fable","Codex"],
    ["Поисковик, когда растём","Typesense","Open Search"],
    ["Нагрузка","~150/с","~830/с"],
  ]});
});

test("a table still being written is drawn as far as it goes, with the agent's status below it",()=>{
  expect(boxTable(TABLE.slice(0,6),1)).toEqual({end:5,rows:[["Вопрос","Fable","Codex"],["Поисковик, когда растём","Typesense","Open Search"]]});
  const writing=[...TABLE.slice(0,5),"","✻ Cogitating… (12s)","────────","❯ "];
  expect(boxTable(writing,1)).toEqual({end:4,rows:[["Вопрос","Fable","Codex"],["Поисковик,","Typesense","Open"]]});
});

test("rounded corners count; a row with another number of cells ends the table, the rest stays text",()=>{
  const rounded=TABLE.map(l=>l.replace("┌","╭").replace("┐","╮").replace("└","╰").replace("┘","╯"));
  expect(boxTable(rounded,1).rows).toHaveLength(3);
  const ragged=[...TABLE];ragged[4]="  │ one │ two │";
  expect(boxTable(ragged,1)).toEqual({end:3,rows:[["Вопрос","Fable","Codex"]]});
  expect(boxTable(["  ┌──┐","  └──┘"],0)).toBeNull();
});
