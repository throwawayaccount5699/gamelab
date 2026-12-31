// The "Run this team again" button of the stage page: POST the job, poll it each second, show for each test battle the
// stored and the new outcome and whether they agree, then refresh the page's own numbers (the subline, the team facts and
// the Saved teams table) from the server so "Latest check" is right without a reload. Plain words only.
(function () {
  // One listener on the document: live.js may replace the button and its output, so both are found at the click. A run
  // marks its output `data-live-hold`, and live.js swaps nothing while the mark is on the page.
  var btn, out;
  // The kinds are tools/history_replay.py's and replay_child.py's: `same` equal result, damage and seconds; `differ` a stored
  // result that is now another result, damage or time; `result` a stored error that now gives a result; `raises` a stored
  // error (or a stored result) that now ends in another error; `hash differs` the rebuilt battle is not the stored one.
  var VERDICT = {"same": "same as before",
                 "differ": "different from before (the result, damage or time changed)",
                 "result": "the stored battle was an error; it now gives a result",
                 "raises": "the new run ended in an error that is not the stored outcome",
                 "hash differs": "not compared: the battle could not be rebuilt as it was stored"};
  var STATE = {"queued": "Waiting to start...", "running": "Running the test battles again, this takes a moment...",
               "done": "Finished."};
  function outcome(o, damage) {
    if (!o) return "-";
    return (o.result === 1 ? "won" : "not won") + ", damage " + damage + ", " + o.battle_secs + " s";
  }
  function show(doc) {
    out.textContent = "";
    var p = document.createElement("p");
    // a failed, stopped or timed-out job: the server's one plain sentence alone; otherwise the state, then any error
    p.textContent = (doc.error && doc.state !== "done") ? doc.error : (STATE[doc.state] || "Working...");
    out.appendChild(p);
    if (doc.error && doc.state === "done") {
      var e = document.createElement("p");
      e.textContent = doc.error;
      out.appendChild(e);
    }
    if (!doc.battles) return;
    var t = document.createElement("table");
    var h = t.insertRow();
    ["Test battle", "Before", "Now", "Result"].forEach(function (x) {
      var c = document.createElement("th"); c.textContent = x; h.appendChild(c);
    });
    doc.battles.forEach(function (b, i) {
      var r = t.insertRow();
      [String(i + 1), outcome(b.stored, b.stored_damage), outcome(b.new, b.new_damage), VERDICT[b.kind] || "not run again"].forEach(function (x) {
        r.insertCell().textContent = x;
      });
    });
    out.appendChild(t);
  }
  // The swap reads the replayed team's own page (`?team=<token>`), never the page's own address: on the plain stage address
  // the server draws the best team again, which may be another one. The plain page is read as well, and when its best team
  // is no longer the one on view (and the page is the best-team view) one line links to it.
  function page(url, cb) {
    fetch(url, {cache: "no-store"}).then(function (r) { return r.text(); }).then(function (text) {
      cb(new DOMParser().parseFromString(text, "text/html"));
    }).catch(function () {});
  }
  // The server's copy of a fold is as the page first opens: each keeps the state the reader gave it, as live.js does.
  function swap(old, fresh) {
    var open = {}, folds = function (el) { return [el].concat(Array.from(el.querySelectorAll("details"))).filter(function (d) { return d.matches("details[data-key]"); }); };
    folds(old).forEach(function (d) { open[d.dataset.key] = d.open; });
    folds(fresh).forEach(function (d) { if (d.dataset.key in open) d.open = open[d.dataset.key]; });
    old.replaceWith(fresh);
  }
  function running(on) {
    btn.disabled = on;
    (btn.querySelector("span") || btn).textContent = on ? "Running" : "Run this team again";
  }
  function refresh() {
    var path = window.location.pathname;
    page(path + "?team=" + btn.dataset.team, function (fresh) {
      [".stagecard .sub", "#team .facts", "#teams"].forEach(function (sel) {
        var a = document.querySelector(sel), b = fresh.querySelector(sel);
        if (a && b) swap(a, b);
      });
    });
    if (/[?&](team|file|rank)=/.test(window.location.search)) return;
    page(path, function (plain) {
      var row = plain.querySelector("#teams [data-drawn]");
      var best = row && row.getAttribute("data-drawn");
      if (!best || best === btn.dataset.team || document.getElementById("best-changed")) return;
      var note = document.createElement("p");
      note.id = "best-changed";
      note.className = "muted";
      note.appendChild(document.createTextNode("Another team is now the best one: "));
      var a = document.createElement("a");
      a.href = path + "?team=" + best;
      a.textContent = "show it";
      note.appendChild(a);
      note.appendChild(document.createTextNode("."));
      out.appendChild(note);
    });
  }
  function poll(id) {
    fetch("/api/job/" + id).then(function (r) { return r.json(); }).then(function (doc) {
      show(doc);
      if (doc.state === "queued" || doc.state === "running") setTimeout(function () { poll(id); }, 1000);
      else { running(false); if (doc.state === "done") refresh(); }
    }).catch(function () { out.textContent = "Something went wrong while waiting for the result."; running(false); });
  }
  document.addEventListener("click", function (ev) {
    var hit = ev.target.closest && ev.target.closest("#replay");
    if (!hit) return;
    btn = hit;
    out = document.getElementById("replay-out");
    if (!out) return;
    out.setAttribute("data-live-hold", "1");
    running(true);
    out.textContent = "Starting...";
    fetch("/api/stage/" + btn.dataset.stage + "/replay", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({team: btn.dataset.team})
    }).then(function (r) { return r.json().then(function (d) { return [r.status, d]; }); }).then(function (x) {
      if (x[0] !== 200) { out.textContent = "It could not be started: " + (x[1].error || x[0]); running(false); return; }
      poll(x[1].job);
    }).catch(function () { out.textContent = "Something went wrong while starting."; running(false); });
  });
})();
