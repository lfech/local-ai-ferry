// Applies the stored theme (system, light, dark) before the first paint, so there is no flash.
// "system" sets no attribute: the CSS follows prefers-color-scheme through color-scheme.
(function () {
	try {
		var t = localStorage.getItem('luntu-theme');
		if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t;
	} catch (e) {}
})();
