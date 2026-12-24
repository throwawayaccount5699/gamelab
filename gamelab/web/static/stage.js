// Left and right arrow keys follow the Back and Next links of the stage page (WEB-13).
document.addEventListener("keydown", function (ev) {
  if (ev.defaultPrevented || ev.repeat || ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
  if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
  var t = ev.target;
  if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
  var link = document.querySelector(".stagenav a." + (ev.key === "ArrowLeft" ? "prev" : "next"));
  if (link) window.location.href = link.href;
});
