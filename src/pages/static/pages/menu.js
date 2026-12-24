const panel = document.querySelector("#menu");
const trigger = document.querySelector(".burger");
const shade = document.querySelector(".shade");
const closeMenu = panel.querySelector("button");

function toggleMenu(open) {
    panel.classList.toggle("open", open);
    panel.inert = !open;
    document.querySelector(".scene").inert = open;
    trigger.setAttribute("aria-expanded", String(open));
    shade.hidden = !open;
    (open ? closeMenu : trigger).focus();
}

trigger.addEventListener("click", () => toggleMenu(true));
closeMenu.addEventListener("click", () => toggleMenu(false));
shade.addEventListener("click", () => toggleMenu(false));
document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !panel.inert) toggleMenu(false);
});
window.addEventListener("pageshow", () => {
    if (!panel.inert) toggleMenu(false);
});

const statusText = document.getElementById("id_profile_status");
const meter = document.getElementById("status-meter");
if (statusText && meter) {
    const count = () => { meter.textContent = Array.from(statusText.value).length + " / 200"; };
    statusText.addEventListener("input", count);
    count();
}

const viewer = document.querySelector("#viewer");
const restore = document.querySelector("#restore");
const full = viewer.querySelector("img");
function showPhoto() {
    restore.hidden = true;
    viewer.showModal();
}
document.querySelectorAll("button.preview").forEach(button => {
    button.addEventListener("click", () => {
        const image = button.querySelector("img");
        full.src = image.src;
        full.alt = image.alt;
        viewer.querySelector("strong").textContent = button.textContent.trim();
        showPhoto();
    });
});
viewer.querySelector(".dismiss").addEventListener("click", () => viewer.close());
viewer.querySelector(".minimize").addEventListener("click", () => {
    viewer.close();
    restore.hidden = false;
    restore.focus();
});
viewer.addEventListener("click", event => {
    if (event.target === viewer) viewer.close();
});
restore.addEventListener("click", showPhoto);
document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !restore.hidden) restore.hidden = true;
});

const copy = document.getElementById("copy-invite");
if (copy) copy.addEventListener("click", async () => {
    const input = document.getElementById("invite-link");
    input.select();
    try {
        await navigator.clipboard.writeText(input.value);
        copy.textContent = "Скопировано";
    } catch {
        copy.textContent = "Скопируйте выделенную ссылку";
    }
});

const update = document.querySelector("[data-people]");
if (update) update.addEventListener("click", async () => {
    const notice = update.parentElement.nextElementSibling;
    const container = document.getElementById("id_participants");
    try {
        const response = await fetch(update.dataset.people, {cache: "no-store"});
        if (!response.ok) throw new Error();
        const data = await response.json();
        const present = new Set([...container.querySelectorAll("input")].map(box => box.value));
        let added = 0;
        for (const person of data.people) {
            if (present.has(String(person.id))) continue;
            const label = document.createElement("label");
            const box = document.createElement("input");
            box.type = "checkbox";
            box.value = person.id;
            box.name = "participants";
            label.append(box, " " + person.label);
            container.append(label);
            added++;
        }
        notice.textContent = added ? "Добавлено участников — " + added + ". Отметьте нужных." : "Новых участников пока нет.";
    } catch {
        notice.textContent = "Не удалось обновить список. Проверьте доступ и повторите.";
    }
});
