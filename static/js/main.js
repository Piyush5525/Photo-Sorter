/* PhotoSorter — UI interactions & animations */
(function () {
  "use strict";
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------- Navbar shadow on scroll ---------- */
  var nav = document.querySelector(".nav");
  if (nav) {
    var onScroll = function () { nav.classList.toggle("scrolled", window.scrollY > 8); };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
  }

  /* ---------- Mobile nav toggle ---------- */
  var navToggle = document.querySelector(".nav-toggle");
  var navLinks = document.querySelector(".nav-links");
  if (navToggle && navLinks) {
    var mq = window.matchMedia("(max-width: 860px)");
    var sync = function () { navLinks.hidden = mq.matches; };
    sync();
    mq.addEventListener("change", sync);
    navToggle.addEventListener("click", function () {
      navLinks.hidden = !navLinks.hidden;
      navToggle.setAttribute("aria-expanded", String(!navLinks.hidden));
    });
  }

  /* ---------- Flash auto-dismiss ---------- */
  document.querySelectorAll(".flash").forEach(function (el, i) {
    var close = function () {
      el.classList.add("leaving");
      setTimeout(function () { el.remove(); }, 400);
    };
    var x = el.querySelector(".fx");
    if (x) x.addEventListener("click", close);
    setTimeout(close, 5200 + i * 400);
  });

  /* ---------- Password visibility toggle ---------- */
  document.querySelectorAll(".pw-toggle").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var input = btn.parentElement.querySelector("input");
      if (!input) return;
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.innerHTML = show
        ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>'
        : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>';
      btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
    });
  });

  /* ---------- Reveal on scroll ---------- */
  var revealEls = document.querySelectorAll("[data-reveal]");
  if (revealEls.length) {
    if (reduceMotion || !("IntersectionObserver" in window)) {
      revealEls.forEach(function (el) { el.classList.add("in"); });
    } else {
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) {
          if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); }
        });
      }, { threshold: 0.12, rootMargin: "0px 0px -40px 0px" });
      revealEls.forEach(function (el, i) {
        el.style.transitionDelay = Math.min(i * 55, 320) + "ms";
        io.observe(el);
      });
      // Safety net: anything still hidden after 3s (e.g. observer edge cases) is shown.
      setTimeout(function () {
        revealEls.forEach(function (el) {
          if (!el.classList.contains("in")) { el.style.transitionDelay = "0ms"; el.classList.add("in"); }
        });
      }, 3000);
    }
  }

  /* ---------- Animated number count-up ---------- */
  var counted = document.querySelectorAll("[data-count]");
  var runCount = function (el) {
    var target = parseFloat(el.getAttribute("data-count")) || 0;
    if (reduceMotion) { el.textContent = formatNum(target); return; }
    var dur = 1100, start = performance.now();
    var step = function (now) {
      var p = Math.min((now - start) / dur, 1);
      var eased = 1 - Math.pow(1 - p, 3);
      el.textContent = formatNum(Math.round(target * eased));
      if (p < 1) requestAnimationFrame(step);
      else el.textContent = formatNum(target);
    };
    requestAnimationFrame(step);
  };
  var formatNum = function (n) { return n.toLocaleString(); };
  if (counted.length) {
    if (!("IntersectionObserver" in window)) {
      counted.forEach(runCount);
    } else {
      var co = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) {
          if (e.isIntersecting) { runCount(e.target); co.unobserve(e.target); }
        });
      }, { threshold: 0.5 });
      counted.forEach(function (el) { co.observe(el); });
    }
  }

  /* ---------- Animate category bars ---------- */
  var bars = document.querySelectorAll(".bar > i[data-pct]");
  if (bars.length) {
    var bo = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting) {
          e.target.style.width = e.target.getAttribute("data-pct") + "%";
          bo.unobserve(e.target);
        }
      });
    }, { threshold: 0.4 });
    bars.forEach(function (b) { bo.observe(b); });
  }

  /* ---------- Dropzone / file preview ---------- */
  function wireDropzone(zoneId, inputId, thumbsId, opts) {
    opts = opts || {};
    var zone = document.getElementById(zoneId);
    var input = document.getElementById(inputId);
    var thumbs = document.getElementById(thumbsId);
    if (!zone || !input) return;

    var dt = new DataTransfer();
    var single = !!opts.single;

    function render() {
      if (!thumbs) return;
      thumbs.innerHTML = "";
      Array.prototype.forEach.call(dt.files, function (file, idx) {
        var el = document.createElement("div");
        el.className = "thumb";
        el.style.animationDelay = (idx * 40) + "ms";
        var name = document.createElement("span");
        name.className = "nm";
        name.textContent = file.name;
        var rm = document.createElement("button");
        rm.type = "button";
        rm.className = "rm";
        rm.innerHTML = "&times;";
        rm.setAttribute("aria-label", "Remove " + file.name);
        rm.addEventListener("click", function (ev) {
          ev.stopPropagation();
          var keep = new DataTransfer();
          Array.prototype.forEach.call(dt.files, function (f, i) { if (i !== idx) keep.items.add(f); });
          syncFrom(keep);
        });
        if (file.type.indexOf("image/") === 0) {
          var img = document.createElement("img");
          img.alt = file.name;
          var reader = new FileReader();
          reader.onload = function (e) { img.src = e.target.result; };
          reader.readAsDataURL(file);
          el.appendChild(img);
        }
        el.appendChild(name);
        el.appendChild(rm);
        thumbs.appendChild(el);
      });
      updateCount();
    }

    function syncFrom(newDt) {
      dt.items.clear();
      Array.prototype.forEach.call(newDt.files, function (f) { dt.items.add(f); });
      input.files = dt.files;
      render();
    }

    function addFiles(list) {
      if (single) dt.items.clear();
      Array.prototype.forEach.call(list, function (f) {
        if (single && dt.files.length >= 1) return;
        dt.items.add(f);
      });
      input.files = dt.files;
      render();
    }

    function updateCount() {
      var label = zone.querySelector("[data-dz-count]");
      if (label) {
        var n = dt.files.length;
        label.textContent = n === 0 ? "" : n + (n === 1 ? " file selected" : " files selected");
      }
    }

    input.addEventListener("change", function () {
      if (input.files && input.files.length) addFiles(input.files);
    });

    ["dragenter", "dragover"].forEach(function (evt) {
      zone.addEventListener(evt, function (e) { e.preventDefault(); zone.classList.add("dragging"); });
    });
    ["dragleave", "drop"].forEach(function (evt) {
      zone.addEventListener(evt, function (e) {
        e.preventDefault();
        if (evt === "dragleave" && zone.contains(e.relatedTarget)) return;
        zone.classList.remove("dragging");
      });
    });
    zone.addEventListener("drop", function (e) {
      if (e.dataTransfer && e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
    });
  }

  wireDropzone("dropzone", "file-input", "thumbs", { single: false });
  wireDropzone("ref-dropzone", "ref-input", "ref-thumbs", { single: true });

  /* ---------- Upload form submit feedback ---------- */
  var uploadForm = document.getElementById("upload-form");
  if (uploadForm) {
    uploadForm.addEventListener("submit", function () {
      var btn = uploadForm.querySelector('button[type="submit"]');
      var prog = document.getElementById("upload-progress");
      if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner"></span> Sorting…';
      }
      if (prog) prog.classList.add("on");
    });
  }

  /* ---------- Client-side table filter ---------- */
  document.querySelectorAll("[data-filter-input]").forEach(function (input) {
    var targetSel = input.getAttribute("data-filter-target");
    var table = document.querySelector(targetSel);
    if (!table) return;
    input.addEventListener("input", function () {
      var q = input.value.trim().toLowerCase();
      table.querySelectorAll("tbody tr").forEach(function (tr) {
        tr.style.display = !q || tr.textContent.toLowerCase().indexOf(q) !== -1 ? "" : "none";
      });
    });
  });
})();
