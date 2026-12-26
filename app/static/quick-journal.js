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
    today = () => new Date(Date.now() + 28800000).toISOString().slice(0, 10),
    uid = () => crypto.randomUUID().replaceAll("-", "");
  let notes = [],
    mode = "all",
    editing = null,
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
    tags = [...counts.keys()].sort((a, b) => a.localeCompare(b, "zh"));
    for (let id of ["tag", "exclude"]) {
      let box = $(id),
        v = box.value;
      box.replaceChildren(
        new Option(id === "tag" ? "全部标签" : "排除标签", ""),
      );
      if (id === "tag") box.add(new Option("无标签", "*"));
      for (let t of tags) box.add(new Option(t + " · " + counts.get(t), t));
      box.value = v;
      if (box.selectedIndex < 0) box.selectedIndex = 0;
    }
    render();
  }
  function hash(s) {
    let v = 0;
    for (let c of s) v = (Math.imul(31, v) + c.charCodeAt(0)) | 0;
    return v >>> 0;
  }
  const words = () =>
    $("query").value.toLowerCase().split(/\s+/).filter(Boolean);
  function render() {
    const q = words(),
      tag = $("tag").value,
      ex = $("exclude").value,
      kind = $("kind").value,
      date = today(),
      days = +$("days").value;
    for (let id of ["all", "stars", "daily"])
      $(id).classList.toggle("on", mode === id);
    $("review").hidden = mode !== "daily";
    let list = notes.filter((n) => {
      let d = n.created.slice(0, 10),
        link = /https?:\/\/\S+/i.test(n.text);
      if (
        (mode === "stars" && !n.star) ||
        (mode === "daily" &&
          (d >= date ||
            (days && Date.parse(date) - Date.parse(d) > days * 86400000)))
      )
        return false;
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
    if (mode === "daily") {
      let rank = (n) => {
        let x = hash(n.id + "-" + date);
        x = Math.imul(x ^ (x >>> 16), 0x45d9f3b);
        return Math.imul(x ^ (x >>> 16), 0x45d9f3b) >>> 0;
      };
      list = list
        .sort((a, b) => rank(a) - rank(b))
        .slice(0, +$("amount").value);
    }
    $("count").textContent = list.length
      ? "共 " +
        list.length +
        " 条" +
        (selected.size ? " · 已选 " + selected.size + " 条" : "")
      : mode === "daily"
        ? "当前范围没有往日记录"
        : "暂无匹配记录";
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
    if (!nested) {
      let check = el(h, "input");
      check.type = "checkbox";
      check.checked = selected.has(n.id);
      check.setAttribute("aria-label", "选择记录");
      check.onchange = () => {
        check.checked ? selected.add(n.id) : selected.delete(n.id);
        $("batch").textContent = "批量加标签 (" + selected.size + ")";
      };
    }
    el(
      h,
      "time",
      n.created + (n.changed ? " · 编辑于 " + n.changed : ""),
      "grow",
    );
    btn(h, n.star ? "★ 已收藏" : "☆ 收藏", () =>
      classify([{ ...meta(n), star: !n.star }]),
    );
    body(a, n.text);
    if (n.photo) {
      let img = el(a, "img");
      img.alt = "加载图片";
      img.onclick = () => img.classList.toggle("large");
      img.dataset.id = n.id;
      photoObserver.observe(img);
    }
    let chips = el(a, "div", "", "row");
    for (let t of n.tags)
      btn(
        chips,
        "#" + t,
        () => {
          $("tag").value = t;
          mode = "all";
          render();
          $("query").scrollIntoView();
        },
        "chip",
      );
    let ops = el(a, "div", "", "row ops");
    btn(ops, "编辑", () => edit(n));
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
          if (editing?.id === n.id) clearEditor();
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
  function classify(changes) {
    if (!ready) return notify("请先重新读取");
    if (!changes.length) return notify("请先选择记录");
    mutate(async () => {
      await api("classify", { changes });
      await load();
    });
  }
  $("rename").onclick = () => {
    let t = $("tag").value;
    if (!t || t === "*") return notify("请先选择标签");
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
        })),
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
    if (editing) return;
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
    $("detach").hidden = !src && !(image === null && editing?.photo);
  }
  function clearEditor() {
    editing = null;
    image = null;
    memo.value = labels.value = pending = "";
    $("status").textContent = "新记录";
    $("cancel").hidden = true;
    $("suggest").replaceChildren();
    showImage();
    draft();
  }
  function edit(n) {
    if (busy || photoBusy) return;
    if (
      (editing || memo.value || labels.value || image) &&
      !confirm("放弃当前输入并编辑这条记录？")
    )
      return;
    clearEditor();
    editing = n;
    memo.value = n.text;
    labels.value = n.tags.join(" ");
    $("status").textContent = "编辑记录 · 可直接修改标签，原文保留";
    $("cancel").hidden = false;
    showImage();
    memo.focus();
    root.scrollIntoView();
  }
  $("cancel").onclick = () => {
    if (!busy && !photoBusy) clearEditor();
  };
  function changed() {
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
  async function picture(file) {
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
      let old = editing ? inline(editing.text) : [],
        t = unique([
          ...split(labels.value),
          ...inline(memo.value).filter((x) => !old.includes(x)),
        ]);
      pending ||= uid();
      draft();
      let payload = {
        ...(editing ? meta(editing) : { id: 0, star: false }),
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
    if (e.isComposing) return;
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
    for (let id of ["tag", "query", "from", "until", "exclude", "kind"])
      $(id).value = "";
    selected.clear();
    mode = "all";
    limit = 20;
    render();
  }
  $("reset").onclick = reset;
  $("retry").onclick = load;
  for (let id of ["all", "daily", "stars"])
    $(id).onclick = () => {
      mode = id;
      limit = 20;
      render();
    };
  for (let id of [
    "query",
    "tag",
    "exclude",
    "from",
    "until",
    "kind",
    "amount",
    "days",
  ])
    $(id).oninput = () => {
      limit = 20;
      render();
    };
  $("more").onclick = () => {
    limit += 20;
    render();
  };
  new IntersectionObserver((es) => {
    if (es[0].isIntersecting && !$("more").hidden) $("more").click();
  }).observe($("more"));
  try {
    let d = JSON.parse(sessionStorage.getItem(draftKey));
    if (d) {
      [memo.value, labels.value, image, pending] = d;
      showImage();
    }
  } catch {}
  if (innerWidth > 760) memo.focus();
  load();
})();
