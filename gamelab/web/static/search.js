// The search of a hosted copy (WEB-15): /search is one stored page, and this script lists the titles that hold every word of
// ?q=, from /search/titles.json. Text only: every title goes in as textContent.
(function () {
  var MAX = 200;
  var box = document.getElementById("titles-q"), list = document.getElementById("titles");
  var count = document.getElementById("titles-count"), rows = null, names = {};
  if (!box || !list || !count) return;
  function plain(s) { return s.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); }
  function show() {
    list.textContent = "";
    var words = plain(box.value).split(/\s+/).filter(Boolean);
    if (!words.length) { count.textContent = ""; return; }
    var hits = rows.filter(function (r) { return words.every(function (w) { return r[3].indexOf(w) >= 0; }); });
    count.textContent = hits.length + (hits.length === 1 ? " title" : " titles") +
      (hits.length > MAX ? "; the first " + MAX + " are shown" : "") + ".";
    hits.slice(0, MAX).forEach(function (r) {
      var li = document.createElement("li"), a = document.createElement("a"), k = document.createElement("span");
      a.href = r[1];
      a.textContent = r[2];
      k.className = "muted";
      k.textContent = " " + (names[r[0]] || r[0]);
      li.appendChild(a);
      li.appendChild(k);
      list.appendChild(li);
    });
  }
  box.value = new URLSearchParams(location.search).get("q") || "";
  fetch("/search/titles.json", {credentials: "same-origin"}).then(function (r) {
    if (!r.ok) throw new Error(r.status);
    return r.json();
  }).then(function (doc) {
    names = doc.kinds;
    rows = doc.rows.map(function (r) { return [r[0], r[1], r[2], plain(r[2])]; });
    show();
    box.addEventListener("input", show);
  }).catch(function () { count.textContent = "The list of titles could not be loaded."; });
})();
