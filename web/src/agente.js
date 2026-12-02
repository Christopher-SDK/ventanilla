// Página del agente: pestañas de las trazas (teclado como en un tablist) y el rollo que se imprime paso a paso.
import { observar, reducido } from './comun.js';

const caja = document.querySelector('[data-trazas]');
const pestanas = [...caja.querySelectorAll('[role="tab"]')];
const paneles = pestanas.map((p) => document.getElementById(p.getAttribute('aria-controls')));

function imprimir(panel) {
  if (reducido) return;
  panel.querySelectorAll('.ia-paso').forEach((li) => { li.classList.remove('ia-imprime'); void li.offsetWidth; li.classList.add('ia-imprime'); });
}
function elegir(i, foco = false) {
  pestanas.forEach((p, j) => { p.setAttribute('aria-selected', String(i === j)); p.tabIndex = i === j ? 0 : -1; });
  paneles.forEach((p, j) => { p.hidden = i !== j; });
  paneles[i].querySelector('.ia-rollo')?.classList.add('visto');
  imprimir(paneles[i]);
  if (foco) pestanas[i].focus();
}
pestanas.forEach((p, i) => {
  p.addEventListener('click', () => elegir(i));
  p.addEventListener('keydown', (e) => {
    const n = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
    if (n) { e.preventDefault(); elegir((i + n + pestanas.length) % pestanas.length, true); }
    if (e.key === 'Home') { e.preventDefault(); elegir(0, true); }
    if (e.key === 'End') { e.preventDefault(); elegir(pestanas.length - 1, true); }
  });
});

// El primer rollo se imprime cuando entra a la vista; las barras de medición se llenan al verlas.
observar('.ia-rollo', (rollo) => { if (!rollo.closest('[hidden]')) imprimir(rollo.closest('.ia-traza')); });
observar('.ia-grafico');
