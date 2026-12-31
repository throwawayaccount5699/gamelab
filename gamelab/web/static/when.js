// The account pages of a hosted copy: the server wrote dates, and this reads them by the reader's own UTC day. data-at is a time in
// seconds; data-when says what to do with it: `age` adds how far away the date is, `day` puts data-say in place of the text while it is that day,
// `next` does so on the day after, shows the element and gives it data-href, `later` shows the element from the day after on.
// data-day is a day of Today: the reader's own is "Play", open and first, any other is closed. Without this script the dates stand and both are open.
(function () {
  var day = function (s) { return Math.floor(s / 86400); }, today = day(Date.now() / 1000);
  function age(n) {
    if (n < 0) return n === -1 ? "tomorrow" : "in " + -n + " days";
    return n === 0 ? "today" : n === 1 ? "yesterday" : n + " days ago";
  }
  document.querySelectorAll("[data-when]").forEach(function (el) {
    var n = today - day(Number(el.getAttribute("data-at"))), what = el.getAttribute("data-when");
    if (what === "age") el.textContent += " (" + age(n) + ")";
    if (what === "later" && n >= 1) el.hidden = false;
    if (what === "day" && n === 0 || what === "next" && n === 1) { el.textContent = el.getAttribute("data-say"); el.hidden = false; }
    if (what === "next" && n === 1) el.setAttribute("href", el.getAttribute("data-href"));
  });
  document.querySelectorAll("[data-day]").forEach(function (fold, i, all) {
    var n = today - day(Number(fold.getAttribute("data-day"))), title = fold.querySelector("h2"), jump = document.querySelector('.jumps a[href="#' + fold.id + '"]');
    if (n < -1) return;  // the reader's clock is before the copy
    fold.open = n === 0;
    if (n > 0) return;
    title.textContent = jump.textContent = n === 0 ? "Play" : title.textContent.replace("Planned for", "Tomorrow,");
    if (n === 0 && i) { all[0].before(fold); jump.parentNode.prepend(jump); }
  });
})();
