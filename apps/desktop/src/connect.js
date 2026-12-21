"use strict";
const form = document.querySelector("form"), input = document.querySelector("#address"), button = document.querySelector("button"), problem = document.querySelector("#problem");
// Late on a busy computer, so never over something already typed.
window.trove.state().then((s) => { if (!s || input.value) return; input.value = s.server; problem.textContent = s.problem; input.focus(); input.select(); });
form.addEventListener("submit", async (e) => {
  e.preventDefault(); if (button.disabled) return;
  button.disabled = true; button.textContent = "Connecting…"; problem.textContent = "";
  try { problem.textContent = await window.trove.connect(input.value) || ""; } finally { button.disabled = false; button.textContent = "Connect"; }
});
