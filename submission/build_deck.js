const pptxgen = require("pptxgenjs");
const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.33 x 7.5
pres.title = "Amber Procurement Suite";
const INK="14213D", AMB="E8890C", PAPER="FFFFFF", MUTE="5B6577", TINT="F1F3F7", RED="B3261E", GRN="2E7D32";
const H="Cambria", B="Calibri";
const W=13.33;

function title(s, t, dark){ s.addText(t,{x:0.6,y:0.4,w:12.1,h:0.9,fontFace:H,fontSize:36,bold:true,color:dark?PAPER:INK,isTextBox:true,margin:0,valign:"top"}); }
function foot(s,n){ s.addText("Amber Procurement Suite  |  Track 03  |  "+n,{x:0.6,y:7.0,w:8,h:0.3,fontSize:10,color:MUTE,fontFace:B,isTextBox:true,margin:0}); }
function card(s,x,y,w,h,head,body,opts={}){
  s.addShape(pres.shapes.ROUNDED_RECTANGLE,{x,y,w,h,fill:{color:opts.fill||TINT},line:{color:opts.fill||TINT},rectRadius:0.12});
  s.addText(head,{x:x+0.25,y:y+0.18,w:w-0.5,h:0.5,fontFace:H,fontSize:20,bold:true,color:opts.hc||INK,isTextBox:true,margin:0,valign:"top"});
  s.addText(body,{x:x+0.25,y:y+0.75,w:w-0.5,h:h-0.9,fontFace:B,fontSize:15,color:opts.bc||INK,isTextBox:true,margin:0,valign:"top",paraSpaceAfter:6});
}
function stat(s,x,y,w,num,label,col){
  s.addText(num,{x,y,w,h:0.9,fontFace:H,fontSize:48,bold:true,color:col||AMB,isTextBox:true,margin:0});
  s.addText(label,{x,y:y+0.95,w,h:0.7,fontFace:B,fontSize:15,color:INK,isTextBox:true,margin:0,valign:"top"});
}

// 1 Title
let s=pres.addSlide(); s.background={color:INK};
s.addText("Amber Procurement Suite",{x:0.8,y:2.0,w:11.5,h:1.2,fontFace:H,fontSize:54,bold:true,color:PAPER,isTextBox:true,margin:0});
s.addText("Three specialist agents Amber can rely on, and one decision with every number cited: level the bids, check the submittal, forecast the delay, price the trade-off",{x:0.8,y:3.3,w:10.5,h:1.2,fontFace:B,fontSize:24,color:"D7DCE8",isTextBox:true,margin:0,valign:"top"});
s.addText("Kaya AI Grand Challenge  |  Track 03: Vertical Agents",{x:0.8,y:5.6,w:11,h:0.4,fontFace:B,fontSize:16,color:AMB,bold:true,isTextBox:true,margin:0});
s.addText("[[TEAM NAME]]     [[MEMBERS]]",{x:0.8,y:6.1,w:11.5,h:0.4,fontFace:B,fontSize:14,color:"D7DCE8",isTextBox:true,margin:0});
s.addNotes("Replace [[TEAM NAME]] with your team name and [[MEMBERS]] with member names and affiliations before submitting.");

// 2 Problem
s=pres.addSlide(); s.background={color:PAPER}; title(s,"One missed exclusion costs weeks");
stat(s,0.6,1.7,3.6,"$412k","Alder's headline price, lowest of three bids");
stat(s,4.6,1.7,3.6,"$496k","What it really costs once the four exclusions are priced",RED);
stat(s,8.6,1.7,4.1,"3rd","Alder's rank after leveling, down from 1st");
card(s,0.6,4.1,5.9,2.6,"Bids are not comparable","Exclusions hide on a qualifications page. Scope, lead time, validity and terms differ. Estimators level by hand, over days.");
card(s,6.8,4.1,5.9,2.6,"Cheapest is not buyable","The cheapest compliant-looking bid can fail the spec, or miss the need-by date. Each check lives in a different document and team.");
foot(s,2); s.addNotes("Numbers are from our synthetic sample project (fictional vendors).");

// 3 Suite + flow
s=pres.addSlide(); s.background={color:TINT}; title(s,"Three specialists, one pipeline");
const boxes=[["Bid leveling","level_bids","Common scope, hidden exclusions, priced gaps, award range"],["Spec compliance","check_submittal_compliance","Requirement by requirement, spec clause and page cited"],["Delivery risk","assess_delivery_risk","P50/P80/P90 arrival, project-finish impact, ranked"]];
boxes.forEach((b,i)=>{const x=0.6+i*4.25; s.addShape(pres.shapes.ROUNDED_RECTANGLE,{x,y:1.8,w:3.7,h:2.9,fill:{color:PAPER},line:{color:PAPER},rectRadius:0.12,shadow:{type:"outer",color:"000000",opacity:0.12,blur:8,offset:2,angle:90}});
  s.addText(b[0],{x:x+0.25,y:1.95,w:3.2,h:0.5,fontFace:H,fontSize:22,bold:true,color:INK,isTextBox:true,margin:0});
  s.addText(b[1],{x:x+0.25,y:2.5,w:3.2,h:0.4,fontFace:"Courier New",fontSize:12,color:AMB,bold:true,isTextBox:true,margin:0});
  s.addText(b[2],{x:x+0.25,y:3.0,w:3.2,h:1.5,fontFace:B,fontSize:16,color:INK,isTextBox:true,margin:0,valign:"top"});
  if(i<2) s.addText("→",{x:x+3.7,y:2.8,w:0.55,h:0.6,fontSize:30,bold:true,color:AMB,align:"center",isTextBox:true,margin:0});});
s.addShape(pres.shapes.ROUNDED_RECTANGLE,{x:0.6,y:5.1,w:12.1,h:1.6,fill:{color:INK},line:{color:INK},rectRadius:0.12});
s.addText([{text:"decide_package  ",options:{fontFace:"Courier New",bold:true,color:AMB}},{text:"levels the bids, checks every submittal, forecasts every bid, and returns one decision with options, a break-even $/day of delay, specialist disagreements and ready-to-send vendor requests. A bid that fails the spec is never recommended.",options:{color:PAPER}}],{x:0.9,y:5.25,w:11.5,h:1.3,fontFace:B,fontSize:17,isTextBox:true,margin:0,valign:"middle"});
foot(s,3);

// 4 agent layer
s=pres.addSlide(); s.background={color:PAPER}; title(s,"An agent loop that learns");
const AC=[
  [0.6,  1.5,"ToolRegistry",    "Catalog of 6 specialists with their I/O contracts. The orchestrator reads it to decide what to call — only tools whose required inputs are present.",{}],
  [4.71, 1.5,"CaseMemory",      "Prior outcomes and corrections injected into the LLM extraction prompt. 'Alder was 93% late last time' appears on the next run.",{}],
  [8.82, 1.5,"OutcomeLearner",  "Records actual deliveries and corrections. Exports them back as calibration data for the next lead-time run. No retraining.",{}],
  [0.6,  4.3,"Orchestrator",    "ReAct loop: the LLM picks the next tool from those with present inputs, or says done. Hard step cap; already-called tools excluded.",{fill:INK,hc:AMB,bc:PAPER}],
  [4.71, 4.3,"EscalationPolicy","Single source for on-time, at-risk, and confidence thresholds. Tightens by 5% per prior correction — a system that has been wrong becomes more conservative.",{fill:INK,hc:AMB,bc:PAPER}],
  [8.82, 4.3,"ModelCascade",    "Run any specialist with Haiku first. Confidence below threshold: re-run with Sonnet. Records both scores.",{fill:INK,hc:AMB,bc:PAPER}],
];
AC.forEach(([x,y,h,b,opts])=>card(s,x,y,3.9,2.6,h,b,opts));
foot(s,4);

// 5 design rule
s=pres.addSlide(); s.background={color:PAPER}; title(s,"The model reads. Code decides.");
card(s,0.6,1.7,5.9,4.9,"LLM: extraction only",["What does the bid say about seismic?","What does the submittal state for bus material?","Each answer carries a verbatim quote."].map((t,i,a)=>({text:t,options:{bullet:true,breakLine:i<a.length-1}})));
card(s,6.8,1.7,5.9,4.9,"Code: every decision",["Quote must appear verbatim in the document, or it is dropped","Page and row locators come from the file, not the model","Totals, leveling and unit conversion are computed","Delivery risk uses no LLM at all"].map((t,i,a)=>({text:t,options:{bullet:true,breakLine:i<a.length-1}})),{fill:INK,hc:AMB,bc:PAPER});
foot(s,5); s.addNotes("This is the core trust argument. A fabricated source cannot survive the quote check.");

// 5 bid leveling chart
s=pres.addSlide(); s.background={color:PAPER}; title(s,"Bid leveling reorders the field");
s.addChart(pres.charts.BAR,[{name:"Headline total",labels:["Alder","Cobalt","Brightline"],values:[412000,437800,468500]},{name:"Leveled price (mid)",labels:["Alder","Cobalt","Brightline"],values:[496250,456300,468500]}],
 {x:0.6,y:1.5,w:7.4,h:5.2,barDir:"col",chartColors:[ "9AA5B8",AMB],showLegend:true,legendPos:"b",legendFontFace:B,legendFontSize:12,showValue:true,dataLabelFontFace:B,dataLabelFontSize:11,dataLabelFormatCode:"$#,##0",
  catAxisLabelFontFace:B,catAxisLabelFontSize:13,valAxisLabelFontFace:B,valAxisLabelFontSize:11,valAxisMinVal:0,valGridLine:{color:"D9DDE5",size:0.5},catGridLine:{style:"none"},valAxisLabelFormatCode:"$#,##0"});
card(s,8.4,1.5,4.3,5.2,"What it found",["Alder: witness test, seismic, freight and startup all excluded, priced from peers","Cobalt: aluminum bus in lieu of copper, 25% cancellation charge, partial metering","Brightline: complete, but 40 weeks misses the need-by date"].map((t,i,a)=>({text:t,options:{bullet:true,breakLine:i<a.length-1}})));
foot(s,6); s.addNotes("Synthetic sample project. Leveled prices match hand calculation in tests.");

// 6 compliance
s=pres.addSlide(); s.background={color:TINT}; title(s,"Compliance with the receipts");
const rows=[["Requirement","Spec","Submittal","Result"],["Bus material","copper (2.1.C)","aluminum, tin-plated","Deviates"],["Breaker type","draw-out (2.1.G)","fixed molded-case","Deviates"],["Lineup length","<= 240 in","19.5 ft = 234 in (B) / 252 in (C)","B ok, C deviates"],["Arc-flash switch","must be provided","silent","Missing, critical"],["Warranty","24 months","12 months","Deviates"]];
s.addTable(rows.map((r,i)=>r.map((c,j)=>({text:c,options:{fontFace:B,fontSize:15,bold:i===0,color:i===0?PAPER:(j===3&&i>0?(c.startsWith("B ok")?INK:RED):INK),fill:{color:i===0?INK:PAPER},valign:"middle"}}))),{x:0.6,y:1.6,w:12.1,colW:[2.6,2.8,4.4,2.3],rowH:0.62,border:{type:"solid",color:"D9DDE5",pt:0.75}});
s.addText("Units are converted in code (ft to in, kA to A, years to months). Incompatible or missing units return \"unclear\" and go to a person. Every row cites the spec page and the submittal page.",{x:0.6,y:5.7,w:12.1,h:1.0,fontFace:B,fontSize:17,color:INK,isTextBox:true,margin:0,valign:"top"});
foot(s,7);

// 7 delivery risk
s=pres.addSlide(); s.background={color:PAPER}; title(s,"Delay, traced to the project finish");
card(s,0.6,1.6,5.9,2.5,"Forecast, not a guess","Arrival is a distribution (P50/P80/P90) from the vendor's own slip history. With under 5 records it falls back to pooled history or a stated prior, and says so.");
card(s,6.8,1.6,5.9,2.5,"Schedule-aware","Delay is pushed through predecessor logic. A late item with float moves nothing; one on the critical path moves the finish day for day (tested).");
card(s,0.6,4.4,5.9,2.3,"Never guesses a link","POs link by explicit activity id, else a conservative name match. Ambiguous items are flagged for a person, not forced.",{fill:INK,hc:AMB,bc:PAPER});
card(s,6.8,4.4,5.9,2.3,"Actions with evidence","Each action cites its trigger: for example P(late) 93% and an 80th-percentile slip, with the PO row and schedule row quoted.");
foot(s,8);


// 7b priced trade-off
s=pres.addSlide(); s.background={color:PAPER}; title(s,"No clean winner? It prices the choice");
const xs=[0,2000,4000,6000,8000,10000,12000];
s.addChart(pres.charts.LINE,[{name:"Brightline: compliant, 36 d expected slip",labels:xs.map(x=>"$"+(x/1000)+"k"),values:xs.map(x=>468500+36.4*x)},{name:"Alder: submittal unchecked, 31.5 d",labels:xs.map(x=>"$"+(x/1000)+"k"),values:xs.map(x=>496250+31.5*x)}],
 {x:0.6,y:1.5,w:7.4,h:5.2,chartColors:["9AA5B8",AMB],lineSize:3,lineDataSymbol:"none",showLegend:true,legendPos:"b",legendFontFace:B,legendFontSize:12,catAxisTitle:"Cost of one day of project delay",showCatAxisTitle:true,catAxisTitleFontSize:12,
  catAxisLabelFontFace:B,catAxisLabelFontSize:12,valAxisLabelFontFace:B,valAxisLabelFontSize:11,valAxisLabelFormatCode:"$#,##0",valAxisMinVal:450000,valAxisMaxVal:900000,valGridLine:{color:"D9DDE5",size:0.5},catGridLine:{style:"none"},valAxisTitle:"Price + expected delay cost",showValAxisTitle:true,valAxisTitleFontSize:12});
card(s,8.4,1.5,4.3,5.2,"Break-even: $5,663/day",["Alder costs $27,750 more and saves 4.9 days of expected slip","Below $5,663/day: Brightline. Above: Alder","Cobalt is the only likely on-time bid but fails 6 spec lines, so it is never eligible","Type your $/day in the report: the ranking recalculates. Same in Excel"].map((t,i,a)=>({text:t,options:{bullet:true,breakLine:i<a.length-1}})));
foot(s,9); s.addNotes("Every number is computed: leveled price + mean project slip from the Monte Carlo x $/day. Synthetic sample.");

// 7c disagreements
s=pres.addSlide(); s.background={color:TINT}; title(s,"When two specialists disagree, it says so");
card(s,0.6,1.6,5.9,2.4,"Price vs compliance","Leveling ranks Cobalt first ($456,300). Compliance finds 6 mandatory problems, one critical. Resolved: compliance wins, every time.");
card(s,6.8,1.6,5.9,2.4,"Promise vs forecast","Alder quotes 36 weeks: on time on paper. Its own 14 past orders say P50 arrival 17 days after need-by, P(late) 93%. Resolved: the forecast wins, and the vendor is asked for a committed date.");
card(s,0.6,4.3,5.9,2.4,"Cautions a buyer misses",["Alder already has a busway PO at critical risk","Cobalt's 14-day price lapses on the order date"].map((t,i,a)=>({text:t,options:{bullet:true,breakLine:i<a.length-1}})),{fill:INK,hc:AMB,bc:PAPER});
card(s,6.8,4.3,5.9,2.4,"Ready-to-send vendor requests","One email per vendor, each ask quoting the clause or bid line it comes from. Written by code; never leaks peer prices or our forecast (tested).");
foot(s,10);

// 7d eight bids
s=pres.addSlide(); s.background={color:PAPER}; title(s,"Eight bids, planted traps, all caught");
const tr=[["Trap in the bid tab","What the suite does"],["Osprey: line items sum to $544k, total says $548k","Arithmetic mismatch, sent to a person"],["Ridgeline: freight included on p.1, excluded on p.2","Contradiction, treated as partial and priced"],["Pinecrest: warranty gap no other bid prices","Lower-bound price, quote requested"],["Meridian: own seismic adder; aluminum windings","Vendor adder used; fails compliance"],["Northgate: 34,500 V vs 34.5 kV required","Converted in code: compliant"],["Quarry: price valid 10 days","Lapses before order date, flagged"],["Kestrel: already late on a live switchgear PO","Vendor exposure caution"]];
s.addTable(tr.map((r,i)=>r.map(c=>({text:c,options:{fontFace:B,fontSize:14,bold:i===0,color:i===0?PAPER:INK,fill:{color:i===0?INK:(i%2?PAPER:TINT)},valign:"middle"}}))),{x:0.6,y:1.5,w:12.1,colW:[6.6,5.5],rowH:0.52,border:{type:"solid",color:"D9DDE5",pt:0.75}});
s.addText("Decision: recommend Northgate, and name Pinecrest as $57,000 cheaper if its submittal passes. Model calls for 8 bids + 4 submittals: 13 (spec read once).",{x:0.6,y:6.05,w:12.1,h:0.8,fontFace:B,fontSize:16,bold:true,color:INK,isTextBox:true,margin:0,valign:"top"});
foot(s,11); s.addNotes("Second synthetic project, data/sample_transformers. Answer key computed independently in the generator.");

// 8 trust
s=pres.addSlide(); s.background={color:INK}; title(s,"We tested that it refuses to make things up",true);
const t=[["Fake total price","Rejected, bid excluded from ranking"],["Invented inclusion","Treated as a gap, never as included"],["Invented vendor name","Flagged unverified"],["Invented spec requirement","Dropped"],["Fake submittal quote","Never compliant, sent to a person"],["Unpriceable gap","Lower bound, human required"]];
t.forEach((r,i)=>{const col=i%2, row=Math.floor(i/2); const x=0.6+col*6.15, y=1.7+row*1.55;
 s.addShape(pres.shapes.ROUNDED_RECTANGLE,{x,y,w:5.95,h:1.35,fill:{color:"1F2F55"},line:{color:"1F2F55"},rectRadius:0.1});
 s.addText(r[0],{x:x+0.25,y:y+0.15,w:5.4,h:0.45,fontFace:H,fontSize:19,bold:true,color:AMB,isTextBox:true,margin:0});
 s.addText(r[1],{x:x+0.25,y:y+0.62,w:5.4,h:0.6,fontFace:B,fontSize:16,color:PAPER,isTextBox:true,margin:0,valign:"top"});});
s.addText("Each case is an automated test that injects the hallucination. 325 tests pass, across two sample projects and the full agent layer.",{x:0.6,y:6.4,w:12,h:0.45,fontFace:B,fontSize:16,italic:true,color:"D7DCE8",isTextBox:true,margin:0});
foot(s,12);

// 9 Amber + build
s=pres.addSlide(); s.background={color:PAPER}; title(s,"Built for Amber to call");
card(s,0.6,1.6,3.9,3.2,"MCP servers","Four tools over stdio. Errors come back as structured results with a human hand-off, never as crashes.");
card(s,4.7,1.6,3.9,3.2,"One envelope","Result, findings with verified sources and confidence, handoff, warnings, tokens, latency, cost.");
card(s,8.8,1.6,3.9,3.2,"Runs anywhere","Claude by default. Any OpenAI-compatible local model for private deployment. Disk cache for repeat runs.");
s.addText([{text:"Setup: ",options:{bold:true}},{text:"pip install -e .[dev,ui] then amber-suite ui. 6 model calls for 3 bids, 13 for 8 bids; cost computed from the rates you set; delivery risk makes no LLM calls (about 0.1 s).",options:{}}],{x:0.6,y:5.2,w:12.1,h:1.2,fontFace:B,fontSize:18,color:INK,isTextBox:true,margin:0,valign:"top"});
foot(s,13);

// 10 limits & next
s=pres.addSlide(); s.background={color:TINT}; title(s,"What is not done, and what is next");
card(s,0.6,1.6,5.9,5.0,"Honest limits",["Sample data is synthetic: two packages, 3 and 8 bids","Live-model accuracy is measured by amber-suite eval, reported separately","On-time thresholds (20% / 50%) are stated defaults, not calibrated","Local-model mode built but not yet benchmarked","Finish-to-start logic, calendar days; no OCR for scans"].map((t,i,a)=>({text:t,options:{bullet:true,breakLine:i<a.length-1}})));
card(s,6.8,1.6,5.9,5.0,"Round 2",["Product discovery for late or unavailable items","Live-model accuracy on real bid documents from construction projects","Benchmark open-weight models for private deployment","Test on messier real-world bid formats"].map((t,i,a)=>({text:t,options:{bullet:true,breakLine:i<a.length-1}})),{fill:INK,hc:AMB,bc:PAPER});
foot(s,14);

pres.writeFile({fileName:"Amber_Procurement_Suite_Deck.pptx"}).then(()=>console.log("ok"));
