/* TimeEcho 静态演示桥接
 * 复用原站 app.js / style.css / index.html，不改一行业务代码：
 *   1. 把 /data、/thumb、/photos、/maps、/vendor、/i18n 等根路径重写到当前目录（兼容 GitHub Pages 子路径与 file://）
 *   2. 拦截 /api/*，返回静态空数据，使纯静态环境下不报错、不卡 loading
 *   3. 补上 innerHTML 生成的 img src 重写、非 Range 服务器/404 时的 data 内联兜底
 */
(function () {
  "use strict";
  // 静态演示默认显示中文界面；用户手动切过语言则尊重其选择。
  try {
    if (!localStorage.getItem("pa_lang")) localStorage.setItem("pa_lang", "zh");
  } catch (_) {}

  // 无后端时没有真实磁盘占用：隐藏磁盘占用条，并把在线状态标为离线/静态演示。
  var st = document.createElement("style");
  st.textContent = ".te-static-demo #storage{display:none!important}";
  (document.head || document.documentElement).appendChild(st);
  document.documentElement.classList.add("te-static-demo");
  function markStaticDemo() {
    var ver = document.querySelector("#serverStatus .status-ver");
    if (ver) ver.textContent = "静态效果展示";
    var stEl = document.getElementById("serverStatus");
    if (stEl) {
      stEl.classList.add("offline");
      stEl.title = "静态效果展示：无后端，仅演示界面效果";
    }
    if (document.getElementById("teStaticBadge")) return;
    var badge = document.createElement("span");
    badge.id = "teStaticBadge";
    badge.title = "静态效果展示 · 无后端，数据为静态示例";
    badge.style.cssText = "flex:0 0 auto;display:inline-flex;align-items:center;gap:6px;" +
      "padding:5px 11px;border-radius:999px;border:1px solid rgba(245,176,65,.5);" +
      "background:var(--panel);color:var(--fg);font-size:11px;font-weight:600;" +
      "letter-spacing:.3px;white-space:nowrap;user-select:none";
    var dot = document.createElement("span");
    dot.style.cssText = "width:6px;height:6px;border-radius:50%;background:#f5b041;" +
      "box-shadow:0 0 6px rgba(245,176,65,.6)";
    badge.appendChild(dot);
    badge.appendChild(document.createTextNode("静态效果展示"));
    var bar = document.querySelector(".topbar");
    if (bar) bar.insertBefore(badge, bar.firstChild);
    if (location.protocol === "file:") {
      var mw = document.getElementById("mapWrap");
      if (mw && !document.getElementById("teMapNote")) {
        var note = document.createElement("div");
        note.id = "teMapNote";
        note.textContent = "双击打开（file://）时浏览器禁止地图底图加载，请用 HTTP 或 GitHub Pages 查看地图";
        note.style.cssText = "position:absolute;top:16px;left:50%;transform:translateX(-50%);z-index:5;" +
          "padding:8px 14px;border-radius:8px;background:var(--panel);border:1px solid rgba(245,176,65,.5);" +
          "color:var(--fg);font-size:12px;white-space:nowrap";
        mw.appendChild(note);
      }
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", markStaticDemo);
  else markStaticDemo();

  // 用 refresh.py 生成的 jpg 瓦片，不走 pmtiles（需要 HTTP Range，很多静态服务器/预览器不支持）
  window.pmtiles = undefined;

  var script = document.currentScript;
  var BASE = script ? new URL(".", script.src).pathname : "./";
  if (BASE.charAt(BASE.length - 1) !== "/") BASE += "/";
  var MAP_TILES = new URL(BASE + "maps/", location.href).href + "{z}/{x}/{y}.jpg";

  // MapLibre 在 Web Worker 里请求瓦片，主线程 fetch 钩子够不到；
  // 构造 Map 前把 style 里的绝对瓦片地址改成当前目录下的静态 jpg。
  if (window.maplibregl && window.maplibregl.Map) {
    var OrigMap = window.maplibregl.Map;
    function StaticMap(options) {
      if (options) options.maxZoom = Math.min(options.maxZoom || 5, 5);
      if (options && options.style && options.style.sources) {
        var sources = options.style.sources;
        Object.keys(sources).forEach(function (k) {
          var s = sources[k];
          if (s && Array.isArray(s.tiles)) {
            s.tiles = s.tiles.map(function (tpl) {
              return (tpl.indexOf("/maps/") === 0 || tpl.indexOf("pmtiles:///map.pmtiles/") === 0)
                ? MAP_TILES : tpl;
            });
            s.maxzoom = Math.min(s.maxzoom == null ? 5 : s.maxzoom, 5);
          }
        });
      }
      return new OrigMap(options);
    }
    StaticMap.prototype = OrigMap.prototype;
    window.maplibregl.Map = StaticMap;
  }

  var RE_LOCAL = /^\/(data|thumb|photos|maps|vendor|i18n)\//;
  function localUrl(u) {
    if (typeof u !== "string") return u;
    if (RE_LOCAL.test(u)) return BASE + u.replace(/^\//, "");
    return u;
  }

  var API = {
    "/api/albums": { ok: true, albums: [], moves: {}, albumRoot: "albums" },
    "/api/storage": { ok: false },
    "/api/admin/session": { ok: true, authed: false, enabled: false },
    "/api/favorites": { ok: true, rels: [] },
    "/api/tags": { ok: true, tags: [] },
    "/api/tags/list": { ok: true, rels: [] },
    "/api/admin/trash-list": { ok: true, items: [] },
    "/api/info": { ok: false },
    "/api/tools/capabilities": { ok: false },
    "/api/tools/transcode-config": { ok: false },
    "/api/tools/runtime-status": { ok: false },
    "/api/tools/deps-status": { ok: false },
    "/api/tools/model-status": { ok: false },
    "/api/tools/status": { ok: false, running: false },
    "/api/tools/classify-status": { ok: false, running: false },
    "/api/tools/transcode-status": { ok: false, running: false }
  };
  function stub(url) {
    var path = url.split("?")[0];
    return API[path] || { ok: false, error: "Static demo mode" };
  }

  var IS_FILE = location.protocol === "file:";
  function inlineData(url) {
    var key = url.split("?")[0];
    var d = window.TE_STATIC_DATA || {};
    if (!(key in d)) return null;
    var v = d[key];
    if (typeof v === "string" && v.indexOf("@B64@") === 0) {
      var bin = atob(v.slice(5));
      var bytes = new Uint8Array(bin.length);
      for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      return new Response(bytes, { status: 200 });
    }
    return new Response(v, {
      status: 200,
      headers: { "Content-Type": "application/json; charset=utf-8" }
    });
  }

  // z6 瓦片用 z5 父瓦片放大兜底（refresh.py 只导出 z1–z5，控制静态演示体积）
  function parentTileUrl(u) {
    var m = /^\/maps\/(\d+)\/(\d+)\/(\d+)(\.jpg(?:\?.*)?)$/.exec(u.split("#")[0]);
    if (!m || Number(m[1]) <= 5) return null;
    var z = Number(m[1]), x = Number(m[2]), y = Number(m[3]), d = z - 5;
    return BASE + "maps/5/" + (x >> d) + "/" + (y >> d) + m[4];
  }

  var origFetch = window.fetch;
  window.fetch = function (input, init) {
    var u = typeof input === "string" ? input : (input && input.url) || String(input);
    if (u.indexOf("/api/") === 0) {
      var path = u.split("?")[0];
      // 静态演示没有真实磁盘，返回 503 让 app.js 显示离线状态、不画磁盘占用条
      return Promise.resolve(new Response(JSON.stringify(stub(u)), {
        status: path === "/api/storage" ? 503 : 200,
        headers: { "Content-Type": "application/json; charset=utf-8" }
      }));
    }
    if (IS_FILE) {
      if (u.indexOf("i18n/zh.json") !== -1) {
        var zh = (window.TE_STATIC_DATA || {})["/i18n/zh.json"];
        if (zh) return Promise.resolve(new Response(zh, {
          status: 200,
          headers: { "Content-Type": "application/json; charset=utf-8" }
        }));
      }
      if (u.indexOf("/data/") === 0) {
        var inl = inlineData(u);
        if (inl) return Promise.resolve(inl);
      }
    }
    var mapped = localUrl(u);
    if (mapped === u) {
      var par = u.charAt(0) === "/" ? parentTileUrl(u) : null;
      if (par) mapped = par;
    }
    var p = origFetch.call(window, mapped === u ? input : mapped, init);
    // 某些预览服务器屏蔽 .bin/.pmtiles 等扩展名；用内联副本兜底
    if (u.indexOf("/data/") === 0) {
      return p.then(function (r) {
        if (r.ok) return r;
        var f = inlineData(u);
        return f || r;
      }, function () { return inlineData(u); });
    }
    return p;
  };

  // app.js 用 img.src / video.src / a.href 直接赋绝对路径，这里同步重写
  function patchProp(proto, prop) {
    var d = Object.getOwnPropertyDescriptor(proto, prop);
    if (!d || !d.set) return;
    Object.defineProperty(proto, prop, {
      get: d.get,
      set: function (v) { d.set.call(this, localUrl(v)); },
      configurable: true,
      enumerable: d.enumerable
    });
  }
  patchProp(HTMLImageElement.prototype, "src");
  patchProp(HTMLVideoElement.prototype, "src");
  patchProp(HTMLAnchorElement.prototype, "href");

  var origSetAttr = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (name, value) {
    if ((name === "src" || name === "href" || name === "poster") && typeof value === "string") {
      value = localUrl(value);
    }
    return origSetAttr.call(this, name, value);
  };

  // innerHTML 由浏览器 HTML 解析器直接写属性，绕过上面的 setter/setAttribute；
  // 用 MutationObserver 兜底重写地区封面、目录封面等动态生成的图片路径。
  function rewriteEl(el) {
    if (!el || el.nodeType !== 1) return;
    var list = [el];
    if (el.querySelectorAll) {
      list = list.concat(Array.prototype.slice.call(el.querySelectorAll("[src],[href],[poster]")));
    }
    for (var i = 0; i < list.length; i++) {
      var node = list[i];
      for (var j = 0; j < 3; j++) {
        var attr = ["src", "href", "poster"][j];
        var v = node.getAttribute && node.getAttribute(attr);
        if (v && v.charAt(0) === "/") {
          var nv = localUrl(v);
          if (nv !== v) node.setAttribute(attr, nv);
        }
      }
    }
  }
  if (typeof MutationObserver !== "undefined") {
    new MutationObserver(function (records) {
      for (var i = 0; i < records.length; i++) {
        var r = records[i];
        if (r.type === "attributes") {
          var v = r.target.getAttribute(r.attributeName);
          if (v && v.charAt(0) === "/") {
            var nv = localUrl(v);
            if (nv !== v) r.target.setAttribute(r.attributeName, nv);
          }
        } else if (r.addedNodes) {
          for (var j = 0; j < r.addedNodes.length; j++) rewriteEl(r.addedNodes[j]);
        }
      }
    }).observe(document.documentElement, {
      subtree: true, childList: true, attributes: true,
      attributeFilter: ["src", "href", "poster"]
    });
  }
})();
