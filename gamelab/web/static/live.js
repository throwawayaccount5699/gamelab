// The live pages (WEB-12): every 30 s fetch this page again and, when #live changed, swap its content; the scroll position,
// the scroll inside tables and the open <details> stay. Whether it changed is judged on the page's own content, not on
// which fold the reader opened or how far a table was scrolled. Same-origin script and fetch, so the site's
// Content-Security-Policy allows it.
(function () {
  var box = document.getElementById("live");
  if (!box) return;
  var secs = parseInt(box.getAttribute("data-refresh") || "30", 10);
  if (!(secs > 0)) secs = 30;
  function again() { setTimeout(tick, secs * 1000); }
  // the content with every fold's open state removed: opening a fold is not a change of the page
  function plain(el) {
    var c = el.cloneNode(true);
    c.querySelectorAll("details").forEach(function (d) { d.removeAttribute("open"); });
    return c.innerHTML;
  }
  function tick() {
    if (document.hidden) return again();
    fetch(location.href, { cache: "no-store", credentials: "same-origin" }).then(function (r) {
      return r.ok ? r.text() : null;
    }).then(function (text) {
      if (!text) return;
      var next = new DOMParser().parseFromString(text, "text/html").getElementById("live");
      var n = next ? parseInt(next.getAttribute("data-refresh") || "30", 10) : 30;  // a page still drawing asks for a quick look
      secs = n > 0 ? n : 30;
      if (!next || box.querySelector("[data-live-hold]") || plain(next) === plain(box)) return;  // held: a run's output is on the page
      var y = window.scrollY, x = window.scrollX, open = {}, side = {};
      box.querySelectorAll("details[data-key]").forEach(function (d) { open[d.getAttribute("data-key")] = d.open; });
      box.querySelectorAll("*").forEach(function (el, i) { if (el.scrollLeft > 0 || el.scrollTop > 0) side[i] = [el.scrollLeft, el.scrollTop]; });
      box.innerHTML = next.innerHTML;
      box.querySelectorAll("details[data-key]").forEach(function (d) {
        var k = d.getAttribute("data-key");
        if (k in open) d.open = open[k];
      });
      box.querySelectorAll("*").forEach(function (el, i) { if (i in side) { el.scrollLeft = side[i][0]; el.scrollTop = side[i][1]; } });
      window.scrollTo(x, y);
    }).catch(function () { /* the server is away: try again next time */ }).then(again);
  }
  again();
})();
