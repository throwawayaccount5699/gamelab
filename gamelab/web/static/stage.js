// Left and right arrow keys follow the Previous and Next links of the stage page (WEB-13). They rest while a team runs again, and in a table or
// a picture that they scroll.
document.addEventListener("keydown", function (ev) {
  if (ev.defaultPrevented || ev.repeat || ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
  if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
  var t = ev.target;
  if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable || t.closest("table, .wide, .full"))) return;
  if (document.querySelector("#replay:disabled")) return;
  var link = document.querySelector(".stagenav a." + (ev.key === "ArrowLeft" ? "prev" : "next"));
  if (link) window.location.href = link.href;
});
