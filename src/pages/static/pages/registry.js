(() => {
  const form = document.getElementById("case-tools");
  if (!form) return;
  const results = document.getElementById("case-results");
  let timer, controller;
  function refresh(delay) {
    clearTimeout(timer);
    controller?.abort();
    timer = setTimeout(async () => {
      const url = new URL(location.pathname, location.origin);
      url.search = new URLSearchParams(new FormData(form));
      const current = controller = new AbortController();
      try {
        const response = await fetch(url, {signal: current.signal, headers: {"X-Archive": form.dataset.id}});
        if (!response.ok || response.headers.get("X-Archive") !== form.dataset.id) throw Error();
        const html = await response.text();
        if (current.signal.aborted) return;
        results.innerHTML = html;
        history.replaceState(history.state, "", url);
      } catch {
        if (!current.signal.aborted) location.assign(url);
      }
    }, delay);
  }
  form.elements.q.addEventListener("input", () => refresh(280));
  for (const select of form.querySelectorAll("select")) select.addEventListener("change", () => refresh(0));
  form.addEventListener("submit", event => { event.preventDefault(); refresh(0); });
})();
