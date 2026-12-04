// Cursor glow for Nova CRM. Mouse pointers only; skipped for reduced motion.
(function () {
  if (window.matchMedia("(hover: none), (prefers-reduced-motion: reduce)").matches) return;
  function init() {
    var g = document.createElement("div");
    g.className = "nova-cursor-glow";
    g.setAttribute("aria-hidden", "true");
    document.body.appendChild(g);
    var x = 0, y = 0, queued = false;
    document.addEventListener("pointermove", function (e) {
      if (e.pointerType !== "mouse") return;
      x = e.clientX; y = e.clientY;
      g.classList.add("on");
      if (!queued) {
        queued = true;
        requestAnimationFrame(function () { g.style.transform = "translate(" + x + "px," + y + "px)"; queued = false; });
      }
    }, { passive: true });
    document.addEventListener("pointerleave", function () { g.classList.remove("on"); });
    document.documentElement.addEventListener("mouseleave", function () { g.classList.remove("on"); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
