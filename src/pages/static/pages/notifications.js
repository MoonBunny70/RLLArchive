(() => {
    const bell = document.getElementById("bell");
    if (!bell) return;
    const badge = document.getElementById("bell-count");
    const panel = document.getElementById("bell-panel");
    const zone = bell.parentElement;
    let version = 0;

    function displayCount(value) {
        badge.hidden = value === 0;
        const text = value > 99 ? "99+" : String(value);
        if (badge.textContent !== text) badge.textContent = text;
        bell.setAttribute("aria-label", "Уведомления, непрочитанных " + value);
    }

    function close() {
        panel.hidden = true;
        bell.setAttribute("aria-expanded", "false");
    }

    async function preview() {
        const id = ++version;
        try {
            const response = await fetch(bell.href + "?preview=1", {cache: "no-store"});
            if (response.redirected || !response.ok || !response.headers.has("X-Unread")) throw new Error();
            const fragment = await response.text();
            if (id !== version || panel.hidden) return;
            panel.innerHTML = fragment;
            displayCount(Number(response.headers.get("X-Unread")));
        } catch {
            if (panel.hidden || id !== version) return;
            const link = document.createElement("a");
            link.href = bell.href;
            link.className = "inbox-all";
            link.textContent = "Открыть уведомления →";
            panel.replaceChildren(link);
        }
    }

    async function refresh() {
        if (document.hidden) return;
        if (!panel.hidden) {
            if (!panel.contains(document.activeElement)) await preview();
            return;
        }
        const id = ++version;
        try {
            const response = await fetch(bell.dataset.count, {cache: "no-store", redirect: "error"});
            if (!response.ok) return;
            const data = await response.json();
            if (id === version) displayCount(data.unread);
        } catch {
            // Keep the last known count while offline.
        }
    }

    bell.addEventListener("click", event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        if (!panel.hidden) return close();
        panel.hidden = false;
        bell.setAttribute("aria-expanded", "true");
        panel.textContent = "Загрузка…";
        preview();
    });
    panel.addEventListener("submit", async event => {
        const form = event.target;
        if (!form.matches(".read-all")) return;
        event.preventDefault();
        const id = ++version;
        try {
            const response = await fetch(form.action, {
                method: "POST", body: new FormData(form),
                headers: {"X-Requested-With": "XMLHttpRequest"}, redirect: "error"
            });
            if (!response.ok) throw new Error();
            const data = await response.json();
            if (id !== version) return;
            displayCount(data.unread);
            if (!panel.hidden) await preview();
            if (location.pathname === bell.pathname) location.reload();
        } catch {
            form.querySelector("button").textContent = "Повторить попытку";
        }
    });
    document.addEventListener("click", event => {
        if (!zone.contains(event.target)) close();
    });
    document.addEventListener("focusin", event => {
        if (!zone.contains(event.target)) close();
    });
    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && !panel.hidden) {
            close();
            bell.focus();
        }
    });
    window.addEventListener("pageshow", event => {
        if (event.persisted) {
            close();
            refresh();
        }
    });
    document.addEventListener("visibilitychange", refresh);
    window.setInterval(refresh, 30000);
})();
