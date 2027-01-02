(() => {
  "use strict";
  const root = document.getElementById("journal"),
    $ = (id) => root.querySelector("#" + id),
    blankEditor = $("editor").cloneNode(true),
    memo = rich($("memo")),
    labels = $("labels"),
    feed = $("feed"),
    unique = (a) => [...new Set(a)],
    paths = (t) => t.split("/").map((_, i, a) => a.slice(0, i + 1).join("/")),
    inline = (s) =>
      unique(
        Array.from(
          s.matchAll(/(?:^|\s)#([\p{L}\p{N}_.，！（）-]+(?:\/[\p{L}\p{N}_.，！（）-]+)*)/gu),
          (m) => m[1],
        ),
      ),
    split = (s) =>
      unique(
        s
          .split(/[\s,，]+/)
          .map((t) => t.replace(/^#/, ""))
          .filter(Boolean),
      ),
    uid = () => crypto.randomUUID().replaceAll("-", "");
  let notes = [],
    mode = "all",
    activeCard = null, pins = [],
    image = null,
    limit = 20,
    selected = new Set(),
    tags = [],
    timer,
    busy = false,
    loading = false,
    ready = false,
    photoBusy = false;
  function notify(s) {
    $("msg").hidden = false;
    $("msg").textContent = s;
    clearTimeout(timer);
    timer = setTimeout(() => ($("msg").hidden = true), 4500);
  }
  function el(parent, name, text = "", cls = "") {
    let node = document.createElement(name);
    node.textContent = text;
    node.className = cls;
    parent.append(node);
    return node;
  }
  function btn(parent, label, fn, cls = "") {
    let b = el(parent, "button", label, cls);
    b.onclick = fn;
    return b;
  }
  async function api(action, data = {}) {
    let res = await fetch("/quick-notes", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": root.dataset.key,
      },
      body: JSON.stringify({ ...data, action }),
      cache: "no-store",
    });
    if (res.redirected || [401, 403].includes(res.status))
      throw Error("登录已失效，请重新登录");
    if (!res.ok)
      throw Error(
        {
          409: "记录已有变化，请复制草稿后重新读取",
          413: "内容过大，请缩短正文或移除图片",
          400: "请检查正文与标签格式，标签最多100个，每个不超过128字",
        }[res.status] || "请求失败，请稍后重试",
      );
    return res.json();
  }
  async function load() {
    if (loading) return;
    loading = true;
    ready = false;
    $("retry").hidden = true;
    try {
      let before = Number(root.dataset.before),
        items = [];
      do {
        let page = await api("page", {
          before: Math.min(before, Number.MAX_SAFE_INTEGER),
        });
        pins = page.pins || [];
        for (let n of page.items) {
          n.tags ??= inline(n.text);
          items.push(n);
        }
        before = page.older;
        if (before && !notes.length) $("count").textContent = "读取中 · " + items.length;
      } while (before);
      notes = items.sort((a,b)=>b.created.localeCompare(a.created)||b.id-a.id);
      selected.clear();
      $("batch").textContent = "批量加标签";
      ready = true;
      refresh();
      restorePosition();
    } catch (e) {
      $("count").textContent = "读取失败 · " + e.message;
      $("retry").hidden = false;
    } finally {
      loading = false;
    }
  }
  function refresh() {
    let counts = new Map();
    for (let n of notes) {
      n.paths = unique(n.tags.flatMap(paths));
      for (let t of n.paths) counts.set(t, (counts.get(t) || 0) + 1);
    }
    tags = [...counts.keys()].sort((a, b) => a.localeCompare(b, "zh", {numeric:true}));
    for (let id of ["tag", "exclude"]) {
      let box = $(id),
        v = box.value;
      box.replaceChildren(
        new Option(id === "tag" ? "全部标签" : "排除标签", ""),
      );
      if (id === "tag") box.add(new Option("无标签 · "+notes.filter(n=>!n.tags.length).length, "*"));
      for (let t of tags) box.add(new Option(t + " · " + counts.get(t), t));
      box.value = v;
      if (box.selectedIndex < 0) box.selectedIndex = 0;
    }
    render();
  }
  const expanded = new Set();
  const narrow = matchMedia("(max-width:820px)");
  $("tag-directory").open = true;

  function options(host,label) {
    const more=btn(host,"⋯",()=>{
      if(ops.matches(":popover-open"))return ops.hidePopover();
      ops.showPopover();
      if(narrow.matches) return;
      const rect=more.getBoundingClientRect();
      ops.style.left=Math.max(6,rect.right-ops.offsetWidth)+"px";
      ops.style.top=Math.max(6,rect.bottom+ops.offsetHeight>innerHeight?rect.top-ops.offsetHeight:rect.bottom)+"px";
    },"actions");
    more.setAttribute("aria-label",label);
    more.setAttribute("aria-expanded","false");
    const ops=el(host,"div","","note-options");
    ops.setAttribute("popover","auto");
    ops.ontoggle=()=>more.setAttribute("aria-expanded",String(ops.matches(":popover-open")));
    ops.addEventListener("click",()=>ops.hidePopover(),true);
    return ops;
  }
  function directory() {
    remember("branches",[...expanded]);
    const current = $("tag").value, pinned = $("pin-list"), tree = $("tag-list");
    const counts = new Map(), children = new Map();
    for (const n of notes) for (const t of n.paths)
      counts.set(t,(counts.get(t)||0)+1);
    for (const t of tags) {
      const parent = t.includes("/") ? t.slice(0,t.lastIndexOf("/")) : "";
      if (!children.has(parent)) children.set(parent,[]);
      children.get(parent).push(t);
    }
    pinned.replaceChildren(); tree.replaceChildren();
    function line(box,t,depth=0) {
      const row = el(box,"div","","tagline"), isPin = pins.includes(t);
      row.classList.toggle("chosen",current===t);
      row.style.paddingLeft = Math.min(depth,6)*12+"px";
      row.classList.toggle("ancestor",current.startsWith(t+"/"));
      const branch = box===tree && children.has(t);
      el(row,"span","#","tag-hash").setAttribute("aria-hidden","true");
      const label = box===tree?t.split("/").pop():t;
      const choose=btn(row,label,()=>{
        $("tag").value=current===t?"":t;
        mode="all";limit=20;
        if (branch) expanded.add(t);
        for(const parent of paths(t).slice(0,-1)) expanded.add(parent);
        render();
        if(narrow.matches) drawer(false);
        if(root.getBoundingClientRect().top<0) root.scrollIntoView({block:"start"});
      },"tagname");
      choose.title=t; choose.setAttribute("aria-pressed",String(current===t));
      if (branch) {
        const toggle=btn(row,"",()=>{
          if (expanded.has(t)) expanded.delete(t); else expanded.add(t);
          const keyboard=toggle.matches(":focus-visible");
          directory();
          if(keyboard) [...tree.querySelectorAll("button.branch")].find(b=>b.ariaLabel===toggle.ariaLabel)?.focus({preventScroll:true});
        },"branch");
        toggle.setAttribute("aria-expanded",String(expanded.has(t)));
        toggle.setAttribute("aria-label","展开或折叠 "+t);
      } else el(row,"span","","branch").setAttribute("aria-hidden","true");
      const end=el(row,"div","","tag-end");
      el(end,"small",String(counts.get(t)||0));
      const menu=options(end,"标签操作 "+t);
      btn(menu,isPin?"取消置顶":"置顶",()=>mutate(async()=>{
        pins=(await api("tag_pin",{tag:t,active:!isPin})).pins;
        directory();
      }));
      btn(menu,"重命名或合并",()=>renameTag(t));
      if(branch && expanded.has(t)) for(const child of children.get(t)) line(box,child,depth+1);
    }
    const visiblePins=pins.filter(t=>counts.has(t));
    if(visiblePins.length) {
      el(pinned,"h3","置顶标签");
      for(const t of visiblePins) line(pinned,t);
      el(tree,"h3","全部标签");
    }
    for(const t of children.get("")||[]) line(tree,t);
  }
  const words = () =>
    $("query").value.toLowerCase().split(/\s+/).filter(Boolean);
  const filterIds=["tag","exclude","kind","from","until"];
  function toggleFilters(open){
    $("filter-panel").hidden=!open;
    $("filter-toggle").setAttribute("aria-expanded",String(open));
  }
  $("filter-toggle").onclick=()=>toggleFilters($("filter-panel").hidden);
  document.addEventListener("keydown",e=>{
    if(activeCard || e.isComposing || e.defaultPrevented) return;
    if((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase()==="k"){
      e.preventDefault();
      if(narrow.matches) search(true);
      $("query").focus();
      $("query").select();
    }
    if(e.key==="Escape" && !$("filter-panel").hidden && e.target.closest(".journal-tools")){
      toggleFilters(false);
      $("filter-toggle").focus();
    }
  });
  function updateBatch(){
    root.classList.toggle("selecting",selected.size>0);
    $("selection").hidden=!selected.size;
    $("batch").hidden=!selected.size;
    $("batch").textContent="批量加标签 ("+selected.size+")";
  }
  function render() {
    if(activeCard) return;
    directory();
    const q = words(),
      tag = $("tag").value,
      ex = $("exclude").value,
      kind = $("kind").value;
    const active=filterIds.filter(id=>$(id).value);
    $("filter-count").hidden=!active.length;
    $("filter-count").textContent=String(active.length);
    $("reset").hidden=!active.length && !q.length;
    updateBatch();
    $("journal-title").textContent=tag==="*"?"无标签":tag?"#"+tag:mode==="stars"?"我的收藏":"全部记录";
    for (let id of ["all", "stars"])
      $(id).classList.toggle("on", mode === id && !(tag && id==="all"));
    let list = notes.filter((n) => {
      let d = n.created.slice(0, 10),
        link = /https?:\/\/\S+/i.test(n.text);
      if (mode === "stars" && !n.star) return false;
      if (
        (tag === "*" ? n.tags.length : tag && !n.paths.includes(tag)) ||
        (ex && n.paths.includes(ex)) ||
        d < $("from").value ||
        ($("until").value && d > $("until").value)
      )
        return false;
      if (
        (kind === "图片" && !n.photo) ||
        (kind === "链接" && !link) ||
        (kind === "纯文字" && (link || n.photo))
      )
        return false;
      let s = (
        n.text +
        " " +
        n.tags.map((t) => "#" + t).join(" ")
      ).toLowerCase();
      return q.every((w) => s.includes(w));
    });
    $("count").textContent = list.length ? "共 " + list.length + " 条" : "暂无匹配记录";
    if(tag) $("count").textContent=(tag==="*"?"无标签":"#"+tag)+" · "+$("count").textContent;
    photoObserver.disconnect();
    feed.replaceChildren();
    for (let n of list.slice(0, limit)) card(feed, n);
    $("more").hidden = list.length <= limit;
  }
  function tagText(parent,text,append){
    let start=0;
    for(const match of text.matchAll(/(?:^|\s)#([\p{L}\p{N}_.，！（）-]+(?:\/[\p{L}\p{N}_.，！（）-]+)*)/gu)){
      const end=match.index+match[0].length, at=end-match[1].length-1;
      append(parent,text.slice(start,at));
      append(el(parent,"span","","journal-tag"),text.slice(at,end));
      start=end;
    }
    append(parent,text.slice(start));
  }

  function focusNote(form,fields,n){
    const {memo:area,labels:input,save,cancel,attach,detach,preview,file}=fields;
    const shell=el(root,"div","","focus-layer");
    shell.setAttribute("role","dialog");
    shell.setAttribute("aria-modal","true");
    shell.setAttribute("aria-label","编辑笔记");

    const head=el(form,"div","","focus-head");
    form.prepend(head);
    head.append(cancel);
    cancel.textContent="⌄";
    cancel.setAttribute("aria-label","收起");
    const expand=btn(head,"全屏",()=>{});
    expand.id="edit-expand";
    wireExpand(expand,shell,area);
    const written=new Set(inline(n.text));
    const extras=n.tags.filter(t=>!written.has(t));
    input.value=extras.join(" ");
    input.hidden=!extras.length;
    input.classList.toggle("tags-open",!!extras.length);
    input.setAttribute("aria-label","标签");
    save.textContent="保存";
    save.setAttribute("aria-label","保存修改");
    area.removeAttribute("style");
    return {shell,extras,remove(){shell.remove()}};
  }

  function typeset(b,text,mark,editing){
    function plain(target,value){
      for(const s of value.split(/(https?:\/\/[^\s<>"，。]+)/gi)){
        if(/^https?:\/\//i.test(s)){
          const a=el(target,"a");
          if(!editing)a.href=s;else a.setAttribute("role","link");a.target="_blank";a.rel="noopener noreferrer";
          mark(a,s);
        }else tagText(target,s,mark);
      }
    }
    function hide(p,t){el(p,"span",t).hidden=true}
    // Keep source characters in Range.toString() for double-tap offsets.
    const lines=text.split("\n");
    let markerWidth="1.22em";
    lines.forEach((line,i)=>{
      if(i)hide(b,"\n");
      const m=line.match(/^([ \t]*)(#{1,2}|>|•|☐|☑|\d{1,8}[.．、])(?: |(?<=、))/);
      const block=el(b,"div","","rich-line");
      const detail=/^( *)\t/.exec(line);
      if(!m&&detail){
        block.classList.add("note-detail");
        block.style.paddingInlineStart="calc("+markerWidth+" + "+Math.min(16,detail[1].length)*.55+"em)";
        hide(block,detail[0]);line=line.slice(detail[0].length);
      }
      if(m){
        const token=m[2],title=token.startsWith("#");
        block.classList.add(title?"note-h"+token.length:token===">"?"note-quote":"note-item");
        block.style.marginInlineStart=Math.min(16,m[1].length)*.55+"em";
        block.style.setProperty("--indent",block.style.marginInlineStart);
        if(/^\d/.test(token)){
          markerWidth=(1.22+(token.length-2)*.6+(/[、．]/.test(token)?.6:0))+"em";
          block.style.setProperty("--marker",markerWidth);
        }else if(token==="•")block.style.setProperty("--marker",".84em");
        hide(block,m[1]);
        if(title||token===">")hide(block,token+" ");
        else el(block,"span",m[0].slice(m[1].length),"note-marker");
        line=line.slice(m[0].length);
      }
      let pos=0;
      for(const hit of line.matchAll(/(\*\*|~~)([^\n*~]*?)\1/g)){
        plain(block,line.slice(pos,hit.index));
        hide(block,hit[1]);
        const styled=el(block,hit[1]==="**"?"strong":"del");
        if(hit[2])plain(styled,hit[2]);else styled.append(document.createTextNode(""));
        hide(block,hit[1]);
        pos=hit.index+hit[0].length;
      }
      plain(block,line.slice(pos));
      if(!line){block.append(document.createTextNode(""));el(block,"br")}
      else if(/(\*\*|~~)$/.test(line))block.append(document.createTextNode(""));
    });
  }
  function body(parent, text) {
    let b = el(parent, "div", "", "body short"),
      q = words().map((s) => s.replace(/[.*+?^$()|[\]\\]/g, "\\$&")),
      re = q.length ? new RegExp("(" + q.join("|") + ")", "ig") : null;
    function mark(p, s) {
      if (!re) return p.append(s);
      s.split(re).forEach((v, i) => (i % 2 ? el(p, "mark", v) : p.append(v)));
    }

    typeset(b,text,mark,false);
    if (text.length > 65 || text.split("\n").length > 7) {
      let toggle = btn(parent, "展开", () => {
        toggle.textContent = b.classList.toggle("short") ? "展开" : "收起";
      });
      requestAnimationFrame(
        () => (toggle.hidden = b.scrollHeight <= b.clientHeight + 1),
      );
    }
  }
  function features(n) {
    if (n.vec) return n.vec;
    let v = new Set(n.tags.flatMap(paths).map((x) => "#" + x)),
      s = n.text.slice(0, 12000).toLowerCase();
    for (let group of [
      "工作 职业 岗位 跳槽 竞聘 就业",
      "加薪 薪酬 工资 收入 降薪",
      "婴儿 孩子 宝宝 育儿",
      "人工智能 ai 大模型 机器学习",
      "投诉 客诉 满意度 服务质量",
      "演示文稿 ppt 幻灯片",
      "运动 健身 锻炼",
      "读书 阅读 书籍",
    ].map((x) => x.split(" ")))
      if (group.some((w) => s.includes(w))) v.add("@" + group[0]);
    for (let token of s.match(/[\u3400-\u9fff]+|[a-z0-9]+/g) || []) {
      if (/^[a-z0-9]/.test(token)) v.add(token);
      else
        for (let j = 1; j < token.length; j++) v.add(token.slice(j - 1, j + 1));
    }
    return (n.vec = v);
  }
  function related(n) {
    let a = features(n);
    return notes
      .filter((x) => x !== n)
      .map((x) => {
        let b = features(x),
          shared = [...a].filter((t) => b.has(t)),
          score =
            shared.reduce((r, t) => r + ("#@".includes(t[0]) ? 5 : 1), 0) /
            Math.sqrt(1 + a.size * b.size);
        return { x, score, shared };
      })
      .filter((y) => y.score)
      .sort((a, b) => b.score - a.score)
      .slice(0, 5);
  }
  const meta = (n) => ({ id: n.id, rev: n.rev, tags: n.tags, star: n.star });
  // Track the note identity across feed redraws. A touchmove alone is
  // not a scroll: iOS can emit one even during an ordinary tap.
  const tapExclusions="button,a,img,input,textarea,select,label,summary,[role=button],[contenteditable=true]";
  let firstTap=null, contact=null;
  function cancelTaps(){firstTap=contact=null}
  function tapBlocked(){
    return activeCard||selected.size||root.classList.contains("writing")||
      root.classList.contains("drawer")||document.hidden;
  }
  // Pointer and touch events for one physical press share a single contact.
  // For paired events, open during touchend so keyboard focus stays within
  // the touch gesture. Pointer-only devices retain their own release path.
  function beginTap(e,t,source,id){
    const card=e.target.closest("article[data-note]");
    if(!card||tapBlocked()||e.target.closest(tapExclusions)){
      cancelTaps();return;
    }
    if(contact&&contact.card===card&&contact[source]===undefined){
      contact[source]=id;
      return;
    }
    contact={[source]:id,x:t.clientX,y:t.clientY,time:performance.now(),
      scroll:scrollY,card,target:e.target};
  }
  function moved(t){
    return !t||Math.hypot(t.clientX-contact.x,t.clientY-contact.y)>14||
      Math.abs(scrollY-contact.scroll)>12;
  }
  function finishTap(e,t,source,id){
    if(!contact||contact[source]!==id)return;
    const now=performance.now();
    if(moved(t)||tapBlocked()||now-contact.time>400){cancelTaps();return}
    const {card,target,x,y,time,scroll}=contact;
    contact=null;
    const key=card.dataset.note;
    if(!firstTap||firstTap.key!==key||time-firstTap.time>440||
       Math.abs(scroll-firstTap.scroll)>12||Math.hypot(x-firstTap.x,y-firstTap.y)>38){
      firstTap={key,x,y,time:now,scroll};return;
    }
    cancelTaps();
    if(e.cancelable)e.preventDefault();
    const current=card.isConnected?card:feed.querySelector('article[data-note="'+CSS.escape(key)+'"]');
    if(current)current.ondblclick({target:current===card?target:current,clientX:t.clientX,clientY:t.clientY});
  }
  const capture={capture:true,passive:true};
  feed.addEventListener("pointerdown",e=>{
    if(e.pointerType==="mouse")return;
    if(!e.isPrimary||e.button!==0){cancelTaps();return}
    beginTap(e,e,"pointer",e.pointerId);
  },capture);
  feed.addEventListener("pointermove",e=>{
    if(contact?.pointer===e.pointerId&&moved(e))cancelTaps();
  },capture);
  feed.addEventListener("pointercancel",e=>{
    if(contact?.pointer===e.pointerId)cancelTaps();
  },capture);
  feed.addEventListener("pointerup",e=>{
    if(e.pointerType==="mouse"||contact?.pointer!==e.pointerId)return;
    if(contact.touch!==undefined){
      if(moved(e)){cancelTaps();return}
      contact.release={clientX:e.clientX,clientY:e.clientY};
      return;
    }
    finishTap(e,e,"pointer",e.pointerId);
  },{capture:true,passive:false});
  feed.addEventListener("touchstart",e=>{
    if(e.touches.length!==1){cancelTaps();return}
    const t=e.touches[0];
    beginTap(e,t,"touch",t.identifier);
  },capture);
  feed.addEventListener("touchmove",e=>{
    if(contact&&(e.touches.length!==1||moved(e.touches[0])))cancelTaps();
  },capture);
  feed.addEventListener("touchcancel",cancelTaps,capture);
  feed.addEventListener("touchend",e=>{
    if(e.touches.length){cancelTaps();return}

    const t=e.changedTouches[0];
    if(t)finishTap(e,t,"touch",t.identifier);
  },{capture:true,passive:false});
  // Some WebViews send click detail but no native dblclick.
  feed.addEventListener("click",e=>{
    // Some embedded browsers deliver pointerup and click but omit touchend.
    if(contact?.release&&contact.card===e.target.closest("article")&&!e.target.closest(tapExclusions)){
      finishTap(e,contact.release,"pointer",contact.pointer);
      if(activeCard)return;
    }
    if(e.detail===2&&!tapBlocked()&&!e.target.closest(tapExclusions)){
      e.target.closest("article[data-note]")?.ondblclick?.(e);
    }
  },true);
  document.addEventListener("visibilitychange",cancelTaps);
  for(const type of ["pointerdown","touchstart"])document.addEventListener(type,e=>{
    if(!feed.contains(e.target))cancelTaps();
  },capture);

  function card(p, n, nested = false) {
    let a = el(p, "article"),
      h = el(a, "div", "", "row");
    a.dataset.note=String(n.id);
    a.ondblclick = (event) => {
      if(tapBlocked())return;
      if(event.target.closest("article")!==a || event.target.closest(tapExclusions)) return;
      const body=event.target.closest(".body");
      let offset=n.text.length;
      if(body)try{
        const {clientX:x,clientY:y}=event;
        const point=document.caretPositionFromPoint?.(x,y) ?? document.caretRangeFromPoint?.(x,y);
        const node=point?.offsetNode ?? point?.startContainer;
        if(node && body.contains(node)){
          // Range and textarea both count UTF-16 units, including links and highlighted text.
          const prefix=document.createRange();
          prefix.selectNodeContents(body);
          prefix.setEnd(node,point.offset ?? point.startOffset);
          offset=prefix.toString().replace(/\r\n?/g,"\n").length;
        }
      }catch{offset=n.text.length}
      cancelTaps();
      window.getSelection()?.removeAllRanges();
      const line=body?.querySelector(".rich-line");
      const anchor=event.target.closest(".rich-line")||line;
      const index=anchor?Array.prototype.indexOf.call(anchor.parentElement.children,anchor):-1;
      const source=anchor&&narrow.matches?{index,rect:anchor.getBoundingClientRect()}:null;
      edit(n,a,offset,source);
    };
    if (!nested) {
      let check = el(h, "input");
      check.type = "checkbox";
      check.checked = selected.has(n.id);
      check.setAttribute("aria-label", "选择记录");
      enableSelection(a,check);
      check.onchange = () => {
        check.checked ? selected.add(n.id) : selected.delete(n.id);
        updateBatch();
      };
    }
    const time=el(h,"time",stamp(n.created),"grow");
    time.title=n.created+(n.changed?" · 编辑于 "+n.changed:"");
    const ops=options(h,"笔记操作");
    body(a, n.text);
    if (n.photo) {
      let img = el(a, "img");
      img.alt = "加载图片";
      img.onclick = () => narrow.matches ? previewPhoto(img) : img.classList.toggle("large");
      img.dataset.id = n.id;
      photoObserver.observe(img);
    }
    let chips = el(a, "div", "", "row");
    const written=new Set(inline(n.text));
    for (let t of n.tags.filter(t=>!written.has(t)))
      btn(
        chips,
        "#" + t,
        () => {
          $("tag").value = t;
          mode = "all";
          render();
          root.scrollIntoView({block:"start"});
        },
        "chip",
      );

    btn(ops, "编辑", () => edit(n,a));
    btn(ops,n.star?"取消收藏":"收藏",()=>classify([{...meta(n),star:!n.star}]));
    btn(ops, "复制", async () => {
      try {
        await navigator.clipboard.writeText(n.text);
      } catch {
        notify("请手动选中正文复制");
      }
    });
    if (!nested) {
      let panel = el(a, "div");
      btn(ops, "相关笔记", () => {
        if (panel.childNodes.length) return panel.replaceChildren();
        let matches = related(n);
        el(
          panel,
          "small",
          matches.length ? "按共同标签、词语和相近主题推荐" : "暂无相关笔记",
        );
        for (let { x } of matches) card(panel, x, true);
      });
    }
    btn(ops, "删除", () => {
      if (confirm("永久删除这条随手记及图片？"))
        mutate(async () => {
          await api("remove", meta(n));

          await load();
        });
    });
  }
  let photoQueue = Promise.resolve();
  const photoObserver = new IntersectionObserver((entries) =>
    entries.forEach(async (e) => {
      if (e.isIntersecting) {
        let img = e.target;
        photoObserver.unobserve(img);
        try {
          const request = photoQueue.then(() =>
            img.isConnected ? api("photo", { id: +img.dataset.id }) : null,
          );
          photoQueue = request.catch(() => {});
          const result = await request;
          if (!result) return;
          img.src = result.photo;
          img.alt = "随手记图片";
        } catch {
          img.alt = "图片加载失败，请重试";
        }
      }
    }),
  );

  async function mutate(fn) {
    if (busy || loading || photoBusy) return notify("请等待当前操作完成");
    busy = true;
    try {
      await fn();
    } catch (e) {
      notify(e.message);
    } finally {
      busy = false;
    }
  }
  function classify(changes, rename) {
    if (!ready) return notify("请先重新读取");
    if (!changes.length) return notify("请先选择记录");
    mutate(async () => {
      await api("classify", { changes, rename });
      await load();
    });
  }
  function renameTag(t) {
    let name = prompt(
      "新标签名（同名将合并，包含子标签，保留原文）",
      t,
    )?.trim();
    if (!name || name === t) return;
    let rows = notes.filter((n) => n.paths.includes(t));
    if (confirm("更新 " + rows.length + " 条记录？"))
      classify(
        rows.map((n) => ({
          ...meta(n),
          tags: unique(
            n.tags.map((x) =>
              x === t || x.startsWith(t + "/") ? name + x.slice(t.length) : x,
            ),
          ),
        })), [t,name],
      );
  };
  $("batch").onclick = () => {
    if (!selected.size) return notify("请先勾选记录");
    let extra = split(
      prompt("为选中的 " + selected.size + " 条添加标签") || "",
    );
    if (extra.length)
      classify(
        notes
          .filter((n) => selected.has(n.id))
          .map((n) => ({ ...meta(n), tags: unique([...n.tags, ...extra]) })),
      );
  };
  let draftKey = "journal-" + root.dataset.key.slice(-12),
    pending = "";
  function draft() {

    try {
      sessionStorage.setItem(
        draftKey,
        JSON.stringify([memo.value, labels.value, image, pending]),
      );
    } catch {
      notify("当前草稿无法在刷新后保留");
    }
  }
  function showImage() {
    let src = image || "";
    $("preview").hidden = !src;
    if (src) $("preview").src = src;
    else $("preview").removeAttribute("src");
    $("detach").hidden = !src;
  }
  function clearEditor() {

    image = null;
    memo.value = labels.value = pending = "";
    fit(memo);
    $("cancel").hidden = true;
    $("suggest").replaceChildren();
    showImage();
    draft();
  }
  const editDrafts=new Map();
  // Match the tapped line in viewport coordinates. Only move the live editor:
  // no duplicate content, delayed focus or scroll changes during keyboard opening.
  function liftNote(form,area,source){
    if(!source||!form.animate||matchMedia("(prefers-reduced-motion: reduce)").matches)return;
    const line=area.children[source.index];
    if(!line?.classList.contains("rich-line"))return;
    const dest=line.getBoundingClientRect(), clip=area.getBoundingClientRect();
    if(dest.bottom<=clip.top||dest.top>=clip.bottom)return;
    const dx=source.rect.left-dest.left, dy=source.rect.top-dest.top;
    if(Math.abs(dy)<4)return;
    moveNote(form,dx,dy,"journal-lift");
  }

  function moveNote(element,dx,dy,id){
    element.animate([
      {transform:`translate3d(${dx}px,${dy}px,0)`,zIndex:5},
      {transform:"translate3d(0,0,0)",zIndex:5}
    ],{id,duration:260,easing:"cubic-bezier(.22,.72,.24,1)"});
  }

  // Safari may pan the page while dismissing the keyboard. Keep the live
  // feed in screen coordinates until the return motion and keyboard settle.
  let releaseFeed=null;
  function holdFeed(origin,y){
    const view=window.visualViewport;
    const spacer=document.createElement("div");
    spacer.style.height=feed.offsetHeight+"px";
    feed.before(spacer);
    feed.style.left=origin.left+"px";
    feed.style.width=origin.width+"px";
    feed.style.position="fixed";
    const align=()=>{feed.style.top=origin.top+(view?.offsetTop||0)+"px"};
    align();
    view?.addEventListener("scroll",align);
    view?.addEventListener("resize",align);
    const events=["pointerdown","touchstart","wheel","keydown","pagehide"];
    const timer=setTimeout(release,420);
    function release(){
      clearTimeout(timer);
      for(const name of events)window.removeEventListener(name,release,true);
      view?.removeEventListener("scroll",align);
      view?.removeEventListener("resize",align);
      for(const key of ["position","left","width","top"])feed.style.removeProperty(key);
      spacer.remove();
      window.scrollTo({top:y,behavior:"instant"});
      releaseFeed=null;
    }
    releaseFeed=release;
    for(const name of events)window.addEventListener(name,release,{capture:true,passive:true});
  }

  function edit(n,a,offset=n.text.length,source=null) {
    if(activeCard)return;
    if(photoBusy||busy)return notify("正在保存，请稍后再试");
    releaseFeed?.();
    for(const animation of a.getAnimations?.()||[])
      if(animation.id==="journal-return")animation.cancel();
    const form=blankEditor.cloneNode(true), fields={};
    const draftId=n.id+":"+n.rev;
    const prior=editDrafts.get(draftId)||recall("edit:"+draftId,null);
    form.querySelectorAll(".note-format,.type-tools,.quick-control").forEach(x=>x.remove());
    for(const elem of [form,...form.querySelectorAll("[id]")]){
      fields[elem.id]=elem;
      elem.id="edit-"+elem.id;
    }
    const {memo:area,labels:input,cancel,save,attach,file,detach,preview}=fields;

    fields.suggest.replaceChildren();

    let photo=null;
    rich(area).value=prior?.text??n.text;
    input.value=n.tags.join(" ");
    cancel.hidden=false;
    save.textContent="保存修改";
    preview.hidden=true;preview.removeAttribute("src");
    detach.hidden=!n.photo;
    const previous=a.querySelector(":scope > img");
    if(previous?.src){preview.src=previous.src;preview.hidden=false}
    function replacePhoto(s) {
      photo=s; preview.hidden=detach.hidden=!s;
      if(s)preview.src=s;else preview.removeAttribute("src");
    }
    attach.onclick=()=>file.click();
    detach.onclick=()=>replacePhoto("");
    file.onchange=()=>picture(file.files[0],replacePhoto);
    area.onpaste=e=>{
      const f=e.clipboardData.files[0];
      if(f?.type.startsWith("image/")){e.preventDefault();picture(f,replacePhoto)}
    };

    const feedOrigin=feed.getBoundingClientRect();
    const originY=scrollY, originTop=a.getBoundingClientRect().top;
    const panel=focusNote(form,fields,n);
    if(prior){
      input.value=prior.labels;
      if(prior.photo!==null)replacePhoto(prior.photo);
      offset=Math.min(prior.pos,area.value.length);
    }
    formatting(area,form);
    tagHints(area,input,fields.suggest,form);
    panel.shell.append(form);
    activeCard=a;
    // Finish mounting and focus in the same user event, before any async work.
    area.focus({preventScroll:true});
    if(document.activeElement!==area)area.focus();
    try{area.setSelectionRange(offset,offset)}catch{area.focus()}
    if(!prior||prior.text===n.text)liftNote(form,area,source);
    // A synthesized click from the opening tap can land on the new backdrop.
    let backdropPressed=false;
    panel.shell.addEventListener("pointerdown",e=>{backdropPressed=e.target===panel.shell});
    panel.shell.addEventListener("click",e=>{
      if(!narrow.matches&&e.target===panel.shell&&backdropPressed)cancel.click();
      backdropPressed=false;
    });
    const locked=[];
    for(let node=panel?.shell||a;node!==root;node=node.parentElement)
      for(const peer of node.parentElement.children)
        if(peer!==node && !peer.inert && peer!==$("msg")){
          locked.push(peer);peer.inert=true;
        }
    function warn(e){e.preventDefault();e.returnValue=""}
    window.addEventListener("beforeunload",warn);
    function close(fold=false){
      // Capture before blur. Animate the restored card, independent of the
      // keyboard-driven sheet height and without delaying draft persistence.
      const moving=source&&narrow.matches&&a.animate&&!matchMedia("(prefers-reduced-motion: reduce)").matches;
      const index=source?.index??0;
      const from=moving&&(area.children[index]||area.querySelector(".rich-line"))?.getBoundingClientRect();
      const clip=from&&area.getBoundingClientRect();
      area.hideHints?.();
      window.removeEventListener("beforeunload",warn);
      for(const peer of locked)peer.inert=false;
      fitObserver.unobserve(area);
      activeCard=null;
      panel.remove();
      if(ready&&notes.find(item=>item.id===n.id)!==n)render();
      if(fold&&narrow.matches&&a.isConnected&&feedOrigin.width)holdFeed(feedOrigin,originY);
      scrollTo(0,originY);
      if(!from||!a.isConnected)return;
      const body=a.querySelector(".body");
      const line=body?.children[index]||body?.querySelector(".rich-line");
      if(!line)return;
      const to=line.getBoundingClientRect();
      const visible=from.bottom>clip.top&&from.top<clip.bottom;
      const dy=visible?from.top-to.top:clip.top-body.getBoundingClientRect().top;
      if(Math.abs(dy)>3)moveNote(a,from.left-to.left,dy,"journal-return");
    }
    cancel.onclick=()=>{
      if(busy||photoBusy)return;
      if(area.value!==n.text||input.value!==panel.extras.join(" ")||photo!==null){
        editDrafts.set(draftId,{text:area.value,labels:input.value,photo,pos:area.selectionStart});
      }else editDrafts.delete(draftId);
      remember("edit:"+draftId,editDrafts.get(draftId)||null);
      close(true);
    };
    save.onclick=()=>mutate(async()=>{
      if(!area.value.trim())return notify("请先输入正文");
      const original=inline(n.text), now=inline(area.value);
      const updated=panel?unique([...split(input.value),...now.filter(t=>!original.includes(t)||n.tags.includes(t))]):unique([...split(input.value).filter(t=>!original.includes(t)||now.includes(t)),
        ...now.filter(t=>!original.includes(t))]);
      form.inert=true;
      try{
        await api("write",{...meta(n),text:area.value,tags:updated,photo});
        editDrafts.delete(draftId);
        remember("edit:"+draftId,null);
        const top=originTop;
        close();
        await load();
        const card=feed.querySelector('[data-note="'+n.id+'"]');
        if(card) window.scrollBy(0,card.getBoundingClientRect().top-top);
      }finally{form.inert=false}
    });
    form.onkeydown=e=>{
      if(e.isComposing)return;
      if(e.key==="Escape"){e.preventDefault();cancel.click()}
      if(e.key==="Enter"&&(e.ctrlKey||e.metaKey)){e.preventDefault();save.click()}
    };
  }
  $("cancel").onclick = () => {
    if (!busy && !photoBusy) clearEditor();
  };
  function changed() {
    fit(memo);
    pending = "";
    draft();
  }

  function tagHints(area,input,box,form){
    form.append(box);
    box.className="tag-hints";
    box.setAttribute("popover","manual");
    box.setAttribute("aria-label","已有标签");
    let owner,composing=false;
    function hide(){
      if(box.matches(":popover-open"))box.hidePopover();
      box.replaceChildren();
    }
    function place(){
      if(!box.matches(":popover-open")||!owner)return;
      const v=window.visualViewport,top=(v?.offsetTop||0)+8,bottom=top+(v?.height||innerHeight)-16;
      const sel=getSelection(),r=owner===area&&sel.rangeCount?sel.getRangeAt(0).getBoundingClientRect():owner.getBoundingClientRect();
      const rect=r.height?r:owner.getBoundingClientRect();
      const above=rect.top-top-5,below=bottom-rect.bottom-5;
      const up=above>=Math.min(180,below);
      box.style.maxHeight=Math.max(40,Math.min(245,up?above:below))+"px";
      box.style.top=(up?Math.max(top,rect.top-box.offsetHeight-5):rect.bottom+5)+"px";
      box.style.left=Math.max(10,Math.min(innerWidth-box.offsetWidth-10,rect.left-8))+"px";
    }
    function update(){
      const field=document.activeElement;
      if(composing||!form.isConnected||field!==area&&field!==input)return hide();
      const pos=field.selectionStart,s=field.value;
      if(pos!==field.selectionEnd)return hide();
      const before=s.slice(0,pos);
      const m=field===area?before.match(/(?:^|\s)#([^\s#]*)$/):before.match(/(?:^|[\s,，])#?([^\s#,，]*)$/);
      if(!m||field===input&&!m[1]&&!before.endsWith("#"))return hide();
      const query=m[1].toLowerCase();
      const from=pos-m[1].length;
      const suffix=s.slice(pos).match(/^[\p{L}\p{N}_./，！（）-]*/u)[0];
      const end=pos+suffix.length;
      const matches=tags.filter(t=>t.toLowerCase().includes(query));
      const score=t=>{const x=t.toLowerCase();return x===query?0:x.startsWith(query)?1:x.split("/").some(p=>p.startsWith(query))?2:3};
      if(query)matches.sort((a,b)=>score(a)-score(b));
      if(!matches.length)return hide();
      owner=field;box.replaceChildren();
      for(const tag of matches.slice(0,60)){
        const choice=btn(box,tag,()=>{
          hide();
          if(field.value!==s)return;
          field.focus({preventScroll:true});
          const text=tag+(/\s/.test(s[end]||"")?"":" ");
          if(field===area)area.replaceRich(text,from,end);
          else{
            field.setRangeText(text,from,end,"end");
            field.dispatchEvent(new Event("input",{bubbles:true}));
          }
          hide();
        });
        choice.type="button";
        choice.onmousedown=e=>e.preventDefault();
      }
      if(!box.matches(":popover-open"))box.showPopover();
      box.scrollTop=0;place();requestAnimationFrame(place);
    }
    for(const field of [area,input]){
      field.addEventListener("compositionstart",()=>{composing=true;hide()});
      field.addEventListener("compositionend",()=>{composing=false;queueMicrotask(update)});
      for(const event of ["input","click"])field.addEventListener(event,update);
      field.addEventListener("keydown",e=>{
        if(e.key==="Escape"&&box.matches(":popover-open")){e.stopPropagation();e.preventDefault();hide()}
      });
      field.addEventListener("blur",()=>setTimeout(()=>{if(!form.contains(document.activeElement))hide()},160));
      field.addEventListener("scroll",place);
    }
    form.addEventListener("pointerdown",e=>{if(!box.contains(e.target)&&!area.contains(e.target)&&e.target!==input)hide()});
    box.addEventListener("toggle",()=>{
      for(const event of ["resize","scroll"]){
        if(box.matches(":popover-open"))visualViewport?.addEventListener(event,place);
        else visualViewport?.removeEventListener(event,place);
      }
    });
    area.hideHints=hide;
  }

  memo.oninput = labels.oninput = changed;
  tagHints(memo,labels,$("suggest"),$("editor"));
  $("attach").onclick = () => $("file").click();
  $("detach").onclick = () => {
    image = "";
    showImage();
    changed();
  };
  async function picture(file, accept) {
    if (!file || busy || photoBusy) return;
    photoBusy = true;
    try {
      if (file.size > 20000000) throw Error();
      let bitmap = await createImageBitmap(file),
        c = document.createElement("canvas"),
        scale = Math.min(1, 1400 / Math.max(bitmap.width, bitmap.height));
      c.width = bitmap.width * scale;
      c.height = bitmap.height * scale;
      let ctx = c.getContext("2d");
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(bitmap, 0, 0, c.width, c.height);
      bitmap.close();
      let s = c.toDataURL("image/jpeg", 0.82);
      if (s.length > 950000) s = c.toDataURL("image/jpeg", 0.45);
      if (s.length > 950000) throw Error();
      if(accept) return accept(s);
      image = s;
      showImage();
      changed();
    } catch {
      notify("图片过大或无法读取");
    } finally {
      photoBusy = false;
      $("file").value = "";
    }
  }
  $("file").onchange = (e) => picture(e.target.files[0]);
  memo.onpaste = (e) => {
    let f = e.clipboardData.files[0];
    if (f?.type.startsWith("image/")) {
      e.preventDefault();
      picture(f);
    }
  };
  $("save").onclick = () =>
    mutate(async () => {
      if (!memo.value.trim()) return notify("请先输入正文");
      let old = [],
        t = unique([
          ...split(labels.value),
          ...inline(memo.value).filter((x) => !old.includes(x)),
        ]);
      pending ||= uid();
      draft();
      let payload = {
        id: 0, star: false,
        uid: pending,
        text: memo.value,
        tags: t,
        photo: image,
      };
      $("editor").inert = true;
      try {
        let queued=false;
        try {
          if(narrow.matches && !navigator.onLine) throw new TypeError("offline");
          await api("write", payload);
        } catch(error) {
          if(!narrow.matches || !(error instanceof TypeError)) throw error;
          if(t.length>100 || t.some(tag=>tag.length>128 || !/^[\p{L}\p{N}_.，！（）-]+(?:\/[\p{L}\p{N}_.，！（）-]+)*$/u.test(tag)) || new Blob([JSON.stringify(payload)]).size>2499900 || payload.text.length>1250000)throw Error("请检查正文长度及标签格式后再保存");
          await JournalOutbox.put(payload);
          queued=true;
        }
        clearEditor();
        reset();
        compose(false);
        if(queued){
          setTimeout(syncQueue,0);
        } else {
          await load();
        }
      } finally {
        $("editor").inert = false;
        
      }
    });
  root.addEventListener("keydown", (e) => {
    if (activeCard || e.isComposing) return;
    if (
      (e.ctrlKey || e.metaKey) &&
      e.key === "Enter" &&
      $("editor").contains(e.target)
    ) {
      e.preventDefault();
      $("save").click();
    }
    if (e.key === "Escape") compose(false);
  });
  function reset() {
    for (let id of ["query",...filterIds])
      $(id).value = "";
    toggleFilters(false);
    limit = 20;
    render();
  }
  $("reset").onclick = reset;
  $("retry").onclick = load;
  for (let id of ["all", "stars"])
    $(id).onclick = () => {
      if(id==="all") $("tag").value="";
      mode = id;
      limit = 20;
      render();
    };
  for (let id of ["query",...filterIds])
    $(id).oninput = () => {
      if(id==="tag") for(const parent of paths($("tag").value).slice(0,-1)) expanded.add(parent);
      limit = 20;
      render();
    };
  $("more").onclick = () => {
    limit += 20;
    render();
  };
  new IntersectionObserver((es) => {
    if (!activeCard && es[0].isIntersecting && !$("more").hidden) $("more").click();
  }).observe($("more"));
  try {
    let d = JSON.parse(sessionStorage.getItem(draftKey));
    if (d) {
      [memo.value, labels.value, image, pending] = d;
      showImage();
    }
  } catch {}
  function fit(field){
    if(field.isContentEditable)return;
    field.style.height="0px";
    field.style.height=field.scrollHeight+2+"px";
  }
  const widths=new WeakMap();
  const fitObserver=new ResizeObserver(entries=>{
    for(const {target,contentRect} of entries){
      if(widths.get(target)!==contentRect.width){
        widths.set(target,contentRect.width);
        fit(target);
      }
    }
  });
  function observeWidth(field){fitObserver.observe(field)}
  observeWidth(memo);
  fit(memo);
  // Mobile navigation and reading state are scoped to the current session.
  function remember(name,value){
    try{sessionStorage.setItem(draftKey+":"+name,JSON.stringify(value))}catch{}
  }
  function recall(name,fallback){
    try{return JSON.parse(sessionStorage.getItem(draftKey+":"+name))??fallback}catch{return fallback}
  }
  for(const branch of recall("branches",[])) expanded.add(branch);
  const journalSettings=$("journal-settings");
  document.addEventListener("click",e=>{
    if(journalSettings.open&&!journalSettings.contains(e.target))journalSettings.open=false;
  });
  journalSettings.addEventListener("keydown",e=>{
    if(e.key==="Escape"){journalSettings.open=false;journalSettings.querySelector("summary").focus();e.stopPropagation()}
  });
  function drawer(open){
    journalSettings.open=false;
    root.classList.toggle("drawer",open);
    $("veil").hidden=!open;
    $("drawer-open").setAttribute("aria-expanded",String(open));
    root.querySelector(".q-stream").inert=open;
    if(open) $("drawer-close").focus({preventScroll:true});
  }
  $("drawer-open").onclick=()=>drawer(true);
  $("drawer-close").onclick=$("veil").onclick=()=>drawer(false);
  for(const id of ["stars","all"]) $(id).addEventListener("click",()=>drawer(false));
  $("journal-title").onclick=()=>scrollTo({top:0,behavior:"smooth"});
  let gesture;
  $("directory").addEventListener("touchstart",e=>gesture=e.touches[0],{passive:true});
  $("directory").addEventListener("touchend",e=>{
    const t=e.changedTouches[0];
    if(gesture && gesture.clientX-t.clientX>65 && Math.abs(t.clientY-gesture.clientY)<60) drawer(false);
  });
  const scheme=matchMedia("(prefers-color-scheme:dark)");
  let theme="auto";
  try{theme=localStorage.getItem("journal-theme")||theme}catch{}
  function paint(){
    const dark=theme==="dark" || (theme==="auto" && scheme.matches);
    root.classList.toggle("night",dark);
    $("theme").textContent=({auto:"跟随系统",light:"浅色",dark:"深色"})[theme];
    if(narrow.matches)document.querySelector('meta[name="theme-color"]')?.setAttribute("content",dark?"#161d20":"#f5f7fa");
  }
  $("theme").onclick=()=>{
    theme=({auto:"light",light:"dark",dark:"auto"})[theme]||"auto";
    try{localStorage.setItem("journal-theme",theme)}catch{}
    paint();
  };
  scheme.addEventListener("change",paint);
  paint();
  const help=$("install-help");
  if(new URLSearchParams(location.search).has("install") && !navigator.standalone && !matchMedia("(display-mode: standalone)").matches) help.showModal();
  help.querySelector("button").onclick=()=>help.close();
  function snapshot(){
    return {y:scrollY,limit,mode,fields:Object.fromEntries(["query",...filterIds].map(id=>[id,$(id).value])),
      unfolded:[...feed.querySelectorAll(":scope > article > .body:not(.short)")].map(b=>b.parentElement.dataset.note)};
  }
  function restore(state){
    mode=state.mode;limit=state.limit;
    for(const [id,value] of Object.entries(state.fields)) $(id).value=value;
    render();
    for(const card of feed.children) if(state.unfolded.includes(card.dataset.note)){
      const body=card.querySelector(".body.short");
      if(body?.nextElementSibling?.textContent==="展开")body.nextElementSibling.click();
    }
    requestAnimationFrame(()=>scrollTo(0,state.y));
  }
  let savedView=null;
  const returning=["reload","back_forward"].includes(performance.getEntriesByType("navigation")[0]?.type);
  let position=narrow.matches && returning ? recall("view",null):null;
  function restorePosition(){
    if(position){const state=position;position=null;restore(state)}
  }
  addEventListener("pagehide",()=>{if(narrow.matches && ready)remember("view",savedView||snapshot())});
  function search(open){
    if(open && !savedView){
      savedView=snapshot();
      compose(false);
      root.classList.add("searching");
      $("recent").replaceChildren();
      const history=recall("recent",[]);
      for(const word of history)btn($("recent"),word,()=>{
        $("query").value=word;limit=20;render();$("query").focus();
      },"chip");
      if(history.length)btn($("recent"),"清空历史",()=>{remember("recent",[]);$("recent").replaceChildren()});
      scrollTo(0,0);
      $("query").focus();
    }else if(!open && savedView){
      const word=$("query").value.trim();
      if(word)remember("recent",unique([word,...recall("recent",[])]).slice(0,5));
      $("query").blur();
      toggleFilters(false);
      root.classList.remove("searching");
      const old=savedView;savedView=null;restore(old);
    }
  }
  $("search-open").onclick=()=>search(true);
  $("search-back").onclick=()=>search(false);
  function compose(open){
    if(!open){
      if($("dock").contains(document.activeElement))document.activeElement.blur();
      root.classList.remove("full");
      memo.closeTools?.();memo.hideHints?.();
      $("expand").textContent="全屏";
    }
    root.classList.toggle("writing",open);
    fit(memo);
  }
  memo.addEventListener("focus",()=>{
    if(root.classList.contains("writing"))return;
    compose(true);
    if(memo.value)memo.setSelectionRange(memo.value.length);
  });
  // Focus during the gesture so iOS can open the keyboard. Do not let a
  // later synthetic click reposition the caret after the sheet expands.
  memo.addEventListener("pointerdown",e=>{
    if(!narrow.matches||root.classList.contains("writing")||!e.isPrimary)return;
    e.preventDefault();
    memo.focus({preventScroll:true});
  });
  // Never let a tap on the covered feed dismiss a phone draft or open a link.
  document.addEventListener("click",e=>{
    if(!root.classList.contains("writing")||$("dock").contains(e.target))return;
    e.preventDefault();
    e.stopPropagation();
    if(!narrow.matches)compose(false);
  },true);
  function wireExpand(button,host,area){
    button.onmousedown=e=>e.preventDefault();
    button.onclick=()=>{
      button.textContent=host.classList.toggle("full")?"缩小":"全屏";
      area.focus({preventScroll:true});
    };
  }
  wireExpand($("expand"),root,memo);
  $("new-fold").onclick=()=>compose(false);
  $("camera").onclick=()=>{compose(true);$("file").click()};
  let viewportFrame=0;
  function scheduleViewport(){
    if(viewportFrame)return;
    viewportFrame=requestAnimationFrame(()=>{
      viewportFrame=0;
      viewport();
      const area=document.activeElement;
      if(!area?.classList.contains("rich-note"))return;
      const sel=getSelection();
      if(!sel.rangeCount||!sel.isCollapsed||!area.contains(sel.anchorNode))return;
      const box=sel.getRangeAt(0).getBoundingClientRect(),view=area.getBoundingClientRect();
      if(!box.height&&area.selectionEnd===area.value.length)area.scrollTop=area.scrollHeight;
      else if(box.height&&box.bottom>view.bottom-4)area.scrollTop+=box.bottom-view.bottom+4;
    });
  }
  function viewport(){
    const v=window.visualViewport;
    root.style.setProperty("--keyboard",Math.max(0,innerHeight-(v?.height||innerHeight)-(v?.offsetTop||0))+"px");
    root.style.setProperty("--view-top",(v?.offsetTop||0)+"px");
    root.classList.toggle("keyboard-open",!!v && innerHeight-v.height>100);
    root.style.setProperty("--screen",(v?.height||innerHeight)+"px");
  }
  viewport();
  window.visualViewport?.addEventListener("resize",scheduleViewport);
  window.visualViewport?.addEventListener("scroll",scheduleViewport);
  narrow.addEventListener("change",()=>{
    if(!activeCard){drawer(false);search(false);compose(false);render()}
    paint();
  });
  document.addEventListener("keydown",e=>{
    if(e.key!=="Escape" || activeCard || !narrow.matches || root.querySelector(":popover-open,dialog[open]"))return;
    if(root.classList.contains("drawer"))drawer(false);
    else if(savedView && e.target!==$("filter-toggle"))search(false);
    else compose(false);
  });
  function stamp(value){
    if(!narrow.matches)return value.slice(0,16);
    const date=value.slice(0,10),now=new Date(Date.now()+28800000).toISOString().slice(0,10);
    const days=(Date.parse(now)-Date.parse(date))/86400000;
    return (days===0?"今天":days===1?"昨天":date.slice(0,4)===now.slice(0,4)?date.slice(5):date)+" "+value.slice(11,16);
  }
  function enableSelection(card,check){
    let hold,start;
    const cancel=()=>clearTimeout(hold);
    card.addEventListener("pointerdown",e=>{
      if(!narrow.matches || root.classList.contains("writing") || activeCard || e.target.closest("button,input,img,a,textarea,article")!==card)return;
      start=e;
      hold=setTimeout(()=>{
        cancelTaps();
        window.getSelection()?.removeAllRanges();
        check.click();
      },550);
    });
    card.addEventListener("pointermove",e=>{
      if(start && Math.hypot(e.clientX-start.clientX,e.clientY-start.clientY)>9)cancel();
    });
    for(const event of ["pointerup","pointercancel","pointerleave"])card.addEventListener(event,cancel);
    card.addEventListener("contextmenu",e=>{
      if(narrow.matches && !e.target.closest("a,img,textarea,input"))e.preventDefault();
    });
  }
  $("finish").onclick=()=>{selected.clear();render()};
  const viewer=$("viewer"),large=viewer.querySelector("img");
  function previewPhoto(img){
    if(!img.getAttribute("src"))return;
    large.src=img.src;viewer.showModal();
  }
  viewer.onclick=e=>{if(e.target!==large)viewer.close()};
  viewer.onclose=()=>large.removeAttribute("src");
  let pull=null;
  feed.addEventListener("touchstart",e=>{
    pull=!root.classList.contains("writing") && scrollY<=0 && narrow.matches && !activeCard && !savedView && !selected.size && e.touches.length===1 ? e.touches[0]:null;
  },{passive:true});
  feed.addEventListener("touchend",e=>{
    const t=e.changedTouches[0];
    if(pull && t.clientY-pull.clientY>90 && Math.abs(t.clientX-pull.clientX)<65 && !busy && !loading && !activeCard){
      load();
    }
    pull=null;
  });
  let syncing=false;
  async function syncQueue(){
    if(syncing || !window.indexedDB || typeof JournalOutbox==="undefined")return;
    syncing=true;
    let sent=false;
    try{
      const ids=await JournalOutbox.keys();
      $("queue").hidden=!ids.length;
      if(!ids.length)return;
      $("queue").textContent=ids.length+" 条待同步 · 点击重试";
      if(!navigator.onLine || activeCard || loading || busy)return;
      for(const id of ids){
        const payload=await JournalOutbox.read(id);
        if(!payload)continue;
        await api("write",payload);
        await JournalOutbox.remove(id);
        sent=true;
      }
      $("queue").hidden=true;
      if(sent){
        if(!activeCard && !busy && !loading)await load();
      }
    }catch(e){
      if(!$("queue").hidden)$("queue").textContent="同步未完成 · 点击重试";
      if(!$("queue").hidden && document.activeElement===$("queue"))notify(e.message);
    }finally{syncing=false}
  }
  $("queue").onclick=syncQueue;
  setInterval(()=>{if(!document.hidden && !$("queue").hidden && navigator.onLine && !busy && !loading)syncQueue()},60000);
  addEventListener("online",syncQueue);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)syncQueue()});

  
  const transfer=$("flomo-dialog"), source=$("flomo-file"), outcome=$("flomo-status");
  const confirmImport=$("flomo-submit");
  $("flomo-open").onclick=()=>transfer.showModal();
  $("flomo-close").onclick=()=>transfer.close();
  async function transferFile(commit){
    const file=source.files[0];
    confirmImport.hidden=true;
    if(!file)return;
    source.disabled=true;
    outcome.textContent=commit?"正在导入并校验…":"正在核对导出文件…";
    try{
      const response=await fetch("/quick-notes",{method:"POST",body:file,cache:"no-store",
        headers:{"X-CSRF-Token":root.dataset.key,"X-Flomo":commit?"import":"preview"}});
      if(response.redirected || [401,403].includes(response.status))throw Error("请重新登录后再导入");
      if(!response.ok)throw Error(response.status===413?"文件过大，请改选解压后的 HTML（仅正文）":"导入失败，请检查导出文件或重新尝试");
      const r=await response.json();
      outcome.textContent=commit?
        "共 "+r.total+" 条，新增 "+r.added+" 条，已导入跳过 "+r.skipped+" 条，与原文一致 "+r.verified+" 条，图片 "+r.images+" 张。":
        "共 "+r.total+" 条，图片 "+r.images+" 张，已导入 "+r.skipped+" 条。"+r.first+" 至 "+r.last;
      if(commit){
        source.value="";
        await load();
      }else confirmImport.hidden=false;
    }catch(e){outcome.textContent=e.message}
    finally{source.disabled=false}
  }
  source.onchange=()=>transferFile(false);
  confirmImport.onclick=()=>transferFile(true);
  if(new URLSearchParams(location.search).get("import")==="flomo")transfer.showModal();


  function rich(area){
    let value="",last=[0,0],composing=false,internal=false;
    const undo=[],redo=[];
    function offset(node,i){
      const r=document.createRange();
      r.selectNodeContents(area);r.setEnd(node,i);
      return r.toString().length;
    }
    function selection(){
      const sel=getSelection();
      if(!sel.rangeCount)return last;
      const r=sel.getRangeAt(0);
      if(!area.contains(r.commonAncestorContainer))return last;
      const a=offset(r.startContainer,r.startOffset);
      return last=[a,a+r.toString().length];
    }
    function point(index){
      const walk=document.createTreeWalker(area,NodeFilter.SHOW_TEXT);
      let n,total=0,prev;
      while((n=walk.nextNode())){
        if(!n.parentElement.closest("[hidden]")){
          if(index<=total+n.length)return [n,Math.max(0,index-total)];
          prev=[n,n.length];
        }
        total+=n.length;
      }
      return prev||[area,0];
    }
    function select(a,b=a){
      last=[a,b];
      if(document.activeElement!==area)return;
      const r=document.createRange();
      if(!a&&b===value.length&&b)r.selectNodeContents(area);
      else if(a===b&&a===value.length&&area.lastElementChild){
        r.selectNodeContents(area.lastElementChild);
        r.collapse(false);
      }else{
        r.setStart(...point(a));
        if(a===b)r.collapse(true);else r.setEnd(...point(b));
      }
      const sel=getSelection();
      if(r.collapsed)sel.collapse(r.startContainer,r.startOffset);
      else{sel.removeAllRanges();sel.addRange(r)}
      const box=r.getBoundingClientRect(),view=area.getBoundingClientRect();
      if(box.height&&box.bottom>view.bottom)area.scrollTop+=box.bottom-view.bottom+4;
      else if(box.height&&box.top<view.top)area.scrollTop-=view.top-box.top+4;
    }
    function draw(s){
      value=s;area.replaceChildren();
      typeset(area,s,(p,t)=>{if(t)p.append(t)},true);
      area.classList.toggle("empty",!s);
    }
    function apply(s,a,b=a,remember=true){
      if(remember&&s!==value){
        undo.push([value,...last]);redo.length=0;
        if(undo.length>Math.max(5,Math.min(100,2000000/(1+value.length))))undo.shift();
      }
      draw(s);select(a,b);
      internal=true;
      try{area.dispatchEvent(new Event("input",{bubbles:true}))}finally{internal=false}
    }
    function replace(t,a,b,start=a+t.length,end=start){
      apply(value.slice(0,a)+t+value.slice(b),start,end);
    }
    function history(back){
      const from=back?undo:redo,to=back?redo:undo;
      if(from.length){to.push([value,...selection()]);apply(...from.pop(),false)}
    }
    Object.defineProperties(area,{
      value:{get:()=>value,set:s=>{undo.length=redo.length=0;last=[0,0];draw(s)}},
      selectionStart:{get:()=>selection()[0]},selectionEnd:{get:()=>selection()[1]}
    });
    area.setSelectionRange=select;
    area.setRangeText=(t,a,b)=>replace(t,a,b);
    area.replaceRich=replace;
    area.addEventListener("compositionstart",()=>{composing=true;selection()});
    function read(){
      if(internal||composing)return;
      const s=area.textContent.replace(/\u00a0/g," ");
      if(value!==s)apply(s,...selection());
    }
    area.addEventListener("compositionend",()=>{composing=false;queueMicrotask(read)});
    area.addEventListener("input",e=>{
      if(internal)return;
      e.stopImmediatePropagation();
      if(!e.isComposing)read();
    },true);
    area.addEventListener("keydown",e=>{
      if(e.isComposing||!(e.metaKey||e.ctrlKey))return;
      const k=e.key.toLowerCase();
      if(k==="z"||k==="y"){e.preventDefault();history(k==="z"&&!e.shiftKey)}
      if(k==="a"){e.preventDefault();select(0,value.length)}
    });
    area.addEventListener("paste",e=>{
      e.preventDefault();
      if(!e.clipboardData.files.length)replace(e.clipboardData.getData("text/plain").replace(/\r\n?/g,"\n"),...selection());
    });
    area.addEventListener("drop",e=>e.preventDefault());
    area.handleInput=e=>{
      if(e.defaultPrevented||!e.cancelable||composing||e.isComposing)return;
      const type=e.inputType;
      let [a,b]=selection();
      if(type.startsWith("history")){e.preventDefault();history(type==="historyUndo");return}
      if(type==="insertParagraph"||type==="insertLineBreak"){
        e.preventDefault();replace("\n",a,b);return;
      }
      if(type==="insertText"&&e.data!=null){
        e.preventDefault();replace(e.data,a,b);return;
      }
      if(!type.startsWith("delete"))return;
      e.preventDefault();
      if(a===b){
        const back=type.endsWith("Backward");
        const prefix=value.slice(0,a).split("\n").pop();
        if(back&&/^[ \t]*(?:#{1,2}|>|•|☐|☑|\d+[.、]) $/.test(prefix)){
          replace("",a-prefix.length,b);return;
        }
        const target=e.getTargetRanges?.()[0];
        if(target&&area.contains(target.startContainer)&&area.contains(target.endContainer)){
          a=offset(target.startContainer,target.startOffset);
          b=offset(target.endContainer,target.endOffset);
        }
        if(a===b){
          if(back)a-=Array.from(value.slice(0,a)).pop()?.length||0;
          else b+=Array.from(value.slice(b))[0]?.length||0;
        }
      }
      if(a!==b)replace("",a,b);
    };
    draw("");return area;
  }

  function formatting(area,form){
    const bar=document.createElement("div");
    bar.className="note-format";
    bar.hidden=true;

    const attach=form.querySelector('[id$="attach"]');
    const toggle=btn(form,"⋯",()=>{
      const open=bar.hidden;
      tags.classList.remove("tags-open");
      area.focus({preventScroll:true});
      show(open);
    },"type-tools");
    toggle.title="文字排版";
    toggle.type="button";
    toggle.setAttribute("aria-label","文字排版");
    toggle.onmousedown=e=>e.preventDefault();
    const row=attach.parentElement;
    row.classList.add("note-actions");
    const save=form.querySelector('[id$="save"]');
    const tags=form.querySelector('[id$="labels"]');
    {
      const hash=btn(row,"#",()=>{
        const a=area.selectionStart,b=area.selectionEnd;
        area.focus({preventScroll:true});
        area.replaceRich(a&&!/\s/.test(area.value[a-1])?" #":"#",a,b);
      },"quick-control");
      hash.setAttribute("aria-label","插入标签");
      hash.onmousedown=e=>e.preventDefault();
      attach.before(hash);
      attach.setAttribute("aria-label","添加图片");
      attach.innerHTML='<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="4"/><circle cx="9" cy="9" r="1"/><path d="m4 18 5-5 3 3 4-5 5 5"/></svg>';
      const editTags=btn(bar,"标签",()=>{
        tags.hidden=false;
        tags.classList.add("tags-open");
        if(tags.classList.contains("tags-open"))tags.focus();else area.focus();
        show(false);
      });
      editTags.onmousedown=e=>e.preventDefault();
    }
    save.before(toggle);
    row.append(bar);
    const list=/^([ \t]*)(•|-|\d{1,8}[.．、]|☐|☑|>)(?:[ \t]|(?<=、))/;
    function replace(from,to,value,start=from+value.length,end=start){
      area.focus({preventScroll:true});
      area.replaceRich(value,from,to,start,end);
      show();
    }
    function action(kind){
      const s=area.value,a=area.selectionStart,b=area.selectionEnd;
      if(kind==="B"||kind==="S"){
        const m=kind==="B"?"**":"~~";
        if(a>=2&&s.slice(a-2,a)===m&&s.slice(b,b+2)===m)
          return replace(a-2,b+2,s.slice(a,b),a-2,b-2);
        const value=s.slice(a,b).split("\n").map(t=>t.length>=4&&t.startsWith(m)&&t.endsWith(m)?t.slice(2,-2):t||a===b?m+t+m:"").join("\n");
        return replace(a,b,value,a===b?a+2:a,a===b?a+2:a+value.length);
      }
      const left=s.slice(0,a).lastIndexOf("\n")+1;
      const right=s.indexOf("\n",b>a&&s[b-1]==="\n"?b-1:b);
      const end=right<0?s.length:right;
      const lines=s.slice(left,end).split("\n");
      let first=1;
      if(kind==="1."){
        const previous=s.slice(0,left).split("\n");
        const level=lines[0].match(/^ */)[0];
        for(let n=previous.length-2;n>=0;n--){
          const row=previous[n];
          if(!row.trim())break;
          if(row.startsWith(level+"\t")||row.startsWith(level+"  "))continue;
          const number=row.match(/^( *)(\d+)[.．、]/);
          if(number&&number[1]===level)first=Number(number[2])+1;
          break;
        }
      }
      const result=lines.map((line,i)=>{
        if(kind==="1.")line=line.replace(/^( *)\t/,"$1");
        if(kind==="→")return "  "+line;
        if(kind==="←")return line.replace(/^(  ?|\t)/,"");
        const indent=line.match(/^[ \t]*/)[0];
        const t=line.slice(indent.length);
        if(kind==="☐"&&/^[☐☑] /.test(t))return indent+(t[0]==="☐"?"☑":"☐")+t.slice(1);
        const prefix=({"H1":"# ","H2":"## ","1.":(i+first)+". "})[kind]||kind+" ";
        if(t.startsWith(prefix)||kind==="1."&&/^\d+[.、] /.test(t))return indent+t.slice(t.indexOf(" ")+1);
        return indent+prefix+t.replace(/^(?:#{1,2}|•|-|\d{1,8}[.、]|☐|☑|>) /,"");
      }).join("\n");
      if(result===s.slice(left,end))return;
      const cursor=Math.max(left,a+result.length-(end-left));
      replace(left,end,result,a===b?cursor:left,a===b?cursor:left+result.length);
    }
    for(const [k,name] of Object.entries({B:"加粗",H1:"一级标题",H2:"二级标题","1.":"编号","•":"圆点","→":"增加缩进","←":"减少缩进","☐":"待办或切换完成",">":"引用",S:"删除线"})){
      const common=k==="B"||k==="1."||k==="•";
      const button=btn(bar,common?k:name,()=>{action(k);show(false)},common?"quick-control":"");
      if(common){
        toggle.before(button);
        if(k==="•")button.innerHTML='<svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true"><circle cx="4" cy="6" r="1.6"/><circle cx="4" cy="12" r="1.6"/><circle cx="4" cy="18" r="1.6"/><path d="M9 6h12M9 12h12M9 18h12" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';
        if(k==="1.")button.innerHTML='<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M9 6h12M9 12h12M9 18h12M2 4h1v5M2 14q3-2 3 1l-3 4h3"/></svg>';
      }
      button.type="button";
      button.title=name;
      button.setAttribute("aria-label",name);
      button.onmousedown=e=>e.preventDefault();
    }
    function show(open=false){
      bar.hidden=!open;
      toggle.setAttribute("aria-expanded",String(open));
    }
    area.closeTools=()=>{show(false);tags.classList.remove("tags-open")};
    area.addEventListener("pointerdown",()=>show(false));
    area.addEventListener("input",()=>show(false));
    show(false);
    function enter(e){
      const a=area.selectionStart,s=area.value,left=s.slice(0,a).lastIndexOf("\n")+1;
      const closing=s.slice(a,a+2);
      if(a===area.selectionEnd&&(closing==="**"||closing==="~~")&&s.slice(left,a).includes(closing)){
        e.preventDefault();
        const m=s.slice(left,a).match(list);
        const next=m?m[1]+m[2].replace(/^\d+/,x=>String(Number(x)+1)).replace("☑","☐")+" ":"";
        return replace(a+2,a+2,"\n"+next);
      }
      const line=s.slice(left,a),m=line.match(list);
      if(a!==area.selectionEnd)return;
      const detail=/^( *\t)(.*)$/.exec(line);
      if(!m&&detail){
        e.preventDefault();
        if(!detail[2].trim())return replace(left,a,"");
        return replace(a,a,"\n"+detail[1]);
      }
      if(!m)return;
      e.preventDefault();
      if(!line.slice(m[0].length).trim()&&(!s[a]||s[a]==="\n"))return replace(left,a,"");
      const item=m[2].replace(/^\d+/,v=>String(Number(v)+1)).replace("☑","☐").replace("-","•");
      replace(a,a,"\n"+m[1]+item+(m[0].endsWith("、")?"":" "));
    }
    function removeNumber(e){
      const a=area.selectionStart,s=area.value;
      if(a!==area.selectionEnd||e.isComposing||!e.cancelable)return;
      const left=s.slice(0,a).lastIndexOf("\n")+1;
      const before=s.slice(left,a);
      const number=/^( *)\d+[.．、] ?$/.exec(before);
      if(!number&&!/^ *\t$/.test(before))return;
      e.preventDefault();
      replace(left,a,number?number[1]+"\t":"");
    }
    area.addEventListener("keydown",e=>{
      if(e.isComposing||e.keyCode===229||e.altKey)return;
      if(e.key==="Backspace"||e.key==="Delete"&&area.selectionStart===area.value.length)removeNumber(e);
      if(e.ctrlKey||e.metaKey){
        if(e.key.toLowerCase()==="b"){e.preventDefault();action("B")}
        return;
      }
      if(e.key==="Enter"&&!e.shiftKey)enter(e);
      if(e.key==="Tab"&&(area.selectionStart!==area.selectionEnd||list.test(area.value.slice(0,area.selectionStart).split("\n").pop()))){
        e.preventDefault();action(e.shiftKey?"←":"→");
      }
    });
    area.addEventListener("beforeinput",e=>{
      if(e.isComposing||!e.cancelable)return;
      if(e.inputType==="deleteContentBackward")return removeNumber(e);
      if((e.inputType==="insertLineBreak"||e.inputType==="insertParagraph")&&narrow.matches)enter(e);
      const a=area.selectionStart;
      if(e.inputType==="insertText"&&e.data===" "&&a===area.selectionEnd&&/(?:^|\n)[ \t]*-$/.test(area.value.slice(0,a))){
        e.preventDefault();replace(a-1,a,"• ");
      }
    });
    area.addEventListener("beforeinput",area.handleInput);
  }
  formatting(memo,$("editor"));
  // The browser can report online before network requests recover. Recheck
  // the outbox after startup without waiting a full minute or racing a write.
  load().then(syncQueue).finally(()=>{
    for(const delay of [900,3000,7000])setTimeout(async()=>{
      if(document.hidden||activeCard||syncing||busy||loading||!navigator.onLine)return;
      if(!ready)await load();
      if(!$("queue").hidden)await syncQueue();
    },delay);
  });
})();
