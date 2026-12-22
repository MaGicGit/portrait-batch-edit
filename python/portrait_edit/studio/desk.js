(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const data = JSON.parse($("data").textContent);
  const stage = $("stage"), canvas = $("canvas"), photos = data.photos;
  const draft = new Map(photos.map(p => [p.id, {id:p.id, favorite:false, notes:[]}]));
  const blends = new Map();
  let current = photos[0], visible = photos, zoom = 1, x = 0, y = 0, drawing = false;
  let selection = null, drag = null, dirty = false;
  const item = () => draft.get(current.id);
  const create = (tag, text) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const clamp = (n, a, b) => Math.min(b, Math.max(a, n));
  function notify(msg) { $("hint").textContent = msg; }
  function ready() {
    if (selection || $("note").value.trim()) {
      notify("请先添加或取消本条意见");
      $("note").focus();
      return false;
    }
    return true;
  }
  function location(e) {
    const rect = canvas.getBoundingClientRect();
    return [clamp((e.clientX-rect.left)/rect.width,0,1), clamp((e.clientY-rect.top)/rect.height,0,1)];
  }
  function wipe() {
    const value = Number($("split").value);
    $("left").style.clipPath = "inset(0 " + (100-value) + "% 0 0)";
    $("line").style.left = value + "%";
    $("line").hidden = $("compare").hidden || value === 0 || value === 100 ||
                       $("before").value === $("after").value || drawing;
  }
  function layout() {
    const image = $("right");
    if (!image.naturalWidth) return;
    const sw = stage.clientWidth, sh = stage.clientHeight;
    const fit = Math.min((sw-20)/image.naturalWidth, (sh-20)/image.naturalHeight)*zoom;
    const w = fit*image.naturalWidth, h = fit*image.naturalHeight;
    const limit = (v,d) => clamp(v,-Math.max(0,d/2),Math.max(0,d/2));
    x = limit(x,w-sw); y = limit(y,h-sh);
    Object.assign(canvas.style, {left: ((sw-w)/2+x)+"px",top: ((sh-h)/2+y)+"px",width:w+"px",height:h+"px"});
    $("scale").textContent = zoom === 1 ? "适合" : zoom.toFixed(1) + "×";
    stage.className = drawing ? "drawing" : zoom > 1 ? "movable" : "";
    wipe();
  }
  function changeZoom(n) { zoom = clamp(n,1,8); layout(); }
  $("right").onload = layout;
  for (const side of ["left","right"]) $(side).onerror = () => notify("未能打开图片，请检查文件位置");
  new ResizeObserver(layout).observe(stage);
  $("minus").onclick = () => changeZoom(zoom/1.5);
  $("plus").onclick = () => changeZoom(zoom*1.5);
  $("scale").onclick = () => changeZoom(1);
  $("split").oninput = wipe;
  function views() {
    $("left").hidden = $("compare").hidden;
    $("left").src = current.stages[Number($("before").value)].url;
    $("right").src = current.stages[Number($("after").value)].url;
    layout();
  }
  $("before").onchange = $("after").onchange = views;
  function startDrawing(active) {
    drawing = active;
    $("annotate").setAttribute("aria-pressed",String(active));
    notify(active ? "在照片上拖出矩形，标记一处返修位置" : "");
    layout();
  }
  $("annotate").onclick = () => startDrawing(!drawing);
  function marks() {
    $("marks").replaceChildren();
    for (const [i,request] of (current.requests || []).entries()) {
      const b = request.box;
      if (!b) continue;
      const mark = create("b");
      mark.className = "previous";
      mark.append(create("i","R" + (i+1)));
      Object.assign(mark.style,{left:b[0]*100+"%", top:b[1]*100+"%", width:(b[2]-b[0])*100+"%", height:(b[3]-b[1])*100+"%"});
      $("marks").append(mark);
    }
    const boxes = item().notes.map(note => note.box);
    if (selection) boxes.push(selection);
    boxes.forEach((b,i) => {
      if (!b) return;
      const mark = create("b");
      if (b === selection) mark.className = "pending";
      else mark.append(create("i", i+1));
      Object.assign(mark.style,{left:b[0]*100+"%", top:b[1]*100+"%", width:(b[2]-b[0])*100+"%", height:(b[3]-b[1])*100+"%"});
      $("marks").append(mark);
    });
    $("clear").hidden = !selection && !$("note").value;
  }
  stage.onpointerdown = e => {
    if (drag || e.button !== 0 || !canvas.contains(e.target)) return;
    const mode = drawing ? "draw" : e.target === $("line") ? "split" : zoom > 1 ? "pan" : "";
    if (!mode) return;
    drag = {mode, id:e.pointerId, start:location(e), offset:[x-e.clientX,y-e.clientY]};
    stage.setPointerCapture(e.pointerId);
  };
  stage.onpointermove = e => {
    if (!drag || drag.id !== e.pointerId) return;
    const [a,b] = location(e);
    if (drag.mode === "split") {
      $("split").value = Math.round(a*100);
      wipe();
    } else if (drag.mode === "pan") {
      x = drag.offset[0]+e.clientX; y = drag.offset[1]+e.clientY;
      layout();
    } else {
      const [c,d] = drag.start;
      selection = [Math.min(a,c), Math.min(b,d), Math.max(a,c), Math.max(b,d)];
      marks();
    }
  };
  stage.onpointerup = e => {
    if (!drag || drag.id !== e.pointerId) return;
    if (drag.mode === "draw") {
      if (!selection || selection[2]-selection[0] < .002 || selection[3]-selection[1] < .002) {
        selection = null;
        notify("请拖出一个更大的区域");
      } else {
        startDrawing(false);
        $("note").focus();
      }
      marks();
    }
    drag = null;
  };
  stage.onpointercancel = () => { drag = null; selection = null; marks(); };
  function strip() {
    const group = $("group").value, filter = $("filter").value;
    visible = photos.filter(p => {
      const state = draft.get(p.id);
      return (!group || p.group === group) && (filter === "ratio:" + p.ratio || {all:true, notes:state.notes.length, star:state.favorite,
        flag:p.issues?.length || p.requests?.length, sample:p.representative}[filter]);
    });
    if (!visible.length) {
      $("group").value = $("filter").value = "";
      $("filter").value = "all"; visible = photos;
      notify("当前筛选没有照片，已显示全部");
    }
    if (!visible.includes(current)) { show(visible[0]); return; }
    const position = visible.indexOf(current);
    $("counter").textContent = (position+1) + " / " + visible.length;
    const buttons = visible.map(p => {
      const state = draft.get(p.id), button = create("button"), thumb = create("img");
      button.title = p.title || p.code;
      button.setAttribute("aria-label","照片 " + p.code);
      if (p === current) button.setAttribute("aria-current","true");
      thumb.alt = ""; thumb.loading = "lazy"; thumb.src = p.thumb;
      button.append(thumb,create("span",p.code));
      const tag = (state.favorite ? "★" : "") + (state.notes.length ? " ●" : "") + (p.issues?.length || p.requests?.length ? " !" : "");
      if (tag) button.append(create("em",tag));
      button.onclick = () => { if (ready()) show(p); };
      return button;
    });
    $("strip").replaceChildren(...buttons);
    const active = buttons[position], area = $("strip");
    const shift = active.getBoundingClientRect().left - area.getBoundingClientRect().left;
    if (shift < 0 || shift + active.offsetWidth > area.clientWidth)
      area.scrollLeft += shift - (area.clientWidth-active.offsetWidth)/2;
  }
  function summary() {
    const all = [...draft.values()];
    $("summary").textContent = "已收藏 " + all.filter(s=>s.favorite).length + " 张，" +
      all.reduce((sum,s)=>sum+s.notes.length,0) + " 条意见" + (blends.size ? "，" + blends.size + " 组风格" : "");
  }
  function comments() {
    $("star").textContent = item().favorite ? "★ 已收藏" : "☆ 收藏";
    $("star").setAttribute("aria-pressed", String(item().favorite));
    $("comments").replaceChildren(...item().notes.map((note,i) => {
      const row = create("p",(i+1) + (note.box ? " · 局部　" : " · 全图　") + note.text);
      const btn = create("button","移除");
      btn.onclick = () => {
        if (!ready()) return;
        item().notes.splice(i,1); dirty = true; refresh();
      };
      row.append(btn);
      return row;
    }));
    marks(); summary();
  }
  function refresh() { comments(); strip(); }
  function blend() {
    $("blend").hidden = !current.options?.length;
    $("weights").replaceChildren(...(current.options || []).map(name => {
      const label = create("label",data.looks[name]), field = create("input");
      field.type = "number"; field.min = 0; field.max = 100;
      field.value = blends.get(current.group)?.[name] || 0;
      field.onchange = () => {
        const choices = blends.get(current.group) || {};
        const weight = clamp(Math.round(Number(field.value)),0,100);
        field.value = weight;
        if (weight) choices[name] = weight;
        else delete choices[name];
        if (Object.keys(choices).length) blends.set(current.group,choices);
        else blends.delete(current.group);
        dirty = true;
        summary();
      };
      label.append(field);
      return label;
    }));
  }
  function show(p) {
    current = p; zoom = 1; x = y = 0; startDrawing(false);
    $("caption").textContent = p.code + (p.title ? "　" + p.title : "");
    $("meta").textContent = [p.group, p.ratio === "full" ? "完整画面" : p.ratio,
      p.representative ? "代表照" : ""].filter(Boolean).join(" · ");
    $("issues").replaceChildren(...(p.issues || []).map(msg => create("p",msg)));
    $("previous").hidden = !p.requests?.length;
    $("requests").replaceChildren(...(p.requests || []).map((v,i) => create("p","R"+(i+1)+"　"+v.text)));
    $("details").hidden = data.client;
    $("description").textContent = [p.path, p.notes, p.metrics?.luma !== undefined ?
      "中位亮度 " + p.metrics.luma + "，纹理强度 " + p.metrics.detail : ""].filter(Boolean).join("\n");
    $("source").replaceChildren(...p.stages.filter(s=>s.original).map(s => {
      const a = create("a",s.label + "原尺寸"); a.href=s.original; a.target="_blank"; a.rel="noopener"; return a;
    }));
    $("compare").hidden = p.stages.length < 2;
    for (const side of ["before","after"]) {
      const old = $(side).selectedOptions[0]?.textContent;
      $(side).replaceChildren(...p.stages.map((s,i) => new Option(s.label,i)));
      const index = p.stages.findIndex(s => s.label === old);
      $(side).value = index >= 0 ? index : side === "before" ? 0 : p.stages.length-1;
    }
    views(); blend(); refresh();
  }
  $("note").oninput = marks;
  $("clear").onclick = () => { selection = null; $("note").value = ""; startDrawing(false); marks(); };
  $("save").onclick = () => {
    const text = $("note").value.trim();
    if (!text) { notify("请填写返修意见"); $("note").focus(); return; }
    item().notes.push({text,box:selection});
    dirty = true; $("clear").click(); refresh();
  };
  $("star").onclick = () => {
    if (!ready()) return;
    item().favorite = !item().favorite; dirty = true; refresh();
  };
  function move(step) {
    if (ready()) show(visible[(visible.indexOf(current)+step+visible.length)%visible.length]);
  }
  $("next").onclick = () => move(1);
  $("prev").onclick = () => move(-1);
  for (const name of ["group","filter"]) {
    $(name).onchange = () => {
      if (!ready()) { $("group").value=""; $("filter").value="all"; }
      strip();
    };
  }
  document.addEventListener("keydown",e => {
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.key === "ArrowLeft") move(-1);
    if (e.key === "ArrowRight") move(1);
    if (e.key.toLowerCase() === "f") $("star").click();
    if (e.key === "Escape") $("clear").click();
  });
  window.addEventListener("beforeunload", e => {
    if (dirty || selection || $("note").value.trim()) { e.preventDefault(); e.returnValue=true; }
  });
  $("export").onclick = () => {
    if (!ready()) return;
    const photos = [...draft.values()].filter(s => s.favorite || s.notes.length);
    if (!photos.length && !blends.size) { notify("请先收藏照片、添加意见或选择风格"); return; }
    const out = {schema_version:"studio-feedback/1",board:data.board,photos,mix:Object.fromEntries(blends)};
    const link = create("a");
    link.download = "studio-feedback-" + data.board.slice(0,8) + ".json";
    link.href = URL.createObjectURL(new Blob([JSON.stringify(out,null,2)],{type:"application/json"}));
    link.click(); setTimeout(()=>URL.revokeObjectURL(link.href),10000);
    dirty = false; notify("已生成反馈文件，请保留下载的 JSON");
  };
  document.title = $("title").textContent = data.title;
  $("edition").textContent = data.version || "";
  if (data.report) { $("report").hidden=false; $("report").href=data.report; $("report").target="_blank"; }
  $("group").add(new Option("全部分组",""));
  for (const group of new Set(photos.map(p=>p.group).filter(Boolean))) $("group").add(new Option(group,group));
  $("group").hidden = $("group").options.length < 3;
  const ratios = new Set(photos.map(p=>p.ratio).filter(Boolean));
  if (ratios.size > 1) for (const ratio of ratios)
    $("filter").add(new Option(ratio === "full" ? "完整画面" : ratio, "ratio:" + ratio));
  if (data.client) {
    $("filter").querySelectorAll('[value="flag"],[value="sample"]').forEach(o=>o.remove());
    $("compare").hidden=true;
  }
  show(current);
})();
