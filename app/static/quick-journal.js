(() => {
  "use strict";
  const root = document.getElementById("journal"),
    $ = (id) => root.querySelector("#" + id),
    memo = $("memo"),
    labels = $("labels"),
    feed = $("feed"),
    unique = (a) => [...new Set(a)],
    paths = (t) => t.split("/").map((_, i, a) => a.slice(0, i + 1).join("/")),
    inline = (s) =>
      unique(
        Array.from(
          s.matchAll(/(?:^|\s)#([\p{L}\p{N}_.-]+(?:\/[\p{L}\p{N}_.-]+)*)/gu),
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
        if (before) $("count").textContent = "读取中 · " + items.length;
      } while (before);
      notes = items;
      selected.clear();
      $("batch").textContent = "批量加标签";
      ready = true;
      refresh();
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
  $("tag-directory").open = !narrow.matches;
  narrow.addEventListener("change",()=>{ $("tag-directory").open = !narrow.matches; });
  function options(host,label) {
    const more=btn(host,"⋯",()=>{
      if(ops.matches(":popover-open"))return ops.hidePopover();
      ops.showPopover();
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
      row.style.paddingLeft = Math.min(depth,6)*16+"px";
      row.classList.toggle("ancestor",current.startsWith(t+"/"));
      const branch = box===tree && children.has(t);
      if (branch) {
        const toggle=btn(row,"",()=>{
          if (expanded.has(t)) expanded.delete(t); else expanded.add(t);
          directory();
        },"branch");
        toggle.setAttribute("aria-expanded",String(expanded.has(t)));
        toggle.setAttribute("aria-label","展开或折叠 "+t);
      } else el(row,"span","#","branch");
      const label = box===tree?t.split("/").pop():t;
      const choose=btn(row,label,()=>{
        $("tag").value=current===t?"":t;
        mode="all";limit=20;
        if (branch) expanded.add(t);
        for(const parent of paths(t).slice(0,-1)) expanded.add(parent);
        render();
        if(innerWidth<=820) $("tag-directory").open=false;
        if(root.getBoundingClientRect().top<0) root.scrollIntoView({block:"start"});
      },"tagname");
      choose.title=t; choose.setAttribute("aria-pressed",String(current===t));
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
      $("query").focus();
      $("query").select();
    }
    if(e.key==="Escape" && !$("filter-panel").hidden && e.target.closest(".journal-tools")){
      toggleFilters(false);
      $("filter-toggle").focus();
    }
  });
  function updateBatch(){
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
  function body(parent, text) {
    let b = el(parent, "div", "", "body short"),
      q = words().map((s) => s.replace(/[.*+?^$()|[\]\\]/g, "\\$&")),
      re = q.length ? new RegExp("(" + q.join("|") + ")", "ig") : null;
    function mark(p, s) {
      if (!re) return p.append(s);
      s.split(re).forEach((v, i) => (i % 2 ? el(p, "mark", v) : p.append(v)));
    }
    for (let s of text.split(/(https?:\/\/[^\s<>"，。]+)/gi)) {
      if (/^https?:\/\//i.test(s)) {
        let a = el(b, "a");
        a.href = s;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        mark(a, s);
      } else mark(b, s);
    }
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
  function card(p, n, nested = false) {
    let a = el(p, "article"),
      h = el(a, "div", "", "row");
    a.dataset.note=String(n.id);
    a.ondblclick = (event) => {
      if(event.target.closest("article")!==a || event.target.closest("button,a,img,input,textarea,select,label")) return;
      const body=event.target.closest(".body");
      let offset=0;
      if(body){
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
      }
      window.getSelection()?.removeAllRanges();
      edit(n,a,offset);
    };
    if (!nested) {
      let check = el(h, "input");
      check.type = "checkbox";
      check.checked = selected.has(n.id);
      check.setAttribute("aria-label", "选择记录");
      check.onchange = () => {
        check.checked ? selected.add(n.id) : selected.delete(n.id);
        updateBatch();
      };
    }
    const time=el(h,"time",n.created.slice(0,16),"grow");
    time.title=n.created+(n.changed?" · 编辑于 "+n.changed:"");
    const ops=options(h,"笔记操作");
    body(a, n.text);
    if (n.photo) {
      let img = el(a, "img");
      img.alt = "加载图片";
      img.onclick = () => img.classList.toggle("large");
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
          $("query").scrollIntoView({block:"center"});
        },
        "chip",
      );

    btn(ops, "编辑", () => edit(n,a));
    btn(ops,n.star?"取消收藏":"收藏",()=>classify([{...meta(n),star:!n.star}]));
    btn(ops, "复制", async () => {
      try {
        await navigator.clipboard.writeText(n.text);
        notify("正文已复制");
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
  function edit(n,a,offset=0) {
    if (busy || loading || photoBusy || activeCard) return;
    activeCard=a;
    const form=$("editor").cloneNode(true), fields={};
    for(const elem of [form,...form.querySelectorAll("[id]")]){
      fields[elem.id]=elem;
      elem.id="edit-"+elem.id;
    }
    const {memo:area,labels:input,cancel,save,attach,file,detach,preview}=fields;

    fields.suggest.replaceChildren();

    let photo=null;
    area.value=n.text;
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
    const saved=document.createDocumentFragment();
    while(a.firstChild)saved.append(a.firstChild);
    a.append(form);
    a.classList.add("editing");
    const locked=[];
    for(let node=a;node!==root;node=node.parentElement)
      for(const peer of node.parentElement.children)
        if(peer!==node && !peer.inert && peer!==$("msg")){
          locked.push(peer);peer.inert=true;
        }
    area.oninput=()=>fit(area); fit(area);
    observeWidth(area);
    if(area.getBoundingClientRect().bottom<80 || area.getBoundingClientRect().top>innerHeight-60) area.scrollIntoView({block:"center"});
    area.focus({preventScroll:true});
    area.setSelectionRange(offset,offset);
    function warn(e){e.preventDefault();e.returnValue=""}
    window.addEventListener("beforeunload",warn);
    function close(){
      window.removeEventListener("beforeunload",warn);
      for(const peer of locked)peer.inert=false;
      fitObserver.unobserve(area);
      activeCard=null;
      a.classList.remove("editing");
      a.replaceChildren(saved);
    }
    cancel.onclick=()=>{if(!busy&&!photoBusy)close()};
    save.onclick=()=>mutate(async()=>{
      if(!area.value.trim())return notify("请先输入正文");
      const original=inline(n.text), now=inline(area.value);
      const updated=unique([...split(input.value).filter(t=>!original.includes(t)||now.includes(t)),
        ...now.filter(t=>!original.includes(t))]);
      form.inert=true;
      try{
        await api("write",{...meta(n),text:area.value,tags:updated,photo});
        const top=a.getBoundingClientRect().top;
        close();
        await load();
        const card=feed.querySelector('[data-note="'+n.id+'"]');
        if(card) window.scrollBy(0,card.getBoundingClientRect().top-top);
        notify("已保存");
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
    let box = $("suggest");
    box.replaceChildren();
    let m = memo.value
      .slice(0, memo.selectionStart)
      .match(/(?:^|\s)#([^\s#]*)$/);
    if (m)
      for (let t of tags
        .filter((x) => x.toLowerCase().includes(m[1].toLowerCase()))
        .slice(0, 7))
        btn(
          box,
          "#" + t,
          () => {
            let i = memo.selectionStart;
            memo.setRangeText(t + " ", i - m[1].length, i, "end");
            memo.focus();
            changed();
          },
          "chip",
        );
  }
  memo.oninput = labels.oninput = changed;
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
        await api("write", payload);
        clearEditor();
        reset();
        notify("已保存");
        await load();
      } finally {
        $("editor").inert = false;
        memo.focus();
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
    if (e.key === "Escape") memo.blur();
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
  if (innerWidth > 760) memo.focus({preventScroll:true});
  load();
})();
