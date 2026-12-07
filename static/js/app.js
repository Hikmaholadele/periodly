document.addEventListener("DOMContentLoaded", () => {
    const navToggle = document.querySelector(".nav-toggle");
    const navigation = document.querySelector("#primary-navigation");

    if (navToggle && navigation) {
        navToggle.addEventListener("click", () => {
            const isOpen = navToggle.getAttribute("aria-expanded") === "true";
            navToggle.setAttribute("aria-expanded", String(!isOpen));
            navigation.classList.toggle("is-open", !isOpen);
        });
    }

    document.querySelectorAll(".flash").forEach((flash) => {
        flash.setAttribute("role", flash.classList.contains("flash-error") ? "alert" : "status");
        if (flash.offsetParent !== null) {
            const close = document.createElement("button");
            close.type = "button";
            close.className = "flash-dismiss";
            close.setAttribute("aria-label", "Dismiss message");
            close.textContent = "×";
            close.addEventListener("click", () => flash.remove());
            flash.appendChild(close);
        }
    });

    document.querySelectorAll("[data-confirm]").forEach((form) => {
        form.addEventListener("submit", (event) => {
            if (!window.confirm(form.dataset.confirm)) {
                event.preventDefault();
            }
        });
    });

    document.querySelectorAll('input[type="date"]').forEach((input) => {
        input.max = new Date().toISOString().slice(0, 10);
    });
});