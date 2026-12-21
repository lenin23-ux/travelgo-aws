/* TravelGo AWS — Interactive Bus Seat Selection (A1–D4) */

(function () {
  "use strict";

  const seatGrid = document.getElementById("seat-grid");
  const bookingForm = document.getElementById("bus-booking-form");
  if (!seatGrid || !bookingForm) {
    return;
  }

  const unitPrice = parseInt(seatGrid.dataset.unitPrice || "0", 10);
  const maxSeats = parseInt(seatGrid.dataset.maxSeats || "6", 10);

  const selectedInput = document.getElementById("selected-seats-input");
  const seatChipsEl = document.getElementById("selected-seat-chips");
  const seatCountEl = document.getElementById("selected-seat-count");
  const totalPriceEl = document.getElementById("total-price-display");
  const confirmBtn = document.getElementById("confirm-bus-btn");
  const feedbackEl = document.getElementById("seat-feedback");

  const selectedSeats = new Set();

  function formatINR(amount) {
    return "₹" + Number(amount).toLocaleString("en-IN");
  }

  function showFeedback(message) {
    if (!feedbackEl) return;
    feedbackEl.textContent = message || "";
  }

  function updateSummary() {
    const ordered = Array.from(selectedSeats).sort();
    const count = ordered.length;
    const total = count * unitPrice;

    if (selectedInput) {
      selectedInput.value = ordered.join(",");
    }

    if (seatCountEl) {
      seatCountEl.textContent = String(count);
    }

    if (totalPriceEl) {
      totalPriceEl.textContent = formatINR(total);
    }

    if (seatChipsEl) {
      seatChipsEl.innerHTML = "";
      if (count === 0) {
        const placeholder = document.createElement("span");
        placeholder.className = "inline-note";
        placeholder.textContent = "No seats selected yet.";
        seatChipsEl.appendChild(placeholder);
      } else {
        ordered.forEach(function (seatCode) {
          const chip = document.createElement("span");
          chip.className = "seat-chip";
          chip.textContent = seatCode;
          seatChipsEl.appendChild(chip);
        });
      }
    }

    if (confirmBtn) {
      confirmBtn.disabled = count === 0;
    }
  }

  function toggleSeat(btn) {
    if (btn.classList.contains("booked") || btn.disabled) {
      return;
    }

    const code = (btn.dataset.seat || "").trim().toUpperCase();
    if (!code) return;

    if (selectedSeats.has(code)) {
      selectedSeats.delete(code);
      btn.classList.remove("selected");
      btn.setAttribute("aria-pressed", "false");
      showFeedback("");
    } else {
      if (selectedSeats.size >= maxSeats) {
        showFeedback("Maximum " + maxSeats + " seats can be selected per booking.");
        return;
      }
      selectedSeats.add(code);
      btn.classList.add("selected");
      btn.setAttribute("aria-pressed", "true");
      showFeedback("");
    }

    updateSummary();
  }

  seatGrid.querySelectorAll(".seat-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      toggleSeat(btn);
    });
  });

  bookingForm.addEventListener("submit", function (event) {
    if (selectedSeats.size === 0) {
      event.preventDefault();
      showFeedback("Please select at least one seat (A1–D4) to continue.");
      return;
    }
    showFeedback("");
  });

  updateSummary();
})();
