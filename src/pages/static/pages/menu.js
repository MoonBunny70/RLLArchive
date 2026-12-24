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
