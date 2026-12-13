const {loadSeries,loadTotals}=require("../../frontend/local-load.js");

test("an hour is sixty minute bars ending now",()=>{
  const series=loadSeries({minute:1000,minutes:[[1000,2,300,10,2],[941,1,60,0,1],[900,5,5,5,5]]},60);
  expect(series.bars).toHaveLength(60);
  expect(series.bars[59]).toMatchObject({start:1000,requests:2,output:300,peak:2,perMinute:300});
  expect(series.bars[0]).toMatchObject({start:941,output:60});
  expect(loadTotals(series.bars)).toEqual({requests:3,output:360,peak:2});
});

test("a day is quarter-hour bars with tokens per minute and the highest peak",()=>{
  const series=loadSeries({minute:1439,minutes:[[1439,1,150,0,1],[1430,1,150,0,4]]},1440);
  expect(series.bars).toHaveLength(96);
  expect(series.bars[95]).toMatchObject({output:300,perMinute:20,peak:4});
});
