(function () {
  const root = document.documentElement;

  function isDesktop() {
    return window.matchMedia("(min-width: 992px)").matches;
  }

  function persistSidebarState() {
    try {
      window.localStorage.setItem(
        "fd-sidebar-state",
        root.classList.contains("fd-sidebar-collapsed") ? "collapsed" : "expanded"
      );
    } catch (error) {
      console.debug("Feedeliza sidebar state unavailable", error);
    }
  }

  function syncSidebarToggles() {
    const expanded = !root.classList.contains("fd-sidebar-collapsed");
    document.querySelectorAll("[data-fd-sidebar-toggle]").forEach(function (button) {
      button.setAttribute("aria-expanded", String(expanded));
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    syncSidebarToggles();

    document.querySelectorAll("[data-fd-sidebar-toggle]").forEach(function (button) {
      button.addEventListener("click", function () {
        if (!isDesktop()) {
          return;
        }
        root.classList.toggle("fd-sidebar-collapsed");
        persistSidebarState();
        syncSidebarToggles();
      });
    });
  });
})();
