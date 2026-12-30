(() => {
  // Retain a parent per destination, even across a form submission or a tab change.
  const key = path => "rll:parent:" + path;
  try {
    const back = document.querySelector("[data-back]");
    const parent = history.state?.rllParent || sessionStorage.getItem(key(location.pathname));
    if (parent) history.replaceState({...history.state, rllParent:parent}, "");
    if (back && parent && parent.startsWith("/") && new URL(parent, location.origin).origin === location.origin)
      back.href = parent;
    function remember(event) {
      const target = event.target.closest("a[href],form");
      if (!target || target.hasAttribute("data-back") || target.hasAttribute("download")) return;
      const to = new URL(target.href || target.action, location.href);
      if (to.origin !== location.origin || to.pathname === location.pathname ||
          location.pathname.startsWith("/join/") || to.pathname.startsWith("/join/")) return;
      sessionStorage.setItem(key(to.pathname), location.pathname + location.search + location.hash);
    }
    document.addEventListener("click", remember);
    document.addEventListener("submit", remember);
    document.addEventListener("auxclick", remember);
  } catch { /* The server-rendered fallback remains usable. */ }
})();
