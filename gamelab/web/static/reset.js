// The day page of a hosted copy (WEB-15): counts down to the daily reset by the reader's clock. data-at is the second of the
// UTC day. Without this script the page shows the reset time itself.
(function () {
  var box = document.getElementById("reset"), DAY = 86400;
  if (!box) return;
  var only = box.getAttribute("data-only");  // the day of a hosted copy: later its page is old, and a countdown on it would look new
  if (only && Math.floor(Date.now() / 1000 / DAY) !== only / DAY) return;
  var at = Number(box.getAttribute("data-at"));
  function show() {
    var left = (at - Math.floor(Date.now() / 1000) % DAY + DAY) % DAY || DAY;
    var hours = Math.floor(left / 3600), minutes = Math.floor(left % 3600 / 60);
    box.textContent = "in " + (hours ? hours + " h " : "") + minutes + " min";
  }
  show();
  setInterval(show, 15000);
})();
