(() => {
  for (const field of document.querySelectorAll('input[type="file"]')) {
    let preview, url;
    function update() {
      preview?.remove();
      if (url) URL.revokeObjectURL(url);
      const file = field.files[0];
      if (!file) return;
      const kind = file.type.split("/")[0];
      const isMedia = ["file", "attachment"].includes(field.name);
      const select = field.form?.elements[field.name === "attachment" ? "kind" : "media_type"];
      const type = /\.webm$/i.test(file.name) && select?.value === "audio" ? "audio" : kind;
      if (type === "image" && /^image\/(jpeg|png|gif|webp)$/i.test(file.type)) {
        preview = document.createElement("img");
        preview.className = "local-photo";
        preview.alt = "Предпросмотр выбранной фотографии";
      } else if (isMedia && ["audio", "video"].includes(type)) {
        preview = document.createElement(type);
        preview.controls = true;
        preview.playsInline = true;
        preview.preload = "metadata";
      } else return;
      if (isMedia && select) select.value = type;
      url = URL.createObjectURL(file);
      preview.src = url;
      field.after(preview);
    }
    field.addEventListener("change", update);
    field.form?.addEventListener("reset", () => setTimeout(update, 0));
    window.addEventListener("pageshow", update);
  }

  const invite = document.getElementById("invite-form");
  if (invite) {
    function chooseRecipient() {
      const byNumber = invite.elements.method.value === "number";
      const bind = invite.elements.bind_guest.checked;
      for (const [name, id, visible] of [["personal_number", "number-box", byNumber], ["guest", "guest-box", bind]]) {
        const input = invite.elements[name];
        input.disabled = !visible;
        input.required = visible;
        document.getElementById(id).hidden = !visible;
      }
      document.getElementById("send-invite").textContent = byNumber ? "Отправить приглашение" : "Создать ссылку";
    }
    invite.addEventListener("change", chooseRecipient);
    window.addEventListener("pageshow", chooseRecipient);
    chooseRecipient();
  }
  document.getElementById("copy-invite")?.addEventListener("click", async event => {
    const button = event.currentTarget;
    const input = document.getElementById("invite-link");
    input.select();
    try {
      await navigator.clipboard.writeText(input.value);
      button.textContent = "Ссылка скопирована";
    } catch {
      button.textContent = "Скопируйте выделенную ссылку вручную";
    }
  });
  const reviews = document.querySelector("#reviews");
  if (reviews && location.hash.startsWith("#request-")) {
    reviews.open = true;
    document.getElementById(location.hash.slice(1))?.scrollIntoView();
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
