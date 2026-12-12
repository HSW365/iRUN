/*! iRun Ad Maker drawing kit: static ads (5 layouts x 3 sizes) and carousel slides on canvas. Used by admaker.html. */
(function () {
  var LOGO = "assets/brand/hsw365media-logo.jpg";
  var cache = {}, opts = { src: function (u) { return u; } };
  function loadImg(u) {
    if (cache[u]) return cache[u];
    cache[u] = new Promise(function (res) { var im = new Image(); im.crossOrigin = "anonymous"; im.onload = function () { res(im); }; im.onerror = function () { res(null); }; im.src = u === LOGO ? LOGO : opts.src(u); });
    return cache[u];
  }
  function fontsReady() { return Promise.all(["900 40px 'Barlow Condensed'", "800 40px Inter", "600 20px Inter", "700 20px 'Space Mono'"].map(function (f) { return document.fonts.load(f); })); }
  function hex(h, a) { h = (h || "#22d3ee").replace("#", ""); var n = parseInt(h, 16); return "rgba(" + (n >> 16 & 255) + "," + (n >> 8 & 255) + "," + (n & 255) + "," + (a == null ? 1 : a) + ")"; }
  function lum(h) { h = (h || "#22d3ee").replace("#", ""); var n = parseInt(h, 16); return (0.299 * (n >> 16 & 255) + 0.587 * (n >> 8 & 255) + 0.114 * (n & 255)) / 255; }
  function cover(c, im, x, y, w, h, fy) {
    if (!im) { var g = c.createLinearGradient(x, y, x + w, y + h); g.addColorStop(0, "#1a1a26"); g.addColorStop(1, "#08080d"); c.fillStyle = g; c.fillRect(x, y, w, h); return; }
    var s = Math.max(w / im.width, h / im.height), iw = im.width * s, ih = im.height * s;
    c.save(); c.beginPath(); c.rect(x, y, w, h); c.clip(); c.drawImage(im, x + (w - iw) / 2, y + (h - ih) * (fy == null ? 0.45 : fy), iw, ih); c.restore();
  }
  function contain(c, im, x, y, w, h, r, shadow) {
    if (!im) return;
    var s = Math.min(w / im.width, h / im.height), iw = im.width * s, ih = im.height * s, ix = x + (w - iw) / 2, iy = y + (h - ih) / 2;
    c.save(); if (shadow) { c.shadowColor = "rgba(0,0,0,.55)"; c.shadowBlur = 60; c.shadowOffsetY = 24; }
    rr(c, ix, iy, iw, ih, r || 0); c.fillStyle = "#000"; c.fill(); c.restore();
    c.save(); rr(c, ix, iy, iw, ih, r || 0); c.clip(); c.drawImage(im, ix, iy, iw, ih); c.restore();
    return { x: ix, y: iy, w: iw, h: ih };
  }
  function rr(c, x, y, w, h, r) { c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r); c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath(); }
  function lines(c, text, maxw) {
    var out = [], cur = ""; String(text || "").split(/\s+/).forEach(function (w) { var t = cur ? cur + " " + w : w; if (c.measureText(t).width <= maxw || !cur) cur = t; else { out.push(cur); cur = w; } }); if (cur) out.push(cur); return out;
  }
  function fit(c, text, maxw, maxh, big, weight, fam, lh, maxLines) {
    var px = big, ls;
    for (; px > 24; px -= 4) { c.font = weight + " " + px + "px " + fam; ls = lines(c, text, maxw); if (ls.length <= (maxLines || 4) && ls.length * px * lh <= maxh) break; }
    return { px: px, lines: ls };
  }
  function draw(c, f, x, y, align, color, lh) { c.textAlign = align || "left"; c.fillStyle = color || "#fff"; f.lines.forEach(function (l, i) { c.fillText(l, x, y + f.px * (i + 1) * (lh || 1) - f.px * 0.18); }); return y + f.lines.length * f.px * (lh || 1); }
  function pill(c, text, x, y, bg, fg, px, align) {
    c.font = "800 " + px + "px Inter"; var w = c.measureText(text).width + px * 1.7, h = px * 2.1; if (align === "center") x -= w / 2; if (align === "right") x -= w;
    rr(c, x, y, w, h, h / 2); c.fillStyle = bg; c.fill(); c.fillStyle = fg; c.textAlign = "left"; c.fillText(text, x + px * 0.85, y + px * 1.43); return { w: w, h: h };
  }
  function qr(c, url, x, y, s) {
    if (!url || !window.QRious) return; var q = new QRious({ value: url, size: s * 2, level: "H", background: "#ffffff", foreground: "#0a0a0f" });
    rr(c, x - s * 0.08, y - s * 0.08, s * 1.16, s * 1.16, s * 0.1); c.fillStyle = "#fff"; c.fill(); c.drawImage(q.canvas, x, y, s, s);
  }
  function logo(c, lg, x, y, h) { if (!lg) return; var w = h * lg.width / lg.height; c.save(); rr(c, x, y, w, h, h * 0.16); c.clip(); c.drawImage(lg, x, y, w, h); c.restore(); }
  function dims(size) { return size === "4:5" ? [1080, 1350] : size === "9:16" ? [1080, 1920] : [1080, 1080]; }

  // ---------- static ads ----------
  var LAYOUTS = {
    hero: function (c, W, H, d, im, lg) {
      cover(c, im, 0, 0, W, H);
      var g = c.createLinearGradient(0, H * 0.32, 0, H); g.addColorStop(0, "rgba(6,6,10,0)"); g.addColorStop(0.55, "rgba(6,6,10,.82)"); g.addColorStop(1, "rgba(6,6,10,.97)"); c.fillStyle = g; c.fillRect(0, 0, W, H);
      if (d.badge) pill(c, d.badge.toUpperCase(), 60, 60, d.acc, d.ink, 26);
      logo(c, lg, W - 60 - 110, 52, 94);
      var ty = H * (H > 1500 ? 0.56 : 0.47);
      var f = fit(c, d.headline.toUpperCase(), W - 120, H * 0.26, 150, "900", "'Barlow Condensed'", 0.92, 3);
      var y = draw(c, f, 60, ty, "left", "#fff", 0.92);
      c.font = "500 34px Inter"; var s = { px: 34, lines: lines(c, d.sub, W - 380).slice(0, 3) }; c.font = "500 34px Inter"; y = draw(c, s, 60, y + 18, "left", "rgba(255,255,255,.86)", 1.32);
      pill(c, d.cta.toUpperCase(), 60, Math.min(y + 34, H - 150), d.acc, d.ink, 32);
      qr(c, d.link, W - 60 - 180, H - 60 - 180, 180);
    },
    split: function (c, W, H, d, im, lg) {
      var ph = Math.round(H * 0.56); cover(c, im, 0, 0, W, ph);
      c.fillStyle = "#0b0b11"; c.fillRect(0, ph, W, H - ph); c.fillStyle = d.acc; c.fillRect(0, ph, W, 10);
      logo(c, lg, 52, 48, 90);
      var f = fit(c, d.headline.toUpperCase(), W - 120, (H - ph) * 0.34, 120, "900", "'Barlow Condensed'", 0.94, 2);
      var y = draw(c, f, 60, ph + 50, "left", "#fff", 0.94) + 26;
      c.font = "600 34px Inter";
      d.bullets.slice(0, 3).forEach(function (b) { c.fillStyle = d.acc; c.beginPath(); c.arc(78, y + 22, 16, 0, 7); c.fill(); c.strokeStyle = d.ink; c.lineWidth = 5; c.beginPath(); c.moveTo(70, y + 22); c.lineTo(76, y + 29); c.lineTo(87, y + 15); c.stroke(); c.fillStyle = "#e9e9f2"; c.textAlign = "left"; c.fillText(b, 112, y + 34); y += 58; });
      pill(c, d.cta.toUpperCase(), 60, Math.min(y + 24, H - 120), d.acc, d.ink, 30);
      qr(c, d.link, W - 60 - 150, H - 60 - 150, 150);
    },
    problem: function (c, W, H, d, im, lg) {
      c.fillStyle = "#08080d"; c.fillRect(0, 0, W, H);
      var g = c.createRadialGradient(W * 0.5, H * 0.65, 50, W * 0.5, H * 0.65, W * 0.9); g.addColorStop(0, hex(d.accHex, 0.28)); g.addColorStop(1, "rgba(0,0,0,0)"); c.fillStyle = g; c.fillRect(0, 0, W, H);
      logo(c, lg, W / 2 - 52, 50, 88);
      var f = fit(c, d.headline, W - 140, H * 0.22, 120, "900", "'Barlow Condensed'", 0.95, 3);
      var y = draw(c, f, W / 2, 170, "center", "#fff", 0.95);
      c.fillStyle = d.acc; c.fillRect(W / 2 - 70, y + 16, 140, 8);
      var top = y + 60, bottom = H - 250;
      contain(c, im, 90, top, W - 180, bottom - top, 28, true);
      c.font = "500 30px Inter"; c.fillStyle = "rgba(255,255,255,.85)"; c.textAlign = "center"; lines(c, d.sub, W - 160).slice(0, 2).forEach(function (l, i, a) { c.fillText(l, W / 2, H - 140 - (a.length - 1 - i) * 40); });
      pill(c, d.cta.toUpperCase(), W / 2, H - 112, d.acc, d.ink, 30, "center");
    },
    stack: function (c, W, H, d, im, lg) {
      c.save(); c.filter = "blur(36px) brightness(.38)"; cover(c, im, -80, -80, W + 160, H + 160); c.restore();
      c.fillStyle = "rgba(8,8,12,.35)"; c.fillRect(0, 0, W, H);
      logo(c, lg, 52, 48, 86);
      var f = fit(c, d.headline.toUpperCase(), W - 140, H * 0.16, 110, "900", "'Barlow Condensed'", 0.94, 2);
      var y = draw(c, f, W / 2, 150, "center", "#fff", 0.94);
      var bh = Math.max(H * 0.34, H - y - 40 - 300); var box = contain(c, im, 90, y + 40, W - 180, bh, 30, true) || { y: y + 40, h: bh };
      var py = box.y + box.h + 44, x = 60;
      c.font = "700 28px Inter";
      var ws = d.bullets.slice(0, 3).map(function (b) { return c.measureText(b).width + 52; }), tot = ws.reduce(function (a, b) { return a + b; }, 0) + 20 * (ws.length - 1);
      if (tot <= W - 120) { x = (W - tot) / 2; d.bullets.slice(0, 3).forEach(function (b, i) { pill(c, b, x, py, "rgba(255,255,255,.12)", "#fff", 28); x += ws[i] + 20; }); py += 90; }
      else { d.bullets.slice(0, 3).forEach(function (b) { pill(c, b, W / 2, py, "rgba(255,255,255,.12)", "#fff", 28, "center"); py += 78; }); py += 12; }
      pill(c, d.cta.toUpperCase(), W / 2, Math.min(py, H - 110), d.acc, d.ink, 32, "center");
    },
    offer: function (c, W, H, d, im, lg) {
      var g = c.createLinearGradient(0, 0, W, H); g.addColorStop(0, hex(d.accHex, 1)); g.addColorStop(1, "#0a0a0f"); c.fillStyle = g; c.fillRect(0, 0, W, H);
      c.fillStyle = "rgba(0,0,0,.25)"; c.fillRect(0, 0, W, H);
      logo(c, lg, W - 60 - 104, 50, 88);
      if (d.badge) pill(c, d.badge.toUpperCase(), 60, 60, "#0a0a0f", "#fff", 26);
      var big = d.offer || d.headline;
      var f = fit(c, big.toUpperCase(), W - 120, H * 0.24, 190, "900", "'Barlow Condensed'", 0.9, 2);
      var y = draw(c, f, 60, 150, "left", "#fff", 0.9);
      c.font = "600 34px Inter"; var s = { px: 34, lines: lines(c, d.offer ? d.headline : d.sub, W - 140).slice(0, 2) }; y = draw(c, s, 60, y + 14, "left", "rgba(255,255,255,.9)", 1.3);
      contain(c, im, 140, y + 40, W - 280, H - y - 250, 26, true);
      pill(c, d.cta.toUpperCase(), 60, H - 130, "#fff", "#0a0a0f", 32);
      qr(c, d.link, W - 60 - 150, H - 60 - 150, 150);
    }
  };
  function adData(st, b, link) {
    var acc = b.accent || "#22d3ee";
    return { headline: st.headline || b.product || "", sub: st.sub || b.one_liner || "", bullets: (st.bullets && st.bullets.length ? st.bullets : b.benefits || []).slice(0, 3),
      badge: st.badge || "", cta: st.cta || b.cta || "Get started", offer: st.layout === "offer" ? (b.offer || "") : "", acc: acc, accHex: acc, ink: lum(acc) > 0.55 ? "#0a0a0f" : "#ffffff", link: link };
  }
  function renderStatic(st, i, size, brief, ps, link) {
    var dm = dims(size), cv = document.createElement("canvas"); cv.width = dm[0]; cv.height = dm[1];
    var u = ps.length ? ps[(i + (st._shift || 0)) % ps.length] : null;
    return Promise.all([u ? loadImg(u) : null, loadImg(LOGO), fontsReady()]).then(function (r) {
      var c = cv.getContext("2d"); (LAYOUTS[st.layout] || LAYOUTS.hero)(c, dm[0], dm[1], adData(st, brief, link), r[0], r[1]); return cv;
    });
  }
  function renderSlide(sl, i, n, b, ps, link) {
    var W = 1080, H = 1350, cv = document.createElement("canvas"); cv.width = W; cv.height = H;
    var acc = b.accent || "#22d3ee";
    return Promise.all([ps.length ? loadImg(ps[i % ps.length]) : null, loadImg(LOGO), fontsReady()]).then(function (r) {
      var c = cv.getContext("2d"), im = r[0], lg = r[1];
      if (i === 0) {
        cover(c, im, 0, 0, W, H); var g = c.createLinearGradient(0, H * 0.35, 0, H); g.addColorStop(0, "rgba(6,6,10,0)"); g.addColorStop(1, "rgba(6,6,10,.95)"); c.fillStyle = g; c.fillRect(0, 0, W, H);
        logo(c, lg, 56, 52, 90);
        var f = fit(c, sl.title.toUpperCase(), W - 120, 420, 170, "900", "'Barlow Condensed'", 0.9, 3); var y = draw(c, f, 60, H - 160 - f.lines.length * f.px * 0.9, "left", "#fff", 0.9);
        c.font = "700 30px 'Space Mono'"; c.fillStyle = acc; c.textAlign = "left"; c.fillText("SWIPE  >", 60, H - 80);
      } else if (i === n - 1) {
        var g2 = c.createLinearGradient(0, 0, W, H); g2.addColorStop(0, hex(acc, 0.9)); g2.addColorStop(1, "#0a0a0f"); c.fillStyle = g2; c.fillRect(0, 0, W, H);
        logo(c, lg, W / 2 - 70, 90, 118);
        var f3 = fit(c, sl.title.toUpperCase(), W - 140, 300, 150, "900", "'Barlow Condensed'", 0.92, 2); var y3 = draw(c, f3, W / 2, 270, "center", "#fff", 0.92);
        c.font = "500 36px Inter"; var s3 = { px: 36, lines: lines(c, sl.body, W - 200).slice(0, 3) }; y3 = draw(c, s3, W / 2, y3 + 20, "center", "rgba(255,255,255,.9)", 1.3);
        qr(c, link, W / 2 - 160, y3 + 60, 320);
        pill(c, (b.cta || "Get started").toUpperCase(), W / 2, Math.min(y3 + 440, H - 130), "#fff", "#0a0a0f", 34, "center");
      } else {
        c.fillStyle = "#0b0b11"; c.fillRect(0, 0, W, H);
        c.font = "700 30px 'Space Mono'"; c.fillStyle = acc; c.textAlign = "left"; c.fillText(("0" + (i + 1)).slice(-2) + " / " + ("0" + n).slice(-2), 60, 100);
        logo(c, lg, W - 60 - 96, 52, 80);
        var f2 = fit(c, sl.title.toUpperCase(), W - 120, 260, 130, "900", "'Barlow Condensed'", 0.92, 2); var y2 = draw(c, f2, 60, 150, "left", "#fff", 0.92);
        c.fillStyle = acc; c.fillRect(60, y2 + 14, 120, 8);
        c.font = "500 38px Inter"; var s2 = { px: 38, lines: lines(c, sl.body, W - 120).slice(0, 4) }; y2 = draw(c, s2, 60, y2 + 50, "left", "rgba(255,255,255,.88)", 1.32);
        contain(c, im, 60, y2 + 40, W - 120, H - y2 - 100, 26, true);
      }
      return cv;
    });
  }
  window.AdDraw = { config: function (o) { for (var k in o) opts[k] = o[k]; }, renderStatic: renderStatic, renderSlide: renderSlide, load: loadImg, dims: dims, LOGO: LOGO };
})();
