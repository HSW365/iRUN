/* HSW365 affiliate tab — a visible "Become an Affiliate" tab on the front page of every app that loads this file. */
(function () {
  if (window.__hswAffTab) return; window.__hswAffTab = 1;
  var URL_ = "https://hsw365.net/pages/affiliates#/apply";
  function add() {
    if (document.getElementById("hsw-aff-tab")) return;
    var s = document.createElement("style");
    s.textContent = "#hsw-aff-tab{position:fixed;right:0;top:42%;z-index:2147483000;transform-origin:100% 100%;transform:rotate(-90deg) translate(100%,0);" +
      "background:linear-gradient(135deg,#7c3aed,#ec4899);color:#fff;font:800 13px/1 Inter,system-ui,sans-serif;letter-spacing:.08em;text-transform:uppercase;" +
      "padding:12px 18px;border-radius:12px 12px 0 0;text-decoration:none;box-shadow:0 8px 28px rgba(124,58,237,.45);white-space:nowrap}" +
      "#hsw-aff-tab:hover{filter:brightness(1.12)}@media(max-width:600px){#hsw-aff-tab{top:auto;bottom:84px;right:12px;transform:none;border-radius:999px;padding:12px 16px}}";
    document.head.appendChild(s);
    var a = document.createElement("a");
    a.id = "hsw-aff-tab"; a.href = URL_; a.target = "_blank"; a.rel = "noopener";
    a.textContent = "Become an Affiliate · Earn 20%";
    document.body.appendChild(a);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", add); else add();
})();
