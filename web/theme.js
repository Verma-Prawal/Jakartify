// Applies the saved or system colour theme before first paint (loaded without `defer` to avoid a flash).
(function () {
  "use strict";
  var saved = null;
  try { saved = localStorage.getItem("jk-theme"); } catch (e) { /* storage may be blocked */ }
  var dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.setAttribute("data-theme", saved || (dark ? "dark" : "light"));
})();
