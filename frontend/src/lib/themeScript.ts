export const THEME_KEY = "hanashi.theme";

/** Runs in <head> before the first paint: applies a saved choice; "system" sets nothing. */
export const THEME_SCRIPT = `(function(){try{var t=localStorage.getItem("${THEME_KEY}");if(t==="light"||t==="dark")document.documentElement.setAttribute("data-theme",t)}catch(e){}})()`;
