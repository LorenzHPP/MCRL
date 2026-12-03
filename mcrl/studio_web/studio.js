"use strict";

const $ = (id) => document.getElementById(id);
const fps = 20;
const ghostColors = ["#b2f871","#79bafa","#ffa46b","#d3a6ff"];
const outcomes = {
  finish: "Ziel erreicht", fall: "Sturz", timeout: "Zeitlimit", invalid: "Ungültig",
  interrupted: "Unterbrochen", budget: "Trainingsende", open: "Läuft noch",
  off_track: "Strecke verlassen",
};
const defaultLook = {time: 6000, shot: "follow", shaders: null, skin: null, slim: false};
const state = {
  archives: [], archive: 0, rows: [], clip: null, clips: [], tick: 0, start: 0, end: 0, videoFps: 60,
  look: {...defaultLook}, skinName: "", native: true, playing: false, exporting: false,
  visible: 150, selection: 0, generation: 0, wantedFrame: 0, requesting: false,
  frameUrl: null,
};

async function request(path, data) {
  const options = data === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data),
  };
  const response = await fetch(path, options);
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.error || `Fehler ${response.status}`);
  }
  return response;
}

async function json(path, data) {
  return (await request(path, data)).json();
}

function notice(message = "") {
  $("notice").textContent = message;
  $("notice").hidden = !message;
}

function clock(tick) {
  const hundredths = Math.round(tick * 5);
  return [Math.floor(hundredths / 6000), Math.floor(hundredths / 100) % 60]
    .map((value) => String(value).padStart(2, "0")).join(":") +
    "." + String(hundredths % 100).padStart(2, "0");
}

const last = () => Math.max(0,...state.clips.map(({frames})=>frames.length-1));
const percent = (tick) => last() ? 100 * tick / last() : 0;
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const text = (tag, value, className) => {
  const element = document.createElement(tag);
  element.textContent = value;
  if (className) element.className = className;
  return element;
};

function preferenceKey() {
  return `mcrl-studio:${state.archives[state.archive]}:${state.clip.id}`;
}

function save() {
  if (!state.clip) return;
  try {
    localStorage.setItem(preferenceKey(), JSON.stringify({
      look: state.look, skinName: state.skinName, start: state.start, end: state.end, videoFps: state.videoFps,
    }));
  } catch { /* The editor still works for the current browser session. */ }
}

function restore() {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(preferenceKey()) || "{}"); } catch { /* use defaults */ }
  state.look = {...defaultLook, ...saved.look};
  state.skinName = saved.skinName || "";
  state.start = clamp(Math.round(saved.start ?? 0), 0, last());
  state.end = clamp(Math.round(saved.end ?? last()), state.start, last());
  state.videoFps = [20,30,60].includes(saved.videoFps) ? saved.videoFps : 60;
}

function library() {
  const query = $("filter").value.trim().toLocaleLowerCase();
  const rows = state.rows.filter(([id,track,outcome,,model,labels]) =>
    [`#${id}`,track,outcome,outcomes[outcome],model,labels].filter(Boolean).join(" ").toLocaleLowerCase().includes(query));
  $("episodeCount").textContent = String(rows.length);
  $("episodes").replaceChildren(...rows.slice(0, state.visible).map((row) => {
    const [id,track,outcome,ticks,,labels] = row;
    const button = text("button", "", "episode");
    button.type = "button";
    button.dataset.id = id;
    button.setAttribute("aria-current", String(state.clip?.id === id));
    const heading = text("div", "", "episode-main");
    heading.append(text("strong", track), text("span", `#${id}`));
    const detail = text("div", "", "episode-detail");
    const result = text("span", outcomes[outcome] || outcome, outcome === "finish" ? "success" : "");
    if (labels) result.title = labels;
    detail.append(result, text("span", `${(ticks/fps).toFixed(2)} s`));
    button.append(heading, detail);
    button.addEventListener("click", () => selectEpisode(id));
    const rowElement = text("div", "", "episode-row");
    const toggle = document.createElement("input");
    toggle.type = "checkbox";
    toggle.className = "episode-toggle";
    toggle.dataset.id = id;
    toggle.setAttribute("aria-label", `Versuch ${id} als Ghost auswählen`);
    toggle.addEventListener("change", ()=>queueGhost(id,toggle.checked));
    rowElement.append(button,toggle);
    return rowElement;
  }));
  updateLibrarySelection();
  if (!rows.length) $("episodes").append(text("p", "Keine passenden Versuche", "muted"));
  $("more").hidden = rows.length <= state.visible;
}

async function loadArchive(index, preferred) {
  stop();
  const selection = ++state.selection;
  state.archive = index;
  state.generation++;
  state.visible = 150;
  state.clip = null;
  state.clips = [];
  $("ghosts").hidden = true;
  $("frame").hidden = true;
  $("export").disabled = true;
  $("filter").value = "";
  try {
    const rows = await json(`/api/episodes?archive=${index}`);
    if (selection !== state.selection) return;
    state.rows = rows;
    library();
    const row = rows.find(([id]) => id === preferred) || rows.find((row) => row[2] === "finish") || rows[0];
    if (row) await selectEpisode(row[0]);
    else {
      $("clipTitle").textContent = "Archiv enthält noch keine Versuche";
      $("clipMeta").textContent = "";
    }
  } catch (error) { notice(error.message); }
}

async function selectEpisode(id) {
  stop();
  const selection = ++state.selection;
  state.generation++;
  $("frame").hidden = true;
  $("export").disabled = true;
  try {
    const clip = await json(`/api/episode?archive=${state.archive}&id=${id}`);
    if (selection !== state.selection) return;
    state.clip = clip;
    state.clips = [clip];
    restore();
    updateSelection();
    const active = $("episodes").querySelector('[aria-current="true"]');
    if (active) {
      const list = $("episodes");
      const distance = active.getBoundingClientRect().top-list.getBoundingClientRect().top;
      if (distance<0 || distance+active.offsetHeight>list.clientHeight) {
        list.scrollTop += distance-Math.max(0,(list.clientHeight-active.offsetHeight)/2);
      }
    }
    notice();
    lookControls();
    picture();
    showCuts();
    setTick(state.start);
    $("export").disabled = state.exporting;
  } catch (error) { notice(error.message); }
}

function updateLibrarySelection() {
  const ids = state.clips.map(({id})=>id);
  for (const button of $("episodes").querySelectorAll(".episode")) {
    button.setAttribute("aria-current", String(Number(button.dataset.id)===state.clip?.id));
    button.classList.toggle("overlay-selected",ids.length>1 && ids.includes(Number(button.dataset.id)));
  }
  for (const toggle of $("episodes").querySelectorAll(".episode-toggle")) {
    toggle.checked = ids.includes(Number(toggle.dataset.id));
    toggle.disabled = (toggle.checked && ids.length===1) || (!toggle.checked && ids.length===4);
  }
}

function updateSelection() {
  const clip = state.clip;
  const count = state.clips.length;
  const discipline = clip.discipline === "iceboat" ? "Iceboat" : "Parkour";
  $("clipTitle").textContent = count===1 ? `${clip.track} · Versuch ${clip.id}` : `${clip.track} · ${count} Versuche`;
  $("clipMeta").textContent = count===1 ? `${discipline} / ${outcomes[clip.outcome] || clip.outcome}` :
    `${discipline} / Synchron ab Start`;
  $("clipMeta").title = clip.model || discipline;
  $("ghosts").hidden = count===1;
  $("eventSource").hidden = count===1;
  $("ghosts").replaceChildren(...state.clips.map((run,i)=>{
    const chip = text("span","","ghost-chip");
    const dot = document.createElement("i");
    dot.style.backgroundColor = ghostColors[i];
    chip.append(dot,text("span",`#${run.id} · ${clock(run.frames.length-1)}`));
    return chip;
  }));
  $("total").textContent = `/ ${clock(last())}`;
  $("seek").max = last();
  $("cutIn").max = $("cutOut").max = last()/fps;
  $("ruler").replaceChildren(...Array.from({length:5},(_,i)=>text("span",clock(Math.round(last()*i/4)))));
  $("markers").replaceChildren(...clip.frames.filter(({events})=>events & (1|2|16)).map(({tick,events})=>{
    const mark = text("i","",events & 16 ? "finish" : events & 2 ? "landing" : "takeoff");
    mark.style.left = `${percent(tick)}%`;
    return mark;
  }));
  updateLibrarySelection();
}

let ghostQueue = Promise.resolve();
function queueGhost(id,checked) {
  const selection = state.selection;
  ghostQueue = ghostQueue.then(async ()=>{
    if (selection!==state.selection || !state.clip) return;
    const has = state.clips.some((clip)=>clip.id===id);
    if (checked===has) return;
    const before = last();
    try {
      if (checked) {
        if (state.clips.length>=4) throw new Error("Du kannst bis zu vier Versuche gleichzeitig abspielen.");
        const next = await json(`/api/episode?archive=${state.archive}&id=${id}`);
        if (selection!==state.selection) return;
        if (next.surface!==state.clip.surface) throw new Error("Wähle für den Vergleich Versuche mit derselben Streckengeometrie.");
        state.clips.push(next);
        if (state.clips.length===2) state.look.shot = "wide";
      } else {
        if (state.clips.length===1) return;
        state.clips = state.clips.filter((clip)=>clip.id!==id);
        state.clip = state.clips[0];
      }
      stop();
      state.generation++;
      state.start = Math.min(state.start,last());
      state.end = state.end===before ? last() : clamp(state.end,state.start,last());
      notice();
      updateSelection();
      lookControls();
      showCuts();
      setTick(state.tick);
    } catch (error) {
      notice(error.message);
      updateLibrarySelection();
    }
  });
}

function mapBoxes(g) {
  if (g.platforms) return g.platforms;
  const {originX: x,originZ: z,dx,dz,halfWidth: w,length,floor} = g;
  if (![x,z,dx,dz,w,length,floor].every(Number.isFinite)) return [];
  const xs = [x-4*dx-w*Math.abs(dz),x+(length+5)*dx+w*Math.abs(dz)];
  const zs = [z-4*dz-w*Math.abs(dx),z+(length+5)*dz+w*Math.abs(dx)];
  return [[Math.min(...xs),floor,Math.min(...zs),Math.max(...xs),floor,Math.max(...zs)]];
}

function drawMap() {
  if (!state.clip) return;
  const {width,height} = $("trajectory");
  const ctx = $("trajectory").getContext("2d");
  ctx.fillStyle = "#0b151d";
  ctx.fillRect(0,0,width,height);
  ctx.strokeStyle = "#182932";
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x=0; x<width; x+=32) {ctx.moveTo(x,0);ctx.lineTo(x,height);}
  for (let y=0; y<height; y+=32) {ctx.moveTo(0,y);ctx.lineTo(width,y);}
  ctx.stroke();
  const boxes = mapBoxes(state.clip.geometry);
  let minX=Infinity,minZ=Infinity,maxX=-Infinity,maxZ=-Infinity;
  function bounds(x,z) {
    minX=Math.min(minX,x); maxX=Math.max(maxX,x);
    minZ=Math.min(minZ,z); maxZ=Math.max(maxZ,z);
  }
  for (const [x,,z,x2,,z2] of boxes) {bounds(x,z);bounds(x2+1,z2+1);}
  for (const {frames} of state.clips) for (const {pos:[x,,z]} of frames) bounds(x,z);
  const scale = Math.min((width-130)/Math.max(1,maxZ-minZ),(height-90)/Math.max(1,maxX-minX));
  const pos = (x,z) => [width/2+(z-(minZ+maxZ)/2)*scale,height/2+(x-(minX+maxX)/2)*scale];
  for (const [x,,z,x2,,z2] of boxes) {
    const [px,py]=pos(x,z);
    ctx.fillStyle="#233b41";
    ctx.strokeStyle="#5b8890";
    ctx.lineWidth=2;
    ctx.fillRect(px,py,(z2+1-z)*scale,(x2+1-x)*scale);
    ctx.strokeRect(px,py,(z2+1-z)*scale,(x2+1-x)*scale);
  }
  const line = (frames,end,color,lineWidth) => {
    ctx.beginPath();
    ctx.strokeStyle=color;
    ctx.lineWidth=lineWidth;
    for (let i=0; i<=end; i++) {
      const [x,,z]=frames[i].pos;
      const point=pos(x,z);
      if (i===0) ctx.moveTo(...point); else ctx.lineTo(...point);
    }
    ctx.stroke();
  };
  for (const [i,{frames}] of state.clips.entries()) {
    ctx.globalAlpha=.35;
    line(frames,frames.length-1,ghostColors[i],2);
    ctx.globalAlpha=1;
    const tick=Math.min(state.tick,frames.length-1);
    const lower=Math.floor(tick);
    line(frames,lower,ghostColors[i],3);
    const [x,,z]=frames[lower].pos;
    const [nextX,,nextZ]=frames[Math.min(lower+1,frames.length-1)].pos;
    const fraction=tick-lower;
    const [px,py]=pos(x+(nextX-x)*fraction,z+(nextZ-z)*fraction);
    ctx.lineTo(px,py);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(px,py,6,0,Math.PI*2);
    ctx.fillStyle=ghostColors[i];
    ctx.fill();
  }
}

function setTick(value) {
  if (!state.clip) return;
  state.tick = clamp(value,0,last());
  $("seek").value = Math.round(state.tick);
  $("clock").textContent = $("monitorClock").textContent = clock(state.tick);
  $("playhead").style.left = `${percent(state.tick)}%`;
  $("seek").setAttribute("aria-valuetext", `Tick ${Math.round(state.tick)}, ${clock(state.tick)}`);
  drawMap();
  queueFrame();
}

function queueFrame() {
  if (!state.clip || !state.native || state.exporting) return;
  state.wantedFrame++;
  if (!state.requesting) void renderFrame();
}

function updateEngine(iris, active, count) {
  $("connection").textContent = "Minecraft verbunden";
  $("connectionDot").classList.add("ready");
  const label = $("monitorLabel");
  label.textContent = [active ? "Minecraft + Iris" : "Minecraft",
    count>1 ? `${count} Ghosts` : ""].filter(Boolean).join(" · ");
  label.previousElementSibling.classList.add("ready");
  $("irisState").textContent = active ? "Shader aktiv" : iris ? "Iris geladen" : "Iris optional";
  for (const option of $("shaders").options) option.disabled = option.value !== "client" && !iris;
  $("shaderHint").textContent = active ? "Der gewählte Shader wird mit exportiert." :
    "Shaderpack im Iris-Menü des Zuschauerclients auswählen.";
}

async function renderFrame() {
  const wanted = state.wantedFrame;
  const generation = state.generation;
  state.requesting = true;
  try {
    const response = await request("/api/frame",{archive:state.archive,episodes:state.clips.map(({id})=>id),
      tick:state.tick,scene:state.look});
    const image = await response.blob();
    if (state.native && generation === state.generation) {
      if (state.frameUrl) URL.revokeObjectURL(state.frameUrl);
      state.frameUrl = URL.createObjectURL(image);
      $("frame").src = state.frameUrl;
      $("frame").hidden = false;
      updateEngine(response.headers.get("X-MCRL-Iris")==="1",response.headers.get("X-MCRL-Shaders")==="1",
                   Number(response.headers.get("X-MCRL-Ghosts")));
    }
  } catch (error) {
    if (generation === state.generation) {
      $("connection").textContent = "Trajektorie verfügbar";
      $("connectionDot").classList.remove("ready");
      setMode(false);
      notice(`Minecraft-Vorschau: ${error.message}`);
    }
  } finally {
    state.requesting = false;
    if (wanted!==state.wantedFrame && state.native && state.clip && !state.exporting) void renderFrame();
  }
}

function setMode(native) {
  state.native = native;
  state.generation++;
  $("native").setAttribute("aria-pressed", String(native));
  $("map").setAttribute("aria-pressed", String(!native));
  $("frame").hidden = true;
  $("monitorLabel").textContent = "Trajektorie";
  $("monitorLabel").previousElementSibling.classList.remove("ready");
  if (native) {
    notice();
    queueFrame();
  }
}

function showCuts(writeInputs = true) {
  if (writeInputs) {
    $("cutIn").value = (state.start/fps).toFixed(2);
    $("cutOut").value = (state.end/fps).toFixed(2);
  }
  $("selectedRange").style.left = `${percent(state.start)}%`;
  $("selectedRange").style.width = `${percent(state.end)-percent(state.start)}%`;
  $("duration").textContent = `${Math.ceil((state.end-state.start+1)*state.videoFps/fps)} Frames im Clip`;
}

function cut(which,tick,writeInputs = true) {
  if (!state.clip || !Number.isFinite(tick)) return;
  if (which==="start") state.start = clamp(Math.round(tick),0,state.end);
  else state.end = clamp(Math.round(tick),state.start,last());
  showCuts(writeInputs);
  save();
}

let animation;
function stop() {
  state.playing = false;
  if (animation) cancelAnimationFrame(animation);
  $("play").classList.remove("playing");
  $("play").setAttribute("aria-label","Abspielen");
}

function play() {
  if (state.playing) { stop(); return; }
  if (!state.clip) return;
  if (state.tick<state.start || state.tick>=state.end) setTick(state.start);
  state.playing = true;
  $("play").classList.add("playing");
  $("play").setAttribute("aria-label","Pause");
  const base = state.tick;
  let origin;
  function advance(time) {
    origin ??= time;
    const outputFrame = Math.floor((time-origin)*state.videoFps*$("speed").value/1000);
    const tick = Math.min(state.end,base+outputFrame*fps/state.videoFps);
    if (tick!==state.tick) setTick(tick);
    if (tick===state.end) stop();
    else animation = requestAnimationFrame(advance);
  }
  animation = requestAnimationFrame(advance);
}

function picture() {
  const canvas = $("skinFace");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0,0,8,8);
  if (!state.look.skin) {
    ctx.fillStyle="#5f806c";ctx.fillRect(1,1,6,6);
    ctx.fillStyle="#182c2c";ctx.fillRect(2,4,1,1);ctx.fillRect(5,4,1,1);
    return;
  }
  const original = state.look.skin;
  const face = new Image();
  face.onload = () => {
    if (original!==state.look.skin) return;
    ctx.drawImage(face,8,8,8,8,0,0,8,8);
    ctx.drawImage(face,40,8,8,8,0,0,8,8);
  };
  face.src = "data:image/png;base64,"+original;
}

function lookControls() {
  $("shot").value = state.look.shot;
  $("daylight").value = state.look.time;
  const minutes = (Math.round(state.look.time*60/1000)+360)%1440;
  $("dayTime").textContent = `${String(Math.floor(minutes/60)).padStart(2,"0")}:${String(minutes%60).padStart(2,"0")}`;
  $("model").value = state.look.slim ? "slim" : "wide";
  $("frameRate").value = state.videoFps;
  $("shaders").value = state.look.shaders === null ? "client" : String(state.look.shaders);
  $("skinName").textContent = state.skinName || "PNG auswählen";
  $("clearSkin").hidden = !state.look.skin;
  document.querySelectorAll("[data-time]").forEach((button) =>
    button.setAttribute("aria-pressed",String(Number(button.dataset.time)===state.look.time)));
}

let lookTimer;
function editLook(update) {
  Object.assign(state.look,update);
  lookControls();
  save();
  state.generation++;
  clearTimeout(lookTimer);
  lookTimer = setTimeout(queueFrame,85);
}

async function skinFile() {
  const file = $("skinFile").files[0];
  if (!file) return;
  $("skinFile").value = "";
  if (file.size>49152) { notice("Der Skin muss ein 64 × 64 PNG sein."); return; }
  try {
    const image = await createImageBitmap(file);
    const valid = file.type==="image/png" && image.width===64 && image.height===64;
    image.close();
    if (!valid) throw new Error("Der Skin muss ein 64 × 64 PNG sein.");
    const bytes = new Uint8Array(await file.arrayBuffer());
    state.skinName = file.name;
    editLook({skin: btoa(Array.from(bytes,(byte) => String.fromCharCode(byte)).join(""))});
    picture();
    notice();
  } catch (error) { notice(error.message); }
}

async function exportClip() {
  if (!state.clip || state.exporting) return;
  stop();
  state.exporting = true;
  $("export").disabled = true;
  $("exportStatus").hidden = false;
  $("download").hidden = true;
  $("progress").hidden = false;
  $("progress").value = 0;
  $("exportMessage").textContent = "Minecraft-Renderer wird vorbereitet …";
  try {
    const {id} = await json("/api/export",{archive:state.archive,episodes:state.clips.map(({id})=>id),
      start:state.start,end:state.end,scene:state.look,fps:state.videoFps});
    for (;;) {
      const job = await json(`/api/export?id=${id}`);
      $("progress").max = job.total;
      $("progress").value = job.frames;
      $("exportMessage").textContent = `Rendern · ${job.frames} / ${job.total} Frames`;
      if (job.state==="error") throw new Error(job.error);
      if (job.state==="done") {
        $("exportMessage").textContent = `MP4 bereit · ${job.total} Frames · ${job.fps} FPS`;
        $("download").href = job.url;
        $("download").hidden = false;
        break;
      }
      await new Promise((resolve) => setTimeout(resolve,300));
    }
  } catch (error) {
    $("progress").hidden = true;
    $("exportMessage").textContent = `Export: ${error.message}`;
  } finally {
    state.exporting = false;
    $("export").disabled = false;
    queueFrame();
  }
}

const on = (id,event,handler) => $(id).addEventListener(event,handler);
on("archive","change",e=>loadArchive(Number(e.target.value)));
on("filter","input",()=>{state.visible=150;library();$("episodes").scrollTop=0;});
on("more","click",()=>{state.visible+=150;library();});
on("seek","input",e=>{stop();setTick(e.target.valueAsNumber);});
on("stepBack","click",()=>{stop();setTick(Math.round(state.tick)-1);});
on("stepForward","click",()=>{stop();setTick(Math.round(state.tick)+1);});
on("play","click",play);
on("native","click",()=>setMode(true));
on("map","click",()=>setMode(false));
on("cutIn","input",e=>cut("start",e.target.valueAsNumber*fps,false));
on("cutOut","input",e=>cut("end",e.target.valueAsNumber*fps,false));
on("cutIn","blur",()=>showCuts());
on("cutOut","blur",()=>showCuts());
on("markIn","click",()=>cut("start",state.tick));
on("markOut","click",()=>cut("end",state.tick));
on("daylight","input",e=>editLook({time:e.target.valueAsNumber}));
on("shot","change",e=>editLook({shot:e.target.value}));
on("shaders","change",e=>editLook({shaders:e.target.value==="client" ? null : e.target.value==="true"}));
on("model","change",e=>editLook({slim:e.target.value==="slim"}));
on("frameRate","change",e=>{
  state.videoFps = Number(e.target.value);
  if (state.playing) { stop(); play(); }
  showCuts();
  save();
});
on("speed","change",()=>{if (state.playing) { stop(); play(); }});
on("clearSkin","click",()=>{state.skinName="";editLook({skin:null});picture();});
on("skinFile","change",skinFile);
on("export","click",exportClip);
document.querySelectorAll("[data-time]").forEach((button)=>
  button.addEventListener("click",()=>editLook({time:Number(button.dataset.time)})));
document.addEventListener("keydown",event=>{
  if (!state.clip || ["INPUT","SELECT","BUTTON","A"].includes(event.target.tagName) || event.altKey || event.ctrlKey || event.metaKey) return;
  if (event.code==="Space") {event.preventDefault();play();}
  else if (event.key==="ArrowLeft" || event.key==="ArrowRight") {
    event.preventDefault();stop();setTick(Math.round(state.tick)+(event.key==="ArrowRight" ? 1 : -1));
  } else if (event.key.toLowerCase()==="i") cut("start",state.tick);
  else if (event.key.toLowerCase()==="o") cut("end",state.tick);
});

(async () => {
  try {
    const session = await json("/api/session");
    state.archives = session.archives;
    $("archive").replaceChildren(...session.archives.map((name,index)=>{
      const option=text("option",name);option.value=index;return option;
    }));
    picture();
    await loadArchive(0,session.episode);
  } catch (error) { notice(error.message); }
})();
