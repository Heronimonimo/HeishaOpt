// HeishaOpt's own icon set for the Home Assistant frontend: "heishaopt:logo" is the wave-H badge (the sidebar entry).
// Loaded on every page by ha/panel.py (frontend.add_extra_js_url); same 24 px grid as the Material Design Icons.
(() => {
  const ICONS = {
    logo: "M6 2h12a4 4 0 0 1 4 4v12a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4V6a4 4 0 0 1 4-4zM7 6v12h2.5V13.4c.9-1.5 1.7-1.5 2.5 0s1.6 1.5 2.5 0V18H17V6h-2.5v4.7c-.9 1.5-1.7 1.5-2.5 0s-1.6-1.5-2.5 0V6z",
  };
  window.customIconsets = window.customIconsets || {};
  window.customIconsets.heishaopt = async (name) => ({ path: ICONS[name] || "", viewBox: "0 0 24 24" });
})();
