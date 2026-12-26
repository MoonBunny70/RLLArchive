(() => {
  for (const field of document.querySelectorAll('input[type="file"]')) {
    const preview = document.createElement("img");
    preview.className = "local-photo";
    preview.alt = "Предпросмотр выбранной фотографии";
    preview.hidden = true;
    field.after(preview);
    let url;
    function update() {
      if (url) URL.revokeObjectURL(url);
      preview.hidden = true;
      preview.removeAttribute("src");
      const file = field.files[0];
      if (!file || !/^image\/(jpeg|png|gif|webp)$/i.test(file.type)) return;
      url = URL.createObjectURL(file);
      preview.src = url;
      preview.hidden = false;
    }
    preview.addEventListener("error", () => { preview.hidden = true; });
    field.addEventListener("change", update);
    field.form?.addEventListener("reset", () => setTimeout(update, 0));
    window.addEventListener("pageshow", update);
  }

  const workspace = document.querySelector("[data-workspace]");
  if (!workspace) return;
  const notice = document.querySelector("main > .notice");
  if (notice && location.hash) {
    const target = document.getElementById(location.hash.slice(1));
    if (target) {
      target.prepend(notice);
      notice.classList.add("section-message");
    }
  }
  const key = "rll:position:" + workspace.dataset.edit;
  const current = new URL(location.href);
  if (!current.searchParams.has("edit")) {
    current.searchParams.set("edit", workspace.dataset.edit);
    history.replaceState(history.state, "", current);
  }
  function remember(element) {
    const anchor = element.closest(".block") || document.getElementById("main-fields");
    if (!anchor) return;
    try {
      sessionStorage.setItem(key, JSON.stringify({id: anchor.id, y: anchor.getBoundingClientRect().top}));
    } catch { /* Section links remain available without session storage. */ }
  }
  workspace.addEventListener("click", event => {
    const link = event.target.closest("a[href]");
    if (link && !event.ctrlKey && !event.metaKey && link.searchParams.has("edit")) remember(link);
  });
  workspace.addEventListener("submit", event => remember(event.target));
  window.addEventListener("pageshow", () => {
    try {
      const point = JSON.parse(sessionStorage.getItem(key));
      sessionStorage.removeItem(key);
      if (!point || location.hash !== "#" + point.id) return;
      const anchor = document.getElementById(point.id);
      if (!anchor) return;
      const offset = Math.max(point.y, 100 - anchor.offsetHeight);
      requestAnimationFrame(() => window.scrollBy(0, anchor.getBoundingClientRect().top - offset));
    } catch { /* Native fragment navigation is the fallback. */ }
  });
})();
