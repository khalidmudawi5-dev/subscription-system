"use strict";
document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy]");
  if (!button) return;
  const source = document.getElementById(button.dataset.copy);
  const text = source.value ?? source.textContent;
  const label = button.textContent;
  try {
    await navigator.clipboard.writeText(text);
  } catch {                       // عنوان http غير محلي: الحافظة الحديثة غير متاحة
    const box = document.createElement("textarea");
    box.value = text; document.body.append(box); box.select(); document.execCommand("copy"); box.remove();
  }
  button.textContent = "نُسخ"; setTimeout(() => { button.textContent = label; }, 1500);
});
document.addEventListener("submit", (event) => {
  const form = event.target, button = event.submitter;
  const question = button?.dataset.confirm || form.dataset.confirm;
  if (question) {
    if (!window.confirm(question)) { event.preventDefault(); return; }
    const field = Object.assign(document.createElement("input"), { type: "hidden", name: "confirm", value: "yes" });
    form.append(field);
  }
  if (form.dataset.busy) { event.preventDefault(); return; }   // ضغط مزدوج
  form.dataset.busy = "1";
  if (button?.dataset.wait) { button.textContent = button.dataset.wait; }
});
window.addEventListener("pageshow", () => document.querySelectorAll("form").forEach((f) => delete f.dataset.busy));
