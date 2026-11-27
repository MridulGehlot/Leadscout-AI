(() => {
    const body = document.body;
    const toggle = document.querySelector(".sidebar-toggle");
    const backdrop = document.querySelector(".sidebar-backdrop");
    const search = document.querySelector("#global-search-input");
    const mobile = window.matchMedia("(max-width: 760px)");
    const navLinks = document.querySelectorAll(".nav-links a");

    navLinks.forEach((link) => {
        link.title = link.textContent.trim();
    });

    const syncToggle = () => {
        const expanded = mobile.matches
            ? body.classList.contains("sidebar-open")
            : !body.classList.contains("nav-collapsed");
        toggle.setAttribute("aria-expanded", String(expanded));
        toggle.setAttribute(
            "aria-label",
            mobile.matches
                ? (expanded ? "Close navigation" : "Open navigation")
                : (expanded ? "Collapse navigation" : "Expand navigation")
        );
    };

    const closeMobileNav = () => {
        body.classList.remove("sidebar-open");
        syncToggle();
    };

    toggle.addEventListener("click", () => {
        if (mobile.matches) {
            body.classList.toggle("sidebar-open");
        } else {
            body.classList.toggle("nav-collapsed");
            localStorage.setItem(
                "leadscout-nav-collapsed",
                String(body.classList.contains("nav-collapsed"))
            );
        }
        syncToggle();
    });

    backdrop.addEventListener("click", closeMobileNav);
    mobile.addEventListener("change", () => {
        body.classList.remove("sidebar-open");
        if (!mobile.matches && localStorage.getItem("leadscout-nav-collapsed") === "true") {
            body.classList.add("nav-collapsed");
        } else {
            body.classList.remove("nav-collapsed");
        }
        syncToggle();
    });

    if (!mobile.matches && localStorage.getItem("leadscout-nav-collapsed") === "true") {
        body.classList.add("nav-collapsed");
    }

    document.addEventListener("keydown", (event) => {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
            event.preventDefault();
            search.focus();
            search.select();
        }
        if (event.key === "Escape" && body.classList.contains("sidebar-open")) {
            closeMobileNav();
            toggle.focus();
        }
    });

    if (window.location.pathname === "/") {
        search.value = new URLSearchParams(window.location.search).get("q") || "";
    }

    syncToggle();
})();
