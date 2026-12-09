const assert = require("node:assert/strict");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { chromium } = require(process.env.TRAVELAPP_PLAYWRIGHT || "playwright");
const ffmpeg = execFileSync(process.env.TRAVELAPP_PYTHON || ".venv/Scripts/python.exe", ["-c", "from backend.core import executable; print(executable('ffmpeg'))"], {encoding:"utf8"}).trim();
const media = execFileSync(ffmpeg, ["-v","error","-f","lavfi","-i","color=c=red:s=160x90:r=24:d=3","-an","-c:v","libx264","-threads","1",
 "-movflags","frag_keyframe+empty_moov","-f","mp4","pipe:1"]);
const project = {id:"example",name:"Speed fixture",folders:["C:/media"],settings:{},updated:""};
const source = {id:"video",kind:"video",path:"C:/media/test.mp4",duration_ms:3000,width:160,height:90,day:null,capture:null,timestamps:{}};
let film = {schema_version:1,kind:"travel",project_id:project.id,folders:project.folders,style:"Dynamic",seed:0,snap:true,duration_ms:750,
 music:{path:"C:/media/music.wav",length_ms:750,start_ms:0,end_ms:750,waveform:[]},audio_analysis:{beats:[],energy:[],tempo:null},
 render:{width:160,height:90,fps:24},clips:[{id:"shot",media_id:source.id,path:source.path,kind:"video",duration_ms:750,timeline_ms:0,
 source_in_ms:0,source_out_ms:750,fit:"fit",transition:"cut",title:""}]};
film.duration_ms=film.music.length_ms=film.music.end_ms=4500;
film.clips[0].duration_ms=2000;
film.clips.push({...film.clips[0],id:"second",timeline_ms:2000,duration_ms:2500});
film.audio_analysis.beats=[650,3000];
const png = execFileSync(ffmpeg, ["-v","error","-f","lavfi","-i","color=c=green:s=24x24:d=0.1",
 "-frames:v","1","-threads","1","-c:v","png","-f","image2pipe","pipe:1"]);
let job;
(async () => {
 const browser = await chromium.launch({executablePath:process.env.TRAVELAPP_CHROME,headless:true});
 try {
  const page = await browser.newPage();
  page.setDefaultTimeout(8000);
  page.on("pageerror", error => console.error(error));
  await page.route("http://localhost/**", async route => {
   const url = new URL(route.request().url()).pathname;
   if (url === "/" || url.startsWith("/assets/"))
     return route.fulfill({path:path.resolve("frontend/dist", url === "/" ? "index.html" : url.split("/").pop())});
   if (url.endsWith("/overlay-assets")) return route.fulfill({json:{asset:"a".repeat(64)+".png"}});
   if (url.endsWith("/overlay-raster")) return route.fulfill({body:png,contentType:"image/png"});
   if (url.endsWith("/jobs/preview") && route.request().method()==="POST") {
    job={id:"overlay-preview",action:"preview",project:project.id,options:{},status:"done",message:"Finished",progress:100,logs:[],
      result:{preview:"/clip.mp4"}};
    return route.fulfill({json:{...job,status:"running"}});
   }
   if (url.startsWith("/api/jobs/")) return route.fulfill({json:job});
   if (url === "/clip.mp4") return route.fulfill({body:media,contentType:"video/mp4"});
   if (url.includes("/source-preview/")) return route.fulfill({json:{url:"/clip.mp4"}});
   if (url.endsWith("/edits/travel") && route.request().method() === "PUT") film = route.request().postDataJSON().edit;
   const values = {"/api/projects":[project],"/api/status":{source:"C:/media",output:"C:/export",library_low_quality:false,tools:{}},
     "/api/tree":null,"/api/projects/example":project,"/api/projects/example/media":[source],"/api/projects/example/edits/travel":film,
     "/api/projects/example/edits/book":null};
   return route.fulfill({json:url in values ? values[url] : []});
  });
  const button = name => page.getByRole("button", {name,exact:true});
  async function open() {
   await page.goto("http://localhost/");
   await button("Open").click();
   await button("Film editor").click();
  }
  await open();

  const field = name => page.getByLabel(name,{exact:true});
  const count = wanted => page.waitForFunction(n => document.querySelectorAll(".overlay-segment").length === n, wanted);
  async function commit(input, value) { await input.fill(value); await input.blur(); }
  const openMore = async () => {
   if (await button("More").getAttribute("aria-expanded") === "false") await button("More").click();
  };
  const toolbar = page.locator(".overlay-text-toolbar");
  const toolbarBounds = () => toolbar.evaluate(node => {
   const {height} = node.getBoundingClientRect();
   return {height,fits:node.scrollWidth <= node.clientWidth,
    buttonRows:new Set([...node.querySelectorAll(":scope > div > button, .overlay-background-tools > button")]
      .map(button=>Math.round(button.getBoundingClientRect().top))).size};
  });
  await button("Add Text Overlay").click();
  await count(1);
  assert.equal(await button("More").getAttribute("aria-expanded"),"false");
  assert.equal(await field("Overlay start (s)").count(),0);
  assert.ok(await page.locator(".compact-overlay-properties").evaluate(node=>node.getBoundingClientRect().height <= 46));
  assert.deepEqual(await toolbarBounds(),{height:30,fits:true,buttonRows:1});
  await field("Overlay text").fill("繁體中文");
  await field("Overlay text").press("Enter");
  await page.locator(".overlay-segment").getByText(/繁體中文/).waitFor();
  await button("Expand text").click();
  await commit(field("Multiline text"),"挪威旅行・第一天\nNorway");
  await field("Multiline text").focus();
  await page.keyboard.press("Escape");
  assert.equal(await field("Multiline text").isVisible(),false);
  assert.equal(await field("Overlay text").getAttribute("readonly"),"");
  assert.equal(await field("Overlay text").inputValue(),"挪威旅行・第一天 ↵ Norway");
  await button("Text color settings").click();
  assert.equal(await field("Background color HEX").isVisible(),false);
  await field("Text color").fill("#123456");
  assert.equal(await field("Text color HEX").inputValue(),"#123456");
  await commit(field("Text color HEX"),"#ff3300");
  await commit(field("Text opacity (%)"),"88");
  await button("Background settings").click();
  assert.equal(await field("Text opacity (%)").isVisible(),false);
  await field("Background color").fill("#456789");
  assert.equal(await field("Background color HEX").inputValue(),"#456789");
  await commit(field("Background color HEX"),"#20334a");
  await commit(field("Background opacity (%)"),"63");
  await commit(field("Padding"),"21");
  await commit(field("Corner radius"),"19");
  await button("Background box").click();
  assert.equal(await button("Background box").getAttribute("aria-pressed"),"false");
  await button("Undo").click();
  assert.equal(await button("Background box").getAttribute("aria-pressed"),"true");
  await button("Redo").click();
  assert.equal(await button("Background box").getAttribute("aria-pressed"),"false");
  await button("Background settings").click();
  assert.equal(await field("Enable background").isChecked(),false);
  assert.equal(await field("Background color HEX").inputValue(),"#20334a");
  assert.equal(await field("Background opacity (%)").inputValue(),"63");
  assert.equal(await field("Padding").inputValue(),"21");
  assert.equal(await field("Corner radius").inputValue(),"19");
  await field("Enable background").check();
  await page.keyboard.press("Escape");
  await button("Bold").click();
  assert.equal(await button("Bold").getAttribute("aria-pressed"),"true");
  await openMore();
  await field("Overlay font").selectOption("cjk");
  await field("Overlay alignment").selectOption("left");
  await field("Italic").check();
  await field("Visible").uncheck();
  await field("Visible").check();
  await button("Copy").click();
  assert.equal(await button("Paste Overlay").isEnabled(),true);
  await button("More").click();
  assert.equal(await page.getByRole("group",{name:"Advanced overlay settings"}).isVisible(),false);
  if (process.env.TRAVELAPP_UI_SCREENSHOTS)
   await page.locator(".overlay-controls").screenshot({path:path.join(process.env.TRAVELAPP_UI_SCREENSHOTS,"travelapp-v129-desktop.png")});
  await page.setViewportSize({width:760,height:800});
  const compact = await toolbarBounds();
  assert.ok(compact.fits && compact.height <= 100, JSON.stringify(compact));
  await button("Background settings").click();
  const popup = page.getByRole("dialog",{name:"Background settings"});
  const box = await popup.boundingBox();
  assert.ok(box.x >= 0 && box.y >= 0 && box.x+box.width <= 760 && box.y+box.height <= 800, JSON.stringify(box));
  if (process.env.TRAVELAPP_UI_SCREENSHOTS)
   await page.screenshot({path:path.join(process.env.TRAVELAPP_UI_SCREENSHOTS,"travelapp-v129-narrow.png")});
  await popup.getByLabel("Enable background").focus();
  await page.keyboard.press("Escape");
  assert.equal(await popup.isVisible(),false);
  assert.equal(await button("Background settings").evaluate(node=>node === document.activeElement),true);
  await page.setViewportSize({width:1280,height:720});
  await page.locator(".overlay-segment").getByText(/挪威旅行/).waitFor();
  await page.locator('.overlay-controls input[type=file]').setInputFiles({name:"logo.png",mimeType:"image/png",buffer:png});
  await button("Replace image").waitFor();
  await count(2);
  assert.equal(await page.locator(".overlay-lane").count(),2);
  await button("Rotate image 90°").click();
  await page.locator(".overlay-placement .overlay-raster").first().waitFor();
  const move = page.getByRole("button",{name:"Select and move logo.png",exact:true});
  const video = await page.locator(".video-frame").boundingBox();
  async function drag(locator, dx, dy=0) {
   await locator.scrollIntoViewIfNeeded();
   const box=await locator.boundingBox(), x=box.x+box.width/2, y=box.y+box.height/2;
   await page.mouse.move(x,y);
   await page.mouse.down();
   await page.mouse.move(x+dx,y+dy,{steps:8});
   await page.mouse.up();
  }
  await drag(move,video.width*.08,video.height*.08);
  assert.ok(Number(await field("X (%)").inputValue())>24);
  await drag(page.getByRole("button",{name:"Resize overlay"}),-video.width*.12,video.height*.03);
  assert.ok(Number(await field("WIDTH (%)").inputValue())<55);
  await button("Undo").click();
  assert.equal(await field("WIDTH (%)").inputValue(),"60");
  await button("Redo").click();
  const lane=await page.locator(".overlay-lane").first().boundingBox();
  await drag(page.getByRole("button",{name:/logo\.png/}).filter({has:page.locator("span")}).first(),lane.width*575/4500);
  assert.equal(await field("Overlay start (s)").inputValue(),"0.65");
  await commit(field("Overlay end (s)"),"3");
  assert.equal(await field("Overlay duration (s)").inputValue(),"2.35");
  await button("Send to Back").click();
  assert.equal(await field("Overlay track").inputValue(),"0");
  await button("Duplicate").click();
  await count(3);
  await button("Delete overlay").click();
  await count(2);
  await button("Undo").click();
  await count(3);
  await button("Redo").click();
  await count(2);
  await button("Build playback preview").click();
  const player=page.locator(".video-frame video");
  await player.waitFor();
  await page.waitForFunction(()=>document.querySelector(".video-frame video")?.readyState>=2);
  await player.evaluate(async node=>{window.overlayPlayer=node;node.muted=true;await node.play();});
  const select=field("Select overlay");
  const textId=await select.locator("option").nth(1).getAttribute("value");
  await select.selectOption(textId);
  assert.equal(await button("More").getAttribute("aria-expanded"),"false");
  assert.equal(await field("Overlay text").inputValue(),"挪威旅行・第一天 ↵ Norway");
  await commit(field("Font size"),"74");
  await page.getByText("前一版",{exact:true}).waitFor();
  assert.ok(await player.evaluate(node=>window.overlayPlayer===node&&!node.paused));
  const save=page.waitForResponse(response=>response.url().endsWith("/edits/travel")&&response.request().method()==="PUT");
  await button("Save JSON").click();
  assert.ok((await save).ok());
  assert.equal(film.overlays.length,2);
  assert.equal(film.overlays[0].text_color,"#ff3300");
  assert.equal(film.overlays[0].background_opacity,.63);
  assert.equal(film.overlays[0].background_color,"#20334a");
  assert.equal(film.overlays[0].text_opacity,.88);
  assert.equal(film.overlays[0].padding,21);
  assert.equal(film.overlays[0].radius,19);
  assert.equal(film.overlays[0].bold,true);
  assert.equal(film.overlays[0].italic,true);
  assert.equal(film.overlays[0].align,"left");
  assert.equal(film.overlays[0].font_family,"cjk");
  assert.equal(film.overlays[0].text,"挪威旅行・第一天\nNorway");
  assert.equal(film.overlays[1].rotation,90);
  await open();
  await count(2);
  await field("Select overlay").selectOption(textId);
  assert.equal(await button("More").getAttribute("aria-expanded"),"false");
  assert.equal(await field("Font size").inputValue(),"74");
  await openMore();
  await commit(field("Overlay end (s)"),"0.65");
  await button("Edit on canvas").click();
  const track = layer => page.locator(`[data-overlay-layer="${layer}"]`);
  const textSegment = page.locator(".overlay-segment.text .overlay-segment-label").filter({hasText:"挪威旅行"});
  async function cross(from, to) {
   await textSegment.scrollIntoViewIfNeeded();
   const [origin, target] = await Promise.all([track(from).boundingBox(), track(to).boundingBox()]);
   await drag(textSegment, 0, target.y - origin.y);
  }
  await cross(1,0);
  assert.equal(await field("Overlay track").inputValue(),"0");
  assert.equal(await track(0).locator(".overlay-segment").count(),2);
  await drag(textSegment,lane.width*575/4500);
  assert.equal(await field("Overlay start (s)").inputValue(),"0");
  await button("Add Overlay Track").click();
  await cross(0,2);
  assert.equal(await field("Overlay track").inputValue(),"2");
  await drag(textSegment,lane.width*575/4500);
  assert.equal(await field("Overlay start (s)").inputValue(),"0.65");
  assert.equal(await field("Overlay end (s)").inputValue(),"1.3");
  await cross(2,0);
  assert.equal(await field("Overlay track").inputValue(),"2");
  await field("Add to track").selectOption("0");
  await button("Add Text Overlay").click();
  await count(3);
  assert.equal(await field("Overlay text").inputValue(),"Text");
  assert.equal(await button("More").getAttribute("aria-expanded"),"false");
  await openMore();
  assert.equal(await field("Overlay track").inputValue(),"0");
  assert.equal(await field("Overlay end (s)").inputValue(),"0.65");
  await commit(field("Overlay end (s)"),"1.2");
  assert.equal(await field("Overlay end (s)").inputValue(),"0.65");
  await commit(field("Title or caption"),"Whole clip");
  await button("Full clip caption").click();
  assert.equal(await button("Full clip caption").getAttribute("aria-pressed"),"true");
  await button("Undo").click();
  assert.equal(await button("Full clip caption").getAttribute("aria-pressed"),"false");
  await button("Redo").click();
  const updated = page.waitForResponse(response=>response.url().endsWith("/edits/travel")&&response.request().method()==="PUT");
  await button("Save JSON").click();
  assert.ok((await updated).ok());
  assert.equal(film.clips[0].title_full_clip,true);
  assert.equal(film.overlays.filter(item=>item.layer===0).length,2);
  await open();
  await count(3);
  assert.equal(await button("Full clip caption").getAttribute("aria-pressed"),"true");
  assert.equal(await track(2).locator(".overlay-segment").count(),1);
  console.log("Chromium passed compact overlay layouts, popovers, formatting and persistence, undo/redo, image editing, canvas and timeline interactions, and continuous playback.");

 } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
