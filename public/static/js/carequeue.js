(function () {
  "use strict";

  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------------- Page loader ---------------- */
  var loader = document.getElementById("cq-loader");
  function hideLoader() {
    if (loader) loader.classList.add("is-done");
  }
  if (document.readyState === "complete") hideLoader();
  else window.addEventListener("load", hideLoader);
  setTimeout(hideLoader, 1200); // never block the page on slow assets

  /* ---------------- Auth tab switching ---------------- */
  var tabButtons = document.querySelectorAll("[data-auth-tab]");
  var panels = document.querySelectorAll("[data-auth-panel]");
  tabButtons.forEach(function (btn) {
    btn.addEventListener("click", function () {
      var target = btn.getAttribute("data-auth-tab");
      tabButtons.forEach(function (b) { b.classList.toggle("active", b === btn); });
      panels.forEach(function (p) {
        p.classList.toggle("d-none", p.getAttribute("data-auth-panel") !== target);
      });
    });
  });

  /* ---------------- Live slot fetcher (Book page + Patient dashboard) ---------------- */
  var slotContainer = document.getElementById("cq-slot-grid");
  var doctorSelect = document.getElementById("cq-doctor-select");
  var dateInput = document.getElementById("cq-date-input");
  var selectedSlotInput = document.getElementById("cq-selected-slot-id");
  var bookSubmitBtn = document.getElementById("cq-book-submit");

  function attachSlotHandlers() {
    if (!slotContainer || !selectedSlotInput) return;
    var buttons = slotContainer.querySelectorAll("[data-slot-id]");
    buttons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        buttons.forEach(function (b) { b.classList.remove("selected"); });
        btn.classList.add("selected");
        selectedSlotInput.value = btn.getAttribute("data-slot-id") || "";
        if (bookSubmitBtn) bookSubmitBtn.disabled = false;
      });
    });
  }

  function refreshAvailableSlots() {
    if (!slotContainer || !doctorSelect || !dateInput) return;
    var doctorId = doctorSelect.value;
    var dateVal = dateInput.value;
    if (!doctorId || !dateVal) return;

    if (selectedSlotInput) selectedSlotInput.value = "";
    if (bookSubmitBtn) bookSubmitBtn.disabled = true;
    slotContainer.innerHTML = '<div class="col-12 text-muted small py-3">Checking available slots...</div>';

    fetch("/api/appointments/slots?doctor_id=" + encodeURIComponent(doctorId) + "&date=" + encodeURIComponent(dateVal), {
      headers: { Accept: "application/json" },
    })
      .then(function (resp) { return resp.json(); })
      .then(function (data) {
        var slots = data.slots || [];
        if (slots.length === 0) {
          slotContainer.innerHTML = '<div class="col-12 text-muted small py-3">No available time slots for this doctor on the selected date. Try another date.</div>';
          return;
        }
        slotContainer.innerHTML = slots
          .map(function (slot) {
            return '<div class="col-6 col-md-4 col-lg-3"><button type="button" class="cq-slot-btn" data-slot-id="' +
              String(slot.id).replace(/[^0-9]/g, "") + '">' + String(slot.display_time).replace(/[<>&"]/g, "") + "</button></div>";
          })
          .join("");
        attachSlotHandlers();
      })
      .catch(function () {
        slotContainer.innerHTML = '<div class="col-12 text-danger small py-3">Unable to load slots right now. Please try again.</div>';
      });
  }

  if (doctorSelect && dateInput && slotContainer) {
    doctorSelect.addEventListener("change", refreshAvailableSlots);
    dateInput.addEventListener("change", refreshAvailableSlots);
    attachSlotHandlers();
  }

  /* ---------------- Header: shadow on scroll + mobile menu ---------------- */
  var header = document.getElementById("cq-header");
  function onScroll() {
    if (header) header.classList.toggle("is-scrolled", window.scrollY > 8);
  }
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  var mobileToggle = document.getElementById("cq-mobile-menu-btn");
  var mobileDrawer = document.getElementById("cq-mobile-menu");
  function setMenu(open) {
    if (!mobileToggle || !mobileDrawer) return;
    mobileDrawer.classList.toggle("is-open", open);
    mobileToggle.setAttribute("aria-expanded", open ? "true" : "false");
  }
  if (mobileToggle && mobileDrawer) {
    mobileToggle.addEventListener("click", function () {
      setMenu(!mobileDrawer.classList.contains("is-open"));
    });
    mobileDrawer.addEventListener("click", function (e) {
      if (e.target.closest("a")) setMenu(false);
    });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") setMenu(false); });
  }

  /* ---------------- Scroll-spy for in-page sections (home page) ---------------- */
  var spyLinks = document.querySelectorAll("[data-spy]");
  var homeLink = document.querySelector("[data-spy-home]");
  if (spyLinks.length && "IntersectionObserver" in window) {
    spyLinks.forEach(function (link) {
      var target = document.querySelector(link.getAttribute("data-spy"));
      if (!target) return;
      new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          link.classList.toggle("active", entry.isIntersecting);
          if (homeLink && entry.isIntersecting) homeLink.classList.remove("active");
          if (homeLink && !entry.isIntersecting && window.scrollY < 200) homeLink.classList.add("active");
        });
      }, { rootMargin: "-35% 0px -55% 0px" }).observe(target);
    });
  }

  /* ---------------- Scroll reveal ---------------- */
  var revealEls = document.querySelectorAll("[data-reveal]");
  if (reduceMotion || !("IntersectionObserver" in window)) {
    revealEls.forEach(function (el) { el.classList.add("is-visible"); });
  } else {
    var revealObs = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          revealObs.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12, rootMargin: "0px 0px -40px 0px" });
    revealEls.forEach(function (el) { revealObs.observe(el); });
  }

  /* ---------------- Animated counters (values come from the server) ---------------- */
  function animateCount(el) {
    var end = parseInt(el.getAttribute("data-count"), 10);
    if (isNaN(end)) return;
    if (reduceMotion || end === 0) { el.textContent = String(end); return; }
    var duration = 1400;
    var start = null;
    function step(ts) {
      if (start === null) start = ts;
      var p = Math.min((ts - start) / duration, 1);
      var eased = 1 - Math.pow(1 - p, 3);
      el.textContent = String(Math.round(end * eased));
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }
  var counters = document.querySelectorAll("[data-count]");
  if ("IntersectionObserver" in window && !reduceMotion) {
    var countObs = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          animateCount(entry.target);
          countObs.unobserve(entry.target);
        }
      });
    }, { threshold: 0.4 });
    counters.forEach(function (el) { countObs.observe(el); });
  }

  /* ---------------- Testimonial carousel ---------------- */
  document.querySelectorAll("[data-carousel]").forEach(function (root) {
    var slides = root.querySelectorAll(".cq-quote-slide");
    var dots = root.querySelectorAll(".cq-dot");
    if (slides.length < 2) return;
    var index = 0;
    var timer = null;
    function show(i) {
      index = (i + slides.length) % slides.length;
      slides.forEach(function (s, n) { s.classList.toggle("is-active", n === index); });
      dots.forEach(function (d, n) { d.classList.toggle("is-active", n === index); });
    }
    function start() {
      if (reduceMotion) return;
      stop();
      timer = setInterval(function () { show(index + 1); }, 6000);
    }
    function stop() { if (timer) { clearInterval(timer); timer = null; } }
    dots.forEach(function (d, n) { d.addEventListener("click", function () { show(n); start(); }); });
    root.addEventListener("mouseenter", stop);
    root.addEventListener("mouseleave", start);
    root.addEventListener("focusin", stop);
    root.addEventListener("focusout", start);
    start();
  });

  /* ---------------- Learn-more toggles (services) ---------------- */
  document.querySelectorAll("[data-toggle-more]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var panel = document.getElementById(btn.getAttribute("data-toggle-more"));
      if (!panel) return;
      var open = panel.classList.toggle("is-open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      btn.textContent = open ? "Show Less" : "Learn More";
    });
  });

  /* ---------------- Copy-to-clipboard (booking IDs) ---------------- */
  function fallbackCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    return ok;
  }
  document.querySelectorAll("[data-copy]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var text = btn.getAttribute("data-copy");
      var done = function (ok) {
        var live = document.getElementById("cq-copied");
        var msg = ok ? "Booking ID copied: " + text : "Copy failed - please select the ID and copy it manually.";
        if (live) live.textContent = msg;
        btn.classList.add("is-copied");
        setTimeout(function () { btn.classList.remove("is-copied"); if (live) live.textContent = ""; }, 2500);
      };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(fallbackCopy(text)); });
      } else {
        done(fallbackCopy(text));
      }
    });
  });
})();
