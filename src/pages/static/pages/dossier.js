(() => {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  const sheet = document.querySelector(".sheet");
  if (!sheet) return;

  let pending = false;
  function illuminate() {
    pending = false;
    const distance = document.documentElement.scrollHeight - innerHeight;
    const progress = distance > 0 ? scrollY / distance : 0;
    document.body.style.setProperty("--lamp", (28 + 38 * progress) + "%");
  }
  window.addEventListener("scroll", () => {
    if (pending || reduced.matches) return;
    pending = true;
    requestAnimationFrame(illuminate);
  }, {passive: true});

  for (const photo of sheet.querySelectorAll(".preview")) {
    photo.addEventListener("pointermove", event => {
      if (reduced.matches || event.pointerType !== "mouse") return;
      const rect = photo.getBoundingClientRect();
      photo.style.setProperty("--angle", (event.clientX - rect.left) / rect.width * 4 - 2 + "deg");
    });
  }
})();
