// This file is inlined for offline file:// reports. Never upload or read back pixels.
(() => {
  "use strict";
  const el = key => document.getElementById("fc-" + key);
  const data = JSON.parse(el("data").textContent);
  const frame = el("frame"), result = el("result"), changes = new Map();
  const ratioName = r => r === "original" ? "原比例" : r === "full" ? "完整原图" : r;
  const pct = n => (100 * n).toFixed(1) + "%";
  const clip = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
  const rad = a => a * Math.PI / 180;
  let photo, ratio, variant, edit, image, drag, geometry;
  const key = () => photo.index + "/" + ratio;
  const number = p => String(p.index).padStart(3, "0");
  const issue = p => Object.values(p.frame_plan.variants).some(v => v.selected.blocked.length);
  const clean = val => Number(val.toFixed(8));

  function fit(r) {
    const [w,h] = photo.frame_plan.preview_size;
    const [a,b] = r.split(":").map(Number);
    const f = b ? a*h/(b*w) : 1;
    return [Math.min(1, f), Math.min(1, 1/f)];
  }

  function box(e) {
    if (e.keep) return [0,0,1,1];
    const [fw,fh] = fit(ratio), [x,y] = e.center;
    return [x-fw*e.scale/2, y-fh*e.scale/2, fw*e.scale, fh*e.scale];
  }

  function rotate(x,y,a) {
    const [w,h] = photo.frame_plan.preview_size;
    const c = Math.cos(rad(a)), s = Math.sin(rad(a));
    return [.5+(x-.5)*c-(y-.5)*s*h/w, .5+(x-.5)*s*w/h+(y-.5)*c];
  }

  function bounds([l,t,r,b], angle) {
    const pts = [[l,t],[r,t],[r,b],[l,b]].map(([x,y]) => rotate(x,y,angle));
    const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  }

  function draw(canvas, e, overlay=false) {
    const [w,h] = photo.frame_plan.preview_size, [l,t,bw,bh] = box(e);
    const width = overlay ? w : w*bw, height = overlay ? h : h*bh;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const cw = canvas.clientWidth, ch = canvas.clientHeight;
    canvas.width = Math.round(cw*dpr);
    canvas.height = Math.round(ch*dpr);
    const s = Math.min(cw/width, ch/height);
    const ox = (cw-width*s)/2 - (overlay ? 0 : l*w*s);
    const oy = (ch-height*s)/2 - (overlay ? 0 : t*h*s);
    const ctx = canvas.getContext("2d");
    ctx.scale(dpr,dpr);
    ctx.save();
    ctx.beginPath();
    ctx.rect((cw-width*s)/2,(ch-height*s)/2,width*s,height*s);
    ctx.clip();
    ctx.translate(ox+w*s/2, oy+h*s/2);
    ctx.rotate(rad(e.angle || 0));
    ctx.drawImage(image,-w*s/2,-h*s/2,w*s,h*s);
    ctx.restore();
    if (!overlay) return;
    geometry = [w*s,h*s];
    const x=ox+l*w*s, y=oy+t*h*s, dx=bw*w*s, dy=bh*h*s;
    ctx.fillStyle = "rgba(12,16,26,.65)";
    ctx.beginPath();
    ctx.rect(0,0,cw,ch);
    ctx.rect(x,y,dx,dy);
    ctx.fill("evenodd");
    ctx.strokeStyle = "#fff";
    ctx.shadowColor = "#152032";
    ctx.shadowBlur = 2;
    ctx.strokeRect(x+.5,y+.5,dx-1,dy-1);
    const grid = el("grid").value;
    ctx.beginPath();
    if (grid === "diagonal") {
      ctx.moveTo(x,y); ctx.lineTo(x+dx,y+dy);
      ctx.moveTo(x+dx,y); ctx.lineTo(x,y+dy);
    } else {
      for (const k of ({third:[1/3,2/3],gold:[.382,.618],cross:[.5],off:[]})[grid]) {
        ctx.moveTo(x+k*dx,y); ctx.lineTo(x+k*dx,y+dy);
        ctx.moveTo(x,y+k*dy); ctx.lineTo(x+dx,y+k*dy);
      }
    }
    ctx.strokeStyle="rgba(255,255,255,.7)";
    ctx.stroke();
    if (el("protect").checked) {
      ctx.translate(ox+w*s/2, oy+h*s/2);
      ctx.rotate(rad(e.angle || 0));
      ctx.lineWidth=1.6;
      ctx.strokeStyle="#dcacff";
      for (const {box:[a,b,c,d]} of photo.framing.background_protect || []) {
        ctx.strokeRect((a-.5)*w*s,(b-.5)*h*s,(c-a)*w*s,(d-b)*h*s);
      }
      for (const person of photo.framing.subjects) {
        for (const type of ["protect","caution"]) {
          ctx.strokeStyle = type === "protect" ? "#68ede1" : "#ffba64";
          for (const {box:[a,b,c,d]} of person[type] || []) {
            ctx.strokeRect((a-.5)*w*s,(b-.5)*h*s,(c-a)*w*s,(d-b)*h*s);
          }
        }
      }
    }
  }

  function status() {
    const [x,y,w,h] = box(edit), a = edit.angle || 0;
    const [iw,ih] = photo.frame_plan.estimate;
    const [pw,ph] = [Math.round(iw*w),Math.round(ih*h)];
    const limits = photo.frame_plan.limits;
    const blocked = [];
    const outside = (p,q,r,s,l,t,u,v) => p<l-1e-8 || q<t-1e-8 || r>u+1e-8 || s>v+1e-8;
    if (outside(...bounds([x,y,x+w,y+h],-a),0,0,1,1)) blocked.push("校平后画框越界");
    if (w*h+1e-8 < limits.min_area) blocked.push("保留面积低于 " + pct(limits.min_area));
    const [ax,ay] = rotate(...photo.framing.anchor,a);
    if (outside(ax,ay,ax,ay,x,y,x+w,y+h)) blocked.push("视觉中心在框外");
    for (const region of photo.framing.background_protect || []) {
      if (outside(...bounds(region.box,a),x,y,x+w,y+h)) blocked.push("切入特色背景 · " + region.label);
    }
    for (const person of photo.framing.subjects) {
      for (const type of ["protect","caution"]) {
        for (const region of person[type] || []) {
          const [l,t,r,b] = bounds(region.box,a);
          if (outside(l,t,r,b,x,y,x+w,y+h) &&
              (type === "protect" || (l<x+w && r>x && t<y+h && b>y))) {
            blocked.push(person.id + " · " + region.label);
          }
        }
      }
    }
    if (Math.min(pw,ph)<limits.min_short_edge || Math.max(pw,ph)<limits.min_long_edge) {
      blocked.push("估算像素不足，请核对全尺寸");
    }
    const omit = edit.keep && ratio !== "original" && ratio !== "full";
    const label = omit ? "略过此比例" : blocked.length ? "需调整" : w*h<.7 ? "重点复核" : w*h<.85 ? "常规裁剪" : w*h<.999999 ? "轻微优化" : "保留原图";
    el("size").textContent = omit ? "该比例不出片" : "保留 " + pct(w*h) + "　约 " + pw + " × " + ph + " px";
    el("verdict").textContent = label;
    el("verdict").classList.toggle("attention", !!blocked.length || w*h<.7);
    const notes = changes.has(key()) ? [] : variant.selected.notes;
    el("alert").textContent = [...blocked,...notes].join("　");
    el("save").disabled = !changes.size;
    el("save").textContent = "导出手调方案" + (changes.size ? " · " + changes.size : "");
  }

  function paint() {
    if (!image || !image.naturalWidth) return;
    draw(frame,edit,true);
    draw(result,edit);
    el("scale").value = (edit.scale ?? 1)*100;
    el("zoom").textContent = pct(edit.scale ?? 1);
    el("angle").value = edit.angle || 0;
    el("deg").textContent = (edit.angle || 0).toFixed(2) + "°";
    el("sync").checked = !!edit.sync;
    el("share").hidden = !!edit.keep || !photo.preview || !photo.framing.series || ratio==="full";
    el("reset").disabled = !changes.has(key());
    el("keep").textContent = ratio === "original" ? "保留原图" : "略过此比例";
    el("keep").hidden = ratio === "full";
    for (const id of ["scale","angle"]) el(id).disabled = ratio === "full";
    for (const option of el("options").children) {
      draw(option.firstChild,option.edit);
      const selected = JSON.stringify(edit.center)===JSON.stringify(option.edit.center) &&
        edit.scale===option.edit.scale && edit.angle===option.edit.angle;
      option.setAttribute("aria-pressed",String(selected));
    }
    status();
  }

  function update(next) {
    if (ratio==="full") return;
    edit = next;
    changes.set(key(),{source_path:photo.source_path, uuid:photo.uuid, ratio, edit});
    paint();
  }

  function adjust(center,scale,angle) {
    const [fw,fh] = fit(ratio), [w,h] = photo.frame_plan.preview_size;
    const c = Math.cos(rad(angle)), s = Math.abs(Math.sin(rad(angle)));
    const dx = fw*c+fh*s*h/w, dy = fh*c+fw*s*w/h;
    scale = Math.floor(Math.min(scale,1/dx,1/dy)*1e8)/1e8;
    const [u,v] = rotate(...center,-angle);
    const cx = clip(u,dx*scale/2,1-dx*scale/2), cy = clip(v,dy*scale/2,1-dy*scale/2);
    const point = rotate(cx,cy,angle).map(clean);
    update({center:point,scale,angle,sync:el("sync").checked});
  }

  function selectRatio() {
    ratio = el("ratio").value;
    variant = photo.frame_plan.variants[ratio];
    edit = changes.get(key())?.edit || (variant.omitted ? {keep:true} : variant.selected.edit);
    el("options").replaceChildren();
    for (const choice of [variant.selected,...variant.alternatives]) {
      const option = document.createElement("button");
      option.edit = variant.omitted ? {keep:true} : choice.edit;
      const title = variant.omitted ? "已略过" : choice.name + "　" + pct(choice.area);
      option.append(document.createElement("canvas"),document.createTextNode(title));
      option.title = [...choice.blocked,...choice.notes].join("　") || title;
      option.onclick = () => update({...option.edit});
      el("options").append(option);
    }
    paint();
  }

  function show(index) {
    drag = null;
    photo = data.photos[index];
    el("photo").value=String(index);
    el("path").textContent=photo.source_path;
    el("caption").textContent=photo.style_group + "　" + data.shots[photo.framing.shot] +
      (photo.preview ? "　代表照" : "") + "　" + photo.framing.subjects.length + " 位人物";
    el("reason").textContent=[photo.framing.reason,photo.background_note].filter(Boolean).join("　");
    el("details").href="#photo-" + photo.index;
    for (const button of el("strip").children) button.setAttribute("aria-pressed",String(button.idx===index));
    const preview = new Image();
    image = preview;
    for (const c of [frame,result]) c.getContext("2d").clearRect(0,0,c.width,c.height);
    preview.onload=()=>{ if (image === preview) paint(); };
    preview.onerror=()=>{ if (image === preview) el("alert").textContent="预览读取失败，请检查批次文件。"; };
    preview.src=photo.url;
    selectRatio();
  }

  frame.onpointerdown = e => {
    if (ratio==="full" || !geometry) return;
    frame.setPointerCapture(e.pointerId);
    drag = {x:e.clientX,y:e.clientY,center:edit.center || [.5,.5]};
  };
  frame.onpointermove = e => {
    if (!drag) return;
    adjust([drag.center[0]+(e.clientX-drag.x)/geometry[0],drag.center[1]+(e.clientY-drag.y)/geometry[1]],
           edit.scale || 1,edit.angle || 0);
  };
  frame.onpointerup=frame.onpointercancel=frame.onlostpointercapture=()=>{drag=null;};
  frame.onkeydown=e=>{
    const offset=({ArrowUp:[0,-1],ArrowDown:[0,1],ArrowLeft:[-1,0],ArrowRight:[1,0]})[e.key];
    if (!offset) return;
    e.preventDefault();
    adjust((edit.center || [.5,.5]).map((v,i)=>v+offset[i]*(e.shiftKey ? .02 : .002)), edit.scale || 1,edit.angle || 0);
  };
  el("grid").onchange=el("protect").onchange=paint;
  el("scale").oninput=el("angle").oninput=()=>adjust(edit.center || [.5,.5],Number(el("scale").value)/100,Number(el("angle").value));
  el("sync").onchange=()=>update({...edit,sync:el("sync").checked});
  el("keep").onclick=()=>update({keep:true});
  el("reset").onclick=()=>{changes.delete(key()); selectRatio();};
  el("save").onclick=()=>{
    const file={schema_version:"frame-edits/1",review_revision:data.revision,edits:[...changes.values()]};
    const link=document.createElement("a");
    link.href=URL.createObjectURL(new Blob([JSON.stringify(file,null,2)],{type:"application/json"}));
    link.download="framing-edits.json";
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  };
  data.photos.forEach((p,i)=>{
    const name=p.source_path.split(/[\\/]/).pop();
    el("photo").add(new Option(number(p) + "　" + name + (issue(p) ? "　需调整" : ""),String(i)));
  });
  for (const r of data.ratios) el("ratio").add(new Option(ratioName(r),r));
  const byPath = new Map(data.photos.map(p=>[p.source_path,p]));
  for (const path of data.order) {
    const p=byPath.get(path);
    const button=document.createElement("button"), thumb=document.createElement("img");
    button.idx=p.index-1;
    button.title=path;
    thumb.loading="lazy"; thumb.alt=""; thumb.src=p.url;
    button.append(thumb,document.createTextNode(number(p)+" "+data.shots[p.framing.shot]));
    button.onclick=()=>show(button.idx);
    el("strip").append(button);
  }
  for (const a of document.querySelectorAll("[data-review-photo]")) {
    a.onclick=()=>show(Number(a.dataset.reviewPhoto)-1);
  }
  el("prev").onclick=()=>show((photo.index+data.photos.length-2)%data.photos.length);
  el("next").onclick=()=>show(photo.index%data.photos.length);
  el("photo").onchange=()=>show(Number(el("photo").value));
  el("ratio").onchange=selectRatio;
  new ResizeObserver(paint).observe(frame);
  show(0);
})();
