/*
 * Shannova lead globe.
 * Libraries: d3-geo (via d3 v7) for the orthographic projection and topojson-client
 * for the world-atlas land shapes (Natural Earth 1:110m). Everything else is plain canvas.
 *
 * Usage: ShannovaGlobe.mount(rootElement, { office: {...}, routes: [...] })
 *   office: { city, country, lat, lon }
 *   routes: [{ lead, city, country, lat, lon, priority, url }]  (lat/lon null = no pin)
 */
(function () {
  "use strict";

  var LAND_URL = "https://cdn.jsdelivr.net/npm/world-atlas@2/land-110m.json";
  var COLORS = {
    oceanInner: "#1d1836",
    oceanOuter: "#0b0a16",
    rim: "rgba(167, 139, 250, 0.35)",
    dot: "rgba(196, 181, 253, 0.5)",
    arc: "#c4b5fd",
    arcGlow: "rgba(139, 92, 246, 0.45)",
    pin: "#f0abfc",
    office: "#ffffff",
    officeGlow: "rgba(196, 181, 253, 0.6)",
    label: "rgba(237, 233, 254, 0.92)",
  };


  function reducedMotion() {
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  // Group routes into destination cities (office-city leads stay with the office marker).
  function groupCities(office, routes) {
    var byKey = new Map();
    routes.forEach(function (r) {
      var hasPoint = typeof r.lat === "number" && typeof r.lon === "number";
      var key = hasPoint ? r.city + "|" + r.country : "__none__";
      if (!byKey.has(key)) {
        byKey.set(key, {
          city: hasPoint ? r.city : "Location not verified",
          country: hasPoint ? r.country : "",
          lat: hasPoint ? r.lat : null,
          lon: hasPoint ? r.lon : null,
          leads: [],
        });
      }
      byKey.get(key).leads.push(r);
    });
    var groups = Array.from(byKey.values());
    groups.forEach(function (g) {
      g.isOffice = g.lat !== null && d3.geoDistance([g.lon, g.lat], [office.lon, office.lat]) < 0.005;
      g.leads.sort(function (a, b) { return (b.priority || 0) - (a.priority || 0); });
    });
    // Office first, then by best lead priority, unlocated last.
    groups.sort(function (a, b) {
      if (a.isOffice !== b.isOffice) return a.isOffice ? -1 : 1;
      if ((a.lat === null) !== (b.lat === null)) return a.lat === null ? 1 : -1;
      return (b.leads[0].priority || 0) - (a.leads[0].priority || 0);
    });
    return groups;
  }

  function el(tag, attrs, text) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    if (text !== undefined) n.textContent = text;
    return n;
  }

  // The city list is built first and needs no globe, so it still works if the libraries fail.
  function buildList(listEl, office, groups, onShow) {
    listEl.innerHTML = "";
    groups.forEach(function (g) {
      var li = el("li", { class: "sg-city" });
      var head = el("div", { class: "sg-city-head" });
      var title = g.isOffice ? g.city + " (office)" : g.city;
      head.appendChild(el("span", { class: "sg-city-name" }, title + (g.country ? ", " + g.country : "")));
      if (g.lat !== null && !g.isOffice) {
        var km = Math.round(d3Safe.distanceKm([office.lon, office.lat], [g.lon, g.lat]));
        if (km) head.appendChild(el("span", { class: "sg-city-km" }, km.toLocaleString() + " km"));
      }
      if (g.lat !== null && onShow) {
        var btn = el("button", { type: "button", class: "sg-show", "aria-label": "Show " + g.city + " on the globe" }, "Show");
        btn.addEventListener("click", function () { onShow(g); });
        head.appendChild(btn);
      }
      li.appendChild(head);
      var ul = el("ul", { class: "sg-leads" });
      g.leads.forEach(function (r) {
        var item = el("li");
        if (r.priority) item.appendChild(el("span", { class: "sg-prio", title: "Priority" }, String(r.priority)));
        if (r.url) {
          item.appendChild(el("a", { href: r.url }, r.lead));
        } else {
          item.appendChild(document.createTextNode(r.lead));
        }
        ul.appendChild(item);
      });
      li.appendChild(ul);
      g.li = li;
      listEl.appendChild(li);
    });
  }

  // Distance helper that works with or without d3 loaded.
  var d3Safe = {
    distanceKm: function (a, b) {
      var toR = Math.PI / 180;
      var dLat = (b[1] - a[1]) * toR, dLon = (b[0] - a[0]) * toR;
      var h = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
        Math.cos(a[1] * toR) * Math.cos(b[1] * toR) * Math.sin(dLon / 2) * Math.sin(dLon / 2);
      return 6371 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
    },
  };

  // Sample evenly spaced dots that fall on land, using an offscreen equirectangular mask.
  function landDots(land) {
    var W = 1440, H = 720;
    var c = document.createElement("canvas");
    c.width = W; c.height = H;
    var ctx = c.getContext("2d");
    var proj = d3.geoEquirectangular().scale(W / (2 * Math.PI)).translate([W / 2, H / 2]);
    ctx.fillStyle = "#000";
    ctx.beginPath();
    d3.geoPath(proj, ctx)(land);
    ctx.fill();
    var data = ctx.getImageData(0, 0, W, H).data;
    var dots = [];
    var step = 1.5;
    for (var lat = -84; lat <= 84; lat += step) {
      var lonStep = step / Math.max(Math.cos(lat * Math.PI / 180), 0.15);
      for (var lon = -180; lon < 180; lon += lonStep) {
        var p = proj([lon, lat]);
        var x = Math.min(W - 1, Math.max(0, Math.round(p[0])));
        var y = Math.min(H - 1, Math.max(0, Math.round(p[1])));
        if (data[(y * W + x) * 4 + 3] > 128) dots.push([lon, lat]);
      }
    }
    return dots;
  }

  function mount(root, config) {
    var office = config.office;
    var routes = config.routes || [];
    var listEl = root.querySelector("[data-globe-list]");
    var stage = root.querySelector("[data-globe-stage]");
    var status = root.querySelector("[data-globe-status]");
    var hasD3 = typeof window.d3 !== "undefined" && typeof window.topojson !== "undefined";

    if (!hasD3) {
      // Still show the list; group without d3 by exact coordinates.
      window.d3 = window.d3 || { geoDistance: function (a, b) { return a[0] === b[0] && a[1] === b[1] ? 0 : 1; } };
      buildList(listEl, office, groupCities(office, routes), null);
      if (stage) stage.hidden = true;
      if (status) status.textContent = "The globe could not load, so only the city list is shown.";
      return;
    }

    var groups = groupCities(office, routes);
    var destinations = groups.filter(function (g) { return g.lat !== null && !g.isOffice; });
    var officeGroup = groups.find(function (g) { return g.isOffice; });
    var canvas = stage.querySelector("canvas");
    var resetBtn = root.querySelector("[data-globe-reset]");
    var ctx = canvas.getContext("2d");
    var home = [-office.lon, -office.lat + 8, 0];
    var rotation = home.slice();
    var projection = d3.geoOrthographic().clipAngle(90).precision(0.5);
    var size = 0, radius = 0, baseRadius = 0, zoom = 1, dots = [], animId = null;
    var MIN_ZOOM = 1, MAX_ZOOM = 8;
    var hitPoints = [], selected = null;

    var arcs = destinations.map(function (g) {
      var a = [office.lon, office.lat], b = [g.lon, g.lat];
      var interp = d3.geoInterpolate(a, b);
      var dist = d3.geoDistance(a, b);
      var lift = Math.min(0.45, 0.06 + dist * 0.18);
      var n = Math.max(24, Math.ceil(dist * 90));
      var pts = [];
      for (var i = 0; i <= n; i++) {
        var t = i / n;
        pts.push({ ll: interp(t), alt: lift * Math.sin(Math.PI * t) });
      }
      return { group: g, pts: pts };
    });

    function center() { return [-rotation[0], -rotation[1]]; }

    // Project a lon/lat at a given altitude (fraction of radius); null if hidden behind the globe.
    function project3d(ll, alt) {
      var c = center();
      var cosc = Math.cos(d3.geoDistance(ll, c));
      var r = 1 + alt;
      if (cosc < 0 && r * Math.sqrt(Math.max(0, 1 - cosc * cosc)) < 1) return null;
      var p = projection.clipAngle(null)(ll);
      projection.clipAngle(90);
      if (!p) return null;
      var cx = size / 2, cy = size / 2;
      return [cx + (p[0] - cx) * r, cy + (p[1] - cy) * r];
    }

    function resize() {
      var w = stage.clientWidth;
      size = Math.max(240, Math.min(560, w));
      var dpr = window.devicePixelRatio || 1;
      canvas.width = Math.round(size * dpr);
      canvas.height = Math.round(size * dpr);
      canvas.style.width = size + "px";
      canvas.style.height = size + "px";
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      baseRadius = size / 2 - 34;
      applyZoom();
      draw();
    }

    function applyZoom() {
      radius = baseRadius * zoom;
      projection.scale(radius).translate([size / 2, size / 2]);
    }

    function clampZoom(z) { return Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, z)); }

    function setZoom(z) {
      zoom = clampZoom(z);
      applyZoom();
      draw();
    }

    function draw() {
      projection.rotate(rotation);
      var cx = size / 2, cy = size / 2;
      ctx.clearRect(0, 0, size, size);

      // Atmosphere and ocean
      var halo = ctx.createRadialGradient(cx, cy, radius * 0.9, cx, cy, radius * 1.18);
      halo.addColorStop(0, "rgba(139, 92, 246, 0.22)");
      halo.addColorStop(1, "rgba(139, 92, 246, 0)");
      ctx.fillStyle = halo;
      ctx.beginPath(); ctx.arc(cx, cy, radius * 1.18, 0, 2 * Math.PI); ctx.fill();
      var ocean = ctx.createRadialGradient(cx - radius * 0.35, cy - radius * 0.4, radius * 0.1, cx, cy, radius);
      ocean.addColorStop(0, COLORS.oceanInner);
      ocean.addColorStop(1, COLORS.oceanOuter);
      ctx.fillStyle = ocean;
      ctx.beginPath(); ctx.arc(cx, cy, radius, 0, 2 * Math.PI); ctx.fill();
      ctx.strokeStyle = COLORS.rim; ctx.lineWidth = 1; ctx.stroke();

      // Dotted continents (front hemisphere only), fading toward the limb
      var c = center();
      var dotR = Math.max(0.8, Math.min(2.6, radius / 210));
      for (var i = 0; i < dots.length; i++) {
        var d = d3.geoDistance(dots[i], c);
        if (d > Math.PI / 2) continue;
        var p = projection(dots[i]);
        if (!p) continue;
        ctx.globalAlpha = 0.35 + 0.65 * Math.cos(d);
        ctx.fillStyle = COLORS.dot;
        ctx.fillRect(p[0] - dotR, p[1] - dotR, dotR * 2, dotR * 2);
      }
      ctx.globalAlpha = 1;

      // Raised, glowing arcs
      ctx.lineCap = "round";
      arcs.forEach(function (arc) {
        var segs = [], cur = [];
        arc.pts.forEach(function (pt) {
          var p = project3d(pt.ll, pt.alt);
          if (p) { cur.push(p); } else if (cur.length) { segs.push(cur); cur = []; }
        });
        if (cur.length) segs.push(cur);
        segs.forEach(function (s) {
          if (s.length < 2) return;
          [[6, COLORS.arcGlow, 14], [1.8, COLORS.arc, 6]].forEach(function (pass) {
            ctx.save();
            ctx.lineWidth = pass[0];
            ctx.strokeStyle = pass[1];
            ctx.shadowColor = COLORS.arc;
            ctx.shadowBlur = pass[2];
            ctx.beginPath();
            ctx.moveTo(s[0][0], s[0][1]);
            for (var k = 1; k < s.length; k++) ctx.lineTo(s[k][0], s[k][1]);
            ctx.stroke();
            ctx.restore();
          });
        });
      });

      // Office marker: brighter, larger, with a ring
      var placed = [];
      var op = project3d([office.lon, office.lat], 0);
      if (op) {
        ctx.save();
        ctx.shadowColor = "#a78bfa"; ctx.shadowBlur = 24;
        ctx.fillStyle = COLORS.officeGlow;
        ctx.beginPath(); ctx.arc(op[0], op[1], 11, 0, 2 * Math.PI); ctx.fill();
        ctx.fillStyle = COLORS.office;
        ctx.beginPath(); ctx.arc(op[0], op[1], 5.5, 0, 2 * Math.PI); ctx.fill();
        ctx.restore();
        ctx.strokeStyle = COLORS.office; ctx.lineWidth = 1.2;
        ctx.beginPath(); ctx.arc(op[0], op[1], 15, 0, 2 * Math.PI); ctx.stroke();
        placed.push([op[0] - 16, op[1] - 16, 32, 32]);
      }
      hitPoints = [];
      if (op && officeGroup) hitPoints.push({ g: officeGroup, p: op, r: 16 });

      // Destination pins
      var pinPts = [];
      destinations.forEach(function (g) {
        var p = project3d([g.lon, g.lat], 0);
        if (!p) return;
        pinPts.push({ g: g, p: p });
        hitPoints.push({ g: g, p: p, r: 12 });
        ctx.save();
        ctx.shadowColor = COLORS.pin; ctx.shadowBlur = 10;
        ctx.fillStyle = COLORS.pin;
        ctx.beginPath(); ctx.arc(p[0], p[1], 3.6, 0, 2 * Math.PI); ctx.fill();
        ctx.restore();
      });

      // Selected city: a bright ring
      if (selected) {
        var sp = selected.isOffice ? op : project3d([selected.lon, selected.lat], 0);
        if (sp) {
          ctx.save();
          ctx.strokeStyle = "#ffffff"; ctx.lineWidth = 2; ctx.shadowColor = COLORS.pin; ctx.shadowBlur = 14;
          ctx.beginPath(); ctx.arc(sp[0], sp[1], selected.isOffice ? 20 : 9, 0, 2 * Math.PI); ctx.stroke();
          ctx.restore();
        }
      }

      // Labels: office first, then pins by priority; try four sides and skip any that would overlap.
      function overlaps(r) {
        return placed.some(function (q) {
          return r[0] < q[0] + q[2] && r[0] + r[2] > q[0] && r[1] < q[1] + q[3] && r[1] + r[3] > q[1];
        });
      }
      function placeLabel(text, x, y, gap, font, color) {
        ctx.font = font;
        var w = ctx.measureText(text).width, h = 13;
        var spots = [[x + gap, y - h / 2], [x - gap - w, y - h / 2], [x - w / 2, y - gap - h], [x - w / 2, y + gap]];
        for (var i = 0; i < spots.length; i++) {
          var r = [spots[i][0] - 2, spots[i][1] - 1, w + 4, h + 2];
          if (r[0] < 0 || r[0] + r[2] > size || overlaps(r)) continue;
          placed.push(r);
          ctx.fillStyle = color;
          ctx.textBaseline = "top";
          ctx.fillText(text, spots[i][0], spots[i][1]);
          ctx.textBaseline = "alphabetic";
          return;
        }
      }
      if (op) {
        var count = officeGroup ? " · " + officeGroup.leads.length : "";
        placeLabel(office.city + count, op[0], op[1] - 6, 18, "700 12px system-ui, -apple-system, Segoe UI, sans-serif", COLORS.office);
      }
      pinPts.forEach(function (pp) {
        var t = pp.g.city + (pp.g.leads.length > 1 ? " · " + pp.g.leads.length : "");
        placeLabel(t, pp.p[0], pp.p[1], 7, "600 11px system-ui, -apple-system, Segoe UI, sans-serif", COLORS.label);
      });
    }

    function clampLat(v) { return Math.max(-75, Math.min(75, v)); }

    function stopAnim() { if (animId) { cancelAnimationFrame(animId); animId = null; } }

    // Rotate to a target. Instant under reduced motion; otherwise a short ease.
    function rotateTo(target, targetZoom) {
      stopAnim();
      var z1 = targetZoom === undefined ? zoom : clampZoom(targetZoom);
      if (reducedMotion()) { rotation = target.slice(); zoom = z1; applyZoom(); draw(); return; }
      var start = rotation.slice(), z0 = zoom;
      var dLon = ((target[0] - start[0] + 540) % 360) - 180;
      var t0 = null, dur = 650;
      function step(ts) {
        if (t0 === null) t0 = ts;
        var t = Math.min(1, (ts - t0) / dur);
        var e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
        rotation = [start[0] + dLon * e, start[1] + (target[1] - start[1]) * e, 0];
        zoom = z0 * Math.pow(z1 / z0, e);
        applyZoom();
        draw();
        animId = t < 1 ? requestAnimationFrame(step) : null;
      }
      animId = requestAnimationFrame(step);
    }

    // Drag to rotate (pointer events cover mouse, touch and pen).
    // Select a city: highlight its list entry, scroll the list to it and ring it on the globe.
    function select(g) {
      selected = g;
      groups.forEach(function (o) { if (o.li) { o.li.classList.toggle("sg-active", o === g); o.li.removeAttribute("aria-current"); } });
      if (g.li) {
        g.li.setAttribute("aria-current", "true");
        var top = g.li.offsetTop - 8;
        listEl.scrollTo({ top: top, behavior: reducedMotion() ? "auto" : "smooth" });
        var r = g.li.getBoundingClientRect();
        if (r.top < 0 || r.bottom > window.innerHeight) g.li.scrollIntoView({ block: "nearest", behavior: reducedMotion() ? "auto" : "smooth" });
      }
      if (status) status.textContent = g.city + ": " + g.leads.length + (g.leads.length === 1 ? " lead" : " leads");
      draw();
    }

    root.globeHitPoints = function () { return hitPoints; };

    function hitTest(clientX, clientY) {
      var b = canvas.getBoundingClientRect();
      var x = clientX - b.left, y = clientY - b.top, best = null, bestD = Infinity;
      hitPoints.forEach(function (h) {
        var d = Math.hypot(h.p[0] - x, h.p[1] - y);
        if (d <= h.r && d < bestD) { best = h.g; bestD = d; }
      });
      return best;
    }

    // Two pointers pinch to zoom; the wheel or trackpad zooms too.
    var dragging = null, pointers = new Map(), pinch = null, downAt = null;
    function pinchDist() {
      var p = Array.from(pointers.values());
      return Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y);
    }
    canvas.addEventListener("pointerdown", function (e) {
      stopAnim();
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      canvas.setPointerCapture(e.pointerId);
      if (pointers.size === 2) { dragging = null; downAt = null; pinch = { d: pinchDist(), z: zoom }; return; }
      downAt = { x: e.clientX, y: e.clientY };
      dragging = { x: e.clientX, y: e.clientY, rot: rotation.slice() };
      canvas.classList.add("sg-grabbing");
    });
    canvas.addEventListener("pointermove", function (e) {
      if (pointers.has(e.pointerId)) pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pinch && pointers.size === 2) { setZoom(pinch.z * pinchDist() / Math.max(1, pinch.d)); return; }
      if (!dragging) { canvas.style.cursor = hitTest(e.clientX, e.clientY) ? "pointer" : ""; return; }
      if (downAt && Math.hypot(e.clientX - downAt.x, e.clientY - downAt.y) > 5) downAt = null;
      var k = 90 / radius;
      rotation = [dragging.rot[0] + (e.clientX - dragging.x) * k, clampLat(dragging.rot[1] - (e.clientY - dragging.y) * k), 0];
      draw();
    });
    function endDrag(e) {
      if (e.type === "pointerup" && downAt && pointers.size === 1) {
        var hit = hitTest(e.clientX, e.clientY);
        if (hit) select(hit);
      }
      downAt = null;
      pointers.delete(e.pointerId);
      if (pointers.size < 2) pinch = null;
      dragging = null;
      canvas.classList.remove("sg-grabbing");
    }
    canvas.addEventListener("pointerup", endDrag);
    canvas.addEventListener("pointercancel", endDrag);
    canvas.addEventListener("wheel", function (e) {
      e.preventDefault();
      stopAnim();
      var dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY;
      setZoom(zoom * Math.exp(-dy * 0.0015));
    }, { passive: false });

    // Keyboard: arrows rotate (Shift for bigger steps), Home or R resets.
    canvas.addEventListener("keydown", function (e) {
      var s = e.shiftKey ? 30 : 10;
      var next = null;
      if (e.key === "ArrowLeft") next = [rotation[0] + s, rotation[1], 0];
      else if (e.key === "ArrowRight") next = [rotation[0] - s, rotation[1], 0];
      else if (e.key === "ArrowUp") next = [rotation[0], clampLat(rotation[1] - s), 0];
      else if (e.key === "ArrowDown") next = [rotation[0], clampLat(rotation[1] + s), 0];
      else if (e.key === "Home" || e.key === "r" || e.key === "R") { e.preventDefault(); rotateTo(home, 1); return; }
      else if (e.key === "Escape" && selected) { selected = null; groups.forEach(function (o) { if (o.li) { o.li.classList.remove("sg-active"); o.li.removeAttribute("aria-current"); } }); draw(); return; }
      else if (e.key === "+" || e.key === "=") { e.preventDefault(); stopAnim(); setZoom(zoom * 1.3); return; }
      else if (e.key === "-" || e.key === "_") { e.preventDefault(); stopAnim(); setZoom(zoom / 1.3); return; }
      if (next) { e.preventDefault(); stopAnim(); rotation = next; draw(); }
    });

    resetBtn.addEventListener("click", function () { rotateTo(home, 1); });
    var zin = root.querySelector("[data-globe-zoom-in]"), zout = root.querySelector("[data-globe-zoom-out]");
    if (zin) zin.addEventListener("click", function () { stopAnim(); setZoom(zoom * 1.4); });
    if (zout) zout.addEventListener("click", function () { stopAnim(); setZoom(zoom / 1.4); });

    buildList(listEl, office, groups, function (g) {
      select(g);
      rotateTo([-g.lon, clampLat(-g.lat), 0], Math.max(zoom, 3));
      canvas.focus({ preventScroll: true });
    });

    if (status) status.textContent = "Loading map…";
    fetch(LAND_URL)
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (topo) {
        dots = landDots(topojson.feature(topo, topo.objects.land));
        if (status) status.textContent = "";
        draw();
      })
      .catch(function () {
        if (status) status.textContent = "Map outlines could not load; arcs and pins are still shown.";
        draw();
      });

    var ro = new ResizeObserver(function () { resize(); });
    ro.observe(stage);
    resize();
  }

  window.ShannovaGlobe = { mount: mount };
})();
