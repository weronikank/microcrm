// Nova CRM pointer effects. Mouse pointers only; nothing runs on touch or with reduced motion.
(function () {
  if (window.matchMedia("(hover: none), (prefers-reduced-motion: reduce)").matches) return;

  // Dashboard: one spotlight shared by every card in the grid.
  function initSpotlight(grid) {
    var cards = Array.prototype.filter.call(
      grid.querySelectorAll(".rounded-lg, .sg-card"),
      function (el) { return !el.parentElement.closest(".rounded-lg, .sg-card"); }
    );
    cards.forEach(function (c) { c.classList.add("nova-spot"); });
    var x = 0, y = 0, queued = false;
    function paint() {
      queued = false;
      for (var i = 0; i < cards.length; i++) {
        var r = cards[i].getBoundingClientRect();
        cards[i].style.setProperty("--mx", (x - r.left) + "px");
        cards[i].style.setProperty("--my", (y - r.top) + "px");
      }
    }
    grid.addEventListener("pointermove", function (e) {
      if (e.pointerType !== "mouse") return;
      x = e.clientX; y = e.clientY;
      grid.classList.add("spot-on");
      if (!queued) { queued = true; requestAnimationFrame(paint); }
    }, { passive: true });
    grid.addEventListener("pointerleave", function () { grid.classList.remove("spot-on"); });
    window.addEventListener("scroll", function () { if (grid.classList.contains("spot-on") && !queued) { queued = true; requestAnimationFrame(paint); } }, { passive: true });
  }

  // Elsewhere in the admin: a soft glow that follows the cursor.
  function initCursorGlow() {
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
    document.documentElement.addEventListener("mouseleave", function () { g.classList.remove("on"); });
  }

  function init() {
    var grid = document.querySelector("[data-spotlight]");
    if (grid) initSpotlight(grid); else initCursorGlow();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
