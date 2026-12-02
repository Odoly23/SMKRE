/* Popup instala PWA — utilizador login ona de'it (inklui iha main/layout.html ho user.is_authenticated).
   Android / Chrome / Edge: butaun "Instala" (beforeinstallprompt). iPhone / iPad (Safari): esplikasaun "Share → Add to Home Screen".
   "Depois": la hatudu tan iha sesaun ne'e (hatudu fali hafoin login foun). App instala ona (standalone): la hatudu. */
(function () {
	'use strict';
	var box = document.getElementById('pwa-install');
	if (!box) return;
	var standalone = window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;
	var CHAVE = 'pwa-depois';
	function ses(k, v) { try { if (v === undefined) return sessionStorage.getItem(k); sessionStorage.setItem(k, v); } catch (e) { return null; } }
	if (standalone || ses(CHAVE)) return;
	var evt = null;
	var btnInstala = box.querySelector('[data-pwa="instala"]'), ios = box.querySelector('[data-pwa="ios"]');
	function hatudu() { box.hidden = false; requestAnimationFrame(function () { box.classList.add('pwa-hatudu'); }); }
	function subar() { box.classList.remove('pwa-hatudu'); setTimeout(function () { box.hidden = true; }, 250); }
	window.addEventListener('beforeinstallprompt', function (e) {
		e.preventDefault();                       // la uza mini-infobar Chrome; ita hatudu popup rasik
		evt = e;
		btnInstala.hidden = false; ios.hidden = true;
		setTimeout(hatudu, 1500);
	});
	btnInstala.addEventListener('click', function () {
		if (!evt) return;
		evt.prompt();
		evt.userChoice.then(function () { evt = null; subar(); ses(CHAVE, '1'); });
	});
	box.querySelectorAll('[data-pwa="depois"]').forEach(function (b) {
		b.addEventListener('click', function () { ses(CHAVE, '1'); subar(); });
	});
	window.addEventListener('appinstalled', function () { ses(CHAVE, '1'); subar(); });
	// iPhone / iPad Safari: la iha beforeinstallprompt → hatudu esplikasaun
	var ua = navigator.userAgent || '';
	var iosSafari = /iphone|ipad|ipod/i.test(ua) && /safari/i.test(ua) && !/crios|fxios|edgios/i.test(ua);
	if (iosSafari) { btnInstala.hidden = true; ios.hidden = false; setTimeout(hatudu, 1500); }
})();
