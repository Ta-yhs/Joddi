// Prevent flash-of-wrong-theme before first paint (externalized for strict CSP script-src 'self').
(function () {
  var theme = "dark";
  try {
    var stored = localStorage.getItem("joddi-theme");
    if (stored === "light" || stored === "dark") theme = stored;
  } catch (_e) {
    /* storage unavailable */
  }
  var root = document.documentElement;
  root.classList.toggle("dark", theme === "dark");
  root.style.colorScheme = theme;
})();
