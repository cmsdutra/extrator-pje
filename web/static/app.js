// Extrator PJe — comportamentos da interface (sem script inline: CSP 'self').
document.addEventListener("click", async (evento) => {
  const botao = evento.target.closest("[data-copiar]");
  if (!botao) return;
  const alvo = document.querySelector(botao.dataset.copiar);
  if (!alvo) return;
  const original = botao.textContent;
  try {
    await navigator.clipboard.writeText(alvo.innerText);
    botao.textContent = "Copiado";
  } catch {
    botao.textContent = "Não foi possível copiar";
  }
  setTimeout(() => { botao.textContent = original; }, 2000);
});
