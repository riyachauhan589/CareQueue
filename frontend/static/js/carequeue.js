(function () {
  "use strict";

  // Auth tab switching
  const tabButtons = document.querySelectorAll("[data-auth-tab]");
  const panels = document.querySelectorAll("[data-auth-panel]");
  tabButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.getAttribute("data-auth-tab");
      tabButtons.forEach((b) => b.classList.toggle("active", b === btn));
      panels.forEach((p) => {
        p.classList.toggle("d-none", p.getAttribute("data-auth-panel") !== target);
      });
    });
  });

  // Live appointment slot fetcher (used on Book page and Patient Dashboard)
  const slotContainer = document.getElementById("cq-slot-grid");
  const doctorSelect = document.getElementById("cq-doctor-select");
  const dateInput = document.getElementById("cq-date-input");
  const selectedSlotInput = document.getElementById("cq-selected-slot-id");
  const bookSubmitBtn = document.getElementById("cq-book-submit");

  function attachSlotHandlers() {
    if (!slotContainer || !selectedSlotInput) return;
    const buttons = slotContainer.querySelectorAll("[data-slot-id]");
    buttons.forEach((btn) => {
      btn.addEventListener("click", () => {
        buttons.forEach((b) => b.classList.remove("selected"));
        btn.classList.add("selected");
        selectedSlotInput.value = btn.getAttribute("data-slot-id") || "";
        if (bookSubmitBtn) {
          bookSubmitBtn.disabled = false;
        }
      });
    });
  }

  async function refreshAvailableSlots() {
    if (!slotContainer || !doctorSelect || !dateInput) return;
    const doctorId = doctorSelect.value;
    const dateVal = dateInput.value;
    if (!doctorId || !dateVal) return;

    if (selectedSlotInput) selectedSlotInput.value = "";
    if (bookSubmitBtn) bookSubmitBtn.disabled = true;

    slotContainer.innerHTML =
      '<div class="col-12 text-muted small py-3">Checking available slots...</div>';

    try {
      const resp = await fetch(
        `/api/appointments/slots?doctor_id=${encodeURIComponent(doctorId)}&date=${encodeURIComponent(dateVal)}`,
        { headers: { Accept: "application/json" } }
      );
      const data = await resp.json();
      const slots = data.slots || [];

      if (slots.length === 0) {
        slotContainer.innerHTML =
          '<div class="col-12 text-muted small py-3">No available time slots for this doctor on the selected date. Try another date.</div>';
        return;
      }

      slotContainer.innerHTML = slots
        .map(
          (slot) =>
            `<div class="col-6 col-md-4 col-lg-3">
              <button type="button" class="cq-slot-btn" data-slot-id="${slot.id}">
                ${slot.display_time}
              </button>
            </div>`
        )
        .join("");

      attachSlotHandlers();
    } catch (err) {
      slotContainer.innerHTML =
        '<div class="col-12 text-danger small py-3">Unable to load slots right now. Please try again.</div>';
    }
  }

  if (doctorSelect && dateInput && slotContainer) {
    doctorSelect.addEventListener("change", refreshAvailableSlots);
    dateInput.addEventListener("change", refreshAvailableSlots);
    attachSlotHandlers();
  }

  // Mobile navigation toggle
  const mobileToggle = document.getElementById("cq-mobile-menu-btn");
  const mobileDrawer = document.getElementById("cq-mobile-menu");
  if (mobileToggle && mobileDrawer) {
    mobileToggle.addEventListener("click", () => {
      mobileDrawer.classList.toggle("d-none");
    });
  }
})();
